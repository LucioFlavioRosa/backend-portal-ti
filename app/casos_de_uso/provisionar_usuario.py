"""Provisionamento JIT: o usuário nasce no primeiro login.

O mesmo caminho serve para o SSO real e para o provedor mock de desenvolvimento
— muda apenas de onde vêm as claims. 
O provisionamento cria a IDENTIDADE e não decide AUTORIZAÇÃO. `papel_id` e
`usuario_escopo` são concedidos por alguém com `administra_acessos`, pela tela
de administração de acessos; o login apenas os lê.

Quem chega de fora (convidado B2B, pessoa externa) nasce sem papel nenhum —
autenticado e autorizado a nada: adivinhar permissão para quem acabou de chegar
de fora é o erro que se quer evitar.

A exceção (README de refinamento de campos, PR 7, item 3): **membro do grupo do
Entra do portal (`ENTRA_GRUPO_ID`) e não externo** recebe o perfil **Comum**, que só
lê, no primeiro login. Vale também para quem foi
pré-cadastrado sem papel; nunca troca um papel já concedido nem reativa conta
desativada. A data da concessão fica em `papel_concedido_em`, e o login, em `acesso_log`.

Com `PERFIS_PELO_ENTRA` ligado, o perfil vem dos grupos do Entra a cada login
(`aplicar_perfil_do_grupo`), e as duas regras acima não agem.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import (
    Papel as PapelRegistro,
)
from app.banco.tabelas_acesso import (
    Usuario,
    UsuarioEscopo,
)
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso import aplicar_perfil_do_grupo
from app.casos_de_uso.achar_ou_cadastrar_pessoa import ligar_pessoa_de_quem_pode_ser_owner
from app.casos_de_uso.aplicar_perfil_do_grupo import LoginPeloGrupo
from app.dominio.erros import Conflito, NaoAutorizado
from app.dominio.identidade import BANDEIRAS, Escopo, Papel, Perfil, UsuarioAtual

#: De quanto em quanto tempo `ultimo_acesso_em` é atualizado.
#:
#: Sem essa folga, toda requisição — inclusive as de leitura — sujaria a sessão
#: e faria um UPDATE, transformando cada GET do painel numa escrita no banco.
#:
#: Este campo é conveniência de tela ("visto por último"), e não trilha: a folga
#: o torna impreciso de propósito. Quem responde "quem entrou, quando e de onde"
#: é `acesso_log`, escrita a cada tentativa por `casos_de_uso/registrar_acesso.py`.
FOLGA_DE_REGISTRO_DE_ACESSO = timedelta(minutes=5)

_EMAIL_DE_OUTRA_CONTA = (
    "Este e-mail já está provisionado com outro identificador do provedor. "
    "Fale com quem administra acessos."
)


def provisionar(
    sessao: Session,
    *,
    entra_object_id: str,
    email: str,
    nome: str,
    papel_inicial: Perfil | None = None,
    membro_do_grupo: bool = False,
    externo: bool = False,
    superusuario_inicial_email: str | None = None,
    pelo_grupo: LoginPeloGrupo | None = None,
) -> UsuarioAtual:
    """Encontra o usuário pelo `oid` do diretório, ou o cria.

    Nome e e-mail são reescritos quando divergem das claims: para identidade, a
    fonte da verdade continua sendo o Entra ID.

    `papel_inicial` só age na **criação**, e existe para o provedor mock de
    desenvolvimento — sem ele, subir o ambiente local daria uma tela vazia. No
    SSO real ele fica nulo e a concessão é um ato explícito de alguém.

    `pelo_grupo` vem com `PERFIS_PELO_ENTRA` ligado: o grupo decide o perfil a cada login, e
    `membro_do_grupo` e `superusuario_inicial_email` não agem. Na conta que já existe, o
    perfil do grupo vem antes de qualquer escrita na linha: a função do banco espera o
    cadeado dos administradores, e esperar com a linha presa cria deadlock.
    """
    registro = sessao.scalar(
        select(Usuario).where(Usuario.entra_object_id == entra_object_id)
    )
    agora = datetime.now(UTC)

    if registro is None:
        # O e-mail também é único, e a busca acima foi por `entra_object_id`: se
        # já existe alguém com este e-mail e OUTRO identificador, o `flush`
        # abaixo levantaria `UniqueViolation`, e a pessoa veria um 500 opaco.
        #
        # NÃO reatribuímos o `entra_object_id` da linha existente: o `oid` é a
        # identidade estável, e trocá-lo em silêncio entregaria a conta de uma
        # pessoa a outra que apenas tenha o mesmo e-mail. Acontece de verdade em
        # desenvolvimento, alternando entre `AUTH_MOCK` e o SSO real.
        conflito = sessao.scalar(select(Usuario).where(Usuario.email == email))
        if conflito is not None:
            raise NaoAutorizado(_EMAIL_DE_OUTRA_CONTA, sobre_o_pedido=True)

        registro = Usuario(
            entra_object_id=entra_object_id,
            email=email,
            nome=nome,
            ultimo_acesso_em=agora,
        )
        if papel_inicial is not None:
            registro.papel_id = _id_do_papel(sessao, papel_inicial)
            registro.acesso_irrestrito = True
            registro.papel_concedido_em = agora
        sessao.add(registro)
        sessao.flush()
        if pelo_grupo is not None:
            aplicar_perfil_do_grupo.aplicar(sessao, registro, pelo_grupo)
    else:
        if pelo_grupo is not None:
            aplicar_perfil_do_grupo.aplicar(sessao, registro, pelo_grupo)
        # Só escreve o que mudou — do contrário toda leitura vira UPDATE.
        if registro.email != email:
            _trocar_email(sessao, registro, email)
        if registro.nome != nome:
            registro.nome = nome
        # CONTA DESATIVADA NÃO CARIMBA ÚLTIMO ACESSO. O login dela vai ser
        # recusado logo adiante, mas este ponto vem antes da decisão, e sem a
        # guarda o "último acesso" de quem acabou de ser REMOVIDO passava a ser
        # agora: na tela de acessos ela apareceria como quem entrou há um
        # instante, sugerindo que a remoção não pegou. Tentativa não é acesso, e
        # `acesso_log` grava a recusa com motivo, hora e IP.
        #
        # Para quem está apenas SEM PAPEL o carimbo continua: essa pessoa é
        # legítima, está esperando concessão, e "tentou entrar" é o que faz quem
        # administra saber que há alguém à espera.
        if registro.ativo and _passou_da_folga(registro.ultimo_acesso_em, agora):
            registro.ultimo_acesso_em = agora

    if pelo_grupo is None:
        # Com o modo ligado, o superusuário inicial deixa de valer: ele vem do grupo.
        _conceder_pelo_modo_antigo(
            sessao, registro, membro_do_grupo, externo, superusuario_inicial_email
        )

    _ligar_a_pessoa(sessao, registro)
    _cadastrar_a_pessoa_de_quem_pode_ser_owner(sessao, registro)
    return _montar(sessao, registro)


def _conceder_pelo_modo_antigo(
    sessao: Session,
    registro: Usuario,
    membro_do_grupo: bool,
    externo: bool,
    superusuario_inicial_email: str | None,
) -> None:
    """Comum ao membro do grupo e o superusuário inicial, com o perfil pelo grupo desligado."""
    # Comum para quem é do grupo e não é de fora: só para quem nunca teve papel concedido.
    # Quem teve o papel revogado continua sem ele. Pela função do banco: `painel_app` não
    # altera `papel_id` (migrations 0003, 0036 e 0039).
    nunca_teve_papel = registro.papel_id is None and registro.papel_concedido_em is None
    if membro_do_grupo and not externo and registro.ativo and nunca_teve_papel:
        _pela_funcao(sessao, registro, "select conceder_comum_ao_membro_do_grupo(:alvo)")
    if superusuario_inicial_email and registro.ativo:
        _pela_funcao(
            sessao,
            registro,
            "select promover_superusuario_inicial(:alvo, :email)",
            email=superusuario_inicial_email,
        )


def _cadastrar_a_pessoa_de_quem_pode_ser_owner(sessao: Session, registro: Usuario) -> None:
    """No login, dá pessoa à conta que pode ser Owner e ainda não tem (lista de Owners).

    O e-mail numa pessoa ligada a outra conta não barra o login: a conta fica sem pessoa,
    fora da lista de Owners, até alguém corrigir o cadastro de pessoas.
    """
    try:
        with sessao.begin_nested():
            ligar_pessoa_de_quem_pode_ser_owner(sessao, registro, registro.id)
    except Conflito:
        return


def _pela_funcao(sessao: Session, registro: Usuario, sql: str, **parametros: str) -> None:
    """Concede o perfil pela função do banco (comum do grupo, superusuário inicial).

    A função decide se concede: o superusuário inicial só vale enquanto não houver nenhum.
    Relê o usuário sempre, porque num login simultâneo quem concedeu pode ter sido o outro.
    """
    sessao.flush()
    sessao.execute(text(sql), {"alvo": registro.id, **parametros})
    sessao.refresh(registro)


def pre_cadastrar(sessao: Session, *, entra_object_id: str, email: str, nome: str) -> uuid.UUID:
    """O usuário de quem é do grupo e ainda não entrou, sem papel.

    O primeiro login acha esta linha pelo `oid` e segue com o papel que tiver sido
    concedido. `ultimo_acesso_em` fica nulo: a tela de acessos mostra que nunca entrou.
    """
    existente = sessao.scalar(select(Usuario).where(Usuario.entra_object_id == entra_object_id))
    if existente is not None:
        return existente.id
    if sessao.scalar(select(Usuario.id).where(Usuario.email == email)) is not None:
        raise Conflito(_EMAIL_DE_OUTRA_CONTA)
    registro = Usuario(entra_object_id=entra_object_id, email=email, nome=nome)
    try:
        with sessao.begin_nested():
            sessao.add(registro)
            sessao.flush()
    except IntegrityError as erro:
        # Dois cliques ao mesmo tempo: o índice único decide, e o segundo usa o do primeiro.
        outro = sessao.scalar(select(Usuario.id).where(Usuario.entra_object_id == entra_object_id))
        if outro is None:
            raise Conflito(_EMAIL_DE_OUTRA_CONTA) from erro
        return outro
    _ligar_a_pessoa(sessao, registro)
    return registro.id


def _trocar_email(sessao: Session, usuario: Usuario, email: str) -> None:
    """O índice único decide: conferir antes deixaria a corrida virar 500."""
    try:
        with sessao.begin_nested():
            usuario.email = email
            sessao.flush()
    except IntegrityError as erro:
        raise NaoAutorizado(_EMAIL_DE_OUTRA_CONTA, sobre_o_pedido=True) from erro


def _ligar_a_pessoa(sessao: Session, usuario: Usuario) -> None:
    """Liga a conta que entrou à pessoa do mesmo e-mail (vínculo, cadastro, Owner do ativo).

    Com o perfil Owner, a conta passa a editar os ativos em que essa pessoa é o Owner.

    A cada login, e não só no primeiro: cadastro e login concorrentes não se enxergam, e o
    login seguinte conserta. Não troca uma ligação que já existe: se o e-mail mudou, a
    pessoa antiga continua sendo ele, e quem administra decide.
    """
    ja_ligada = sessao.scalar(select(Pessoa.id).where(Pessoa.usuario_id == usuario.id))
    if ja_ligada is not None:
        return
    sessao.execute(
        update(Pessoa)
        .where(Pessoa.email == usuario.email, Pessoa.usuario_id.is_(None))
        .values(usuario_id=usuario.id)
        .execution_options(synchronize_session=False)
    )


def carregar(sessao: Session, usuario_id) -> UsuarioAtual | None:
    """Reconstrói o usuário a partir do id guardado na sessão.

    Papel e escopo vêm do banco, e não do cookie — é o que impede que uma sessão
    emitida ontem carregue as permissões de ontem.

    Esta função é o caminho CARO, e a dependência que a chama consulta antes o
    cache de autorização (`app/seguranca/cache_de_autorizacao.py`). Quem mexer
    aqui deve saber que o retorno fica em memória por
    `autorizacao_cache_segundos`: um campo novo acrescentado a `UsuarioAtual`
    herda essa janela sem pedir licença.
    """
    registro = sessao.get(Usuario, usuario_id)
    if registro is None or not registro.ativo:
        return None

    agora = datetime.now(UTC)
    if _passou_da_folga(registro.ultimo_acesso_em, agora):
        registro.ultimo_acesso_em = agora

    return _montar(sessao, registro)


def _montar(sessao: Session, registro: Usuario) -> UsuarioAtual:
    return UsuarioAtual(
        id=registro.id,
        nome=registro.nome,
        email=registro.email,
        papel=_papel_de(sessao, registro.papel_id),
        escopo=_escopo_de(sessao, registro),
        externo=registro.externo,
        acesso_expira_em=registro.acesso_expira_em,
        ativo=registro.ativo,
        sessoes_validas_desde=registro.sessoes_validas_desde,
    )


def _id_do_papel(sessao: Session, codigo: Perfil) -> int | None:
    return sessao.scalar(select(PapelRegistro.id).where(PapelRegistro.codigo == codigo.value))


def _papel_de(sessao: Session, papel_id: int | None) -> Papel | None:
    if papel_id is None:
        return None
    registro = sessao.get(PapelRegistro, papel_id)
    # Papel desativado é o mesmo que papel nenhum: a revogação em massa é
    # `update papel set ativo = false`, e ela precisa surtir efeito no login
    # seguinte sem tocar em cada usuário.
    if registro is None or not registro.ativo:
        return None
    return Papel(
        codigo=registro.codigo,
        nome=registro.nome,
        **{bandeira: getattr(registro, bandeira) for bandeira in BANDEIRAS},
    )


def _escopo_de(sessao: Session, registro: Usuario) -> Escopo:
    if registro.acesso_irrestrito:
        return Escopo.total()

    linhas = sessao.execute(
        select(UsuarioEscopo.dimensao, UsuarioEscopo.valor).where(
            UsuarioEscopo.usuario_id == registro.id
        )
    ).all()

    return Escopo(irrestrito=False, torres=frozenset(v for d, v in linhas if d == "torre"))


def _passou_da_folga(ultimo: datetime | None, agora: datetime) -> bool:
    if ultimo is None:
        return True
    if ultimo.tzinfo is None:
        ultimo = ultimo.replace(tzinfo=UTC)
    return agora - ultimo > FOLGA_DE_REGISTRO_DE_ACESSO
