"""Conceder e revogar acesso.

A ESCRITA NÃO ACONTECE AQUI: acontece na função `conceder_acesso` do banco. A
aplicação não tem `grant` para alterar `papel_id`, `acesso_irrestrito`
ou `usuario_escopo` — tem `execute` na função.

O QUE ISSO PROTEGE, E O QUE NÃO PROTEGE. A função NÃO é fronteira de
autorização: quem tem a connection string a chama direto, escolhendo
`quem_concede`, e concede o que quiser a quem quiser — o banco não distingue "a
aplicação agindo por um administrador" de "alguém com a credencial da
aplicação".

    PROTEGE     estado inválido (a função valida papel, prazo e torre), caminho
                futuro na aplicação que esqueça as regras, e a existência da
                trilha em `usuario_auditoria`
    NÃO PROTEGE contra quem detém a credencial do banco

**A fronteira de autorização é esta camada, em Python.** `exigir_administrador`
abaixo é o controle real; a função é integridade e trilha. Concessão por um
serviço separado, com credencial que o processo do painel não possui, é mudança
de arquitetura e está registrada em `seguranca/ARQUITETURA.md`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import (
    Papel as PapelRegistro,
)
from app.banco.tabelas_acesso import (
    Usuario,
    UsuarioEscopo,
)
from app.casos_de_uso.achar_ou_cadastrar_pessoa import ligar_pessoa_de_quem_pode_ser_owner
from app.dominio.erros import NaoAutorizado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.limites_de_entrada import exigir_torres_de_acesso
from app.dominio.perfil_pelo_grupo import (
    GruposDosPerfis,
    OrigemDoPerfil,
    exigir_concessao_manual,
    origem_do_perfil,
    pode_editar_perfil,
)
from app.seguranca.cache_de_autorizacao import esquecer_em_todos


@dataclass(frozen=True, slots=True)
class Concessao:
    """O que se quer que a pessoa passe a alcançar."""

    papel: str | None
    acesso_irrestrito: bool = False
    externo: bool = False
    expira_em: date | None = None
    torres: tuple[str, ...] = ()
    #: O `concedido_em` que a tela viu ao abrir o formulário.
    #:
    #: NULO NÃO É CURINGA: afirma "vi esta pessoa sem concessão nenhuma", e só
    #: passa se o banco também estiver sem — é o caso da primeira concessão, e
    #: nada além dele. Sem a versão, dois administradores editando a mesma pessoa
    #: fazem o segundo apagar o primeiro, sem conflito e sem aviso.
    #:
    #: OBRIGATÓRIO (e `kw_only` só para poder sê-lo depois de campos com padrão):
    #: omitir o campo afirmaria "vi sem concessão" sem ter olhado, e é por dentro
    #: que passam as chamadas que ninguém revisa como entrada. Assim, esquecer é
    #: `TypeError` na hora, e não sobrescrita silenciosa meses depois.
    versao_vista: datetime | None = field(kw_only=True)


@dataclass(frozen=True, slots=True)
class LinhaDeAcesso:
    """Uma pessoa, na tela de administração."""

    id: UUID
    nome: str
    email: str
    ativo: bool
    papel: str | None
    acesso_irrestrito: bool
    externo: bool
    expira_em: date | None
    torres: tuple[str, ...]
    concedido_por: str | None
    concedido_em: str | None
    #: `grupo` quando o perfil vem do grupo do Entra; `portal` quando foi dado pela tela;
    #: `sistema` sem autor quando o grupo não decide (conta não classificada, carga).
    origem_do_perfil: OrigemDoPerfil = OrigemDoPerfil.PORTAL
    #: O grupo do Entra de onde o perfil veio, pelo nome do perfil (Superusuário, Owner, Comum).
    grupo_do_perfil: str | None = None
    #: Convidado B2B, classificado no login; nulo é conta ainda não classificada.
    convidado: bool | None = None
    #: Se a tela muda o perfil desta conta: a mesma regra do `PUT /acessos/{id}`.
    pode_editar_perfil: bool = True


def exigir_administrador(usuario: UsuarioAtual) -> None:
    if usuario.papel is None or not usuario.papel.administra_acessos:
        raise NaoAutorizado("Seu perfil não administra acessos.")


def listar(
    sessao: Session, *, solicitante: UsuarioAtual, modo: GruposDosPerfis | None = None
) -> list[LinhaDeAcesso]:
    """Lista todas as pessoas, o que cada uma alcança e de onde vem o perfil (grupo ou portal).

    Args:
        modo: o perfil pelo grupo, ou nulo com o modo desligado. Ligado, o perfil sem autor
            de concessão veio do grupo; o dado à mão (legado ou externo) vem do portal.
    """
    exigir_administrador(solicitante)

    registros_de_papel = list(sessao.scalars(select(PapelRegistro)))
    papeis = {p.id: p.codigo for p in registros_de_papel}
    nomes_dos_papeis = {p.id: p.nome for p in registros_de_papel}
    nomes = {u.id: u.nome for u in sessao.scalars(select(Usuario))}

    # Uma consulta para todo o escopo, agrupada em memória. Buscar por pessoa
    # seria N+1 numa tela que existe justamente para ver todo mundo de uma vez.
    escopos: dict[UUID, dict[str, list[str]]] = {}
    for linha in sessao.execute(
        select(UsuarioEscopo.usuario_id, UsuarioEscopo.dimensao, UsuarioEscopo.valor)
    ).all():
        escopos.setdefault(linha.usuario_id, {}).setdefault(linha.dimensao, []).append(
            linha.valor
        )

    pessoas = sessao.scalars(select(Usuario).order_by(Usuario.nome)).all()
    origens = {
        pessoa.id: origem_do_perfil(
            modo=modo,
            convidado=pessoa.convidado,
            email=str(pessoa.email),
            concedido_por=pessoa.papel_concedido_por,
        )
        for pessoa in pessoas
    }
    return [
        LinhaDeAcesso(
            id=pessoa.id,
            nome=pessoa.nome,
            email=str(pessoa.email),
            ativo=pessoa.ativo,
            papel=papeis.get(pessoa.papel_id),
            acesso_irrestrito=pessoa.acesso_irrestrito,
            externo=pessoa.externo,
            expira_em=pessoa.acesso_expira_em,
            torres=tuple(sorted(escopos.get(pessoa.id, {}).get("torre", []))),
            concedido_por=nomes.get(pessoa.papel_concedido_por),
            concedido_em=(
                pessoa.papel_concedido_em.isoformat()
                if pessoa.papel_concedido_em
                else None
            ),
            origem_do_perfil=origens[pessoa.id],
            grupo_do_perfil=(
                nomes_dos_papeis.get(pessoa.papel_id)
                if origens[pessoa.id] is OrigemDoPerfil.GRUPO
                else None
            ),
            convidado=pessoa.convidado,
            pode_editar_perfil=pode_editar_perfil(
                modo=modo, convidado=pessoa.convidado, email=str(pessoa.email)
            ),
        )
        for pessoa in pessoas
    ]


#: P83 (provisório): a data de expiração do acesso não tem limite, nem no passado nem no
#: ano 9999, e a conta desativada também recebe concessão.
PRAZO_DO_ACESSO_SEM_LIMITE = True
CONTA_DESATIVADA_RECEBE_CONCESSAO = True


def _conferir_provisorios(sessao: Session, alvo: UUID, concessao: Concessao) -> None:
    """As regras da concessão ainda em decisão (P83): prazo e conta desativada."""
    expira = concessao.expira_em
    if not PRAZO_DO_ACESSO_SEM_LIMITE and expira is not None and expira < date.today():
        raise RegraViolada("A data de expiração do acesso já passou.")
    if not CONTA_DESATIVADA_RECEBE_CONCESSAO:
        conta = sessao.get(Usuario, alvo)
        if conta is not None and not conta.ativo:
            raise RegraViolada("A conta está desativada: reative antes de conceder acesso.")


def conceder(
    sessao: Session,
    *,
    alvo: UUID,
    concessao: Concessao,
    solicitante: UsuarioAtual,
    modo: GruposDosPerfis | None = None,
) -> None:
    """Aplica a concessão pela função do banco.

    Args:
        modo: o perfil pelo grupo, ou nulo com o modo desligado. Ligado, a tela só concede
            acesso externo, com prazo, ao convidado de domínio que não é parceiro.
    Raises:
        Conflito: com o modo ligado, o perfil da conta vem do grupo do Entra (409).
        RegraViolada: com o modo ligado, a tela pediu Superusuário ou tirou a marca de externo.
    """
    exigir_administrador(solicitante)

    if alvo == solicitante.id:
        # Não é paranoia: administrador que se rebaixa por engano fica sem
        # conseguir se consertar, e quem conserta é quem tem o mesmo papel — que
        # pode não existir. Pior ainda seria alguém se conceder mais do que tem.
        raise RegraViolada(
            "Ninguém altera o próprio acesso. Peça a outra pessoa que administre o portal."
        )
    if modo is not None:
        _exigir_concessao_manual(sessao, alvo, concessao, modo)
    exigir_torres_de_acesso(concessao.torres)
    _conferir_provisorios(sessao, alvo, concessao)

    try:
        sessao.execute(
            text(
                "select conceder_acesso("
                ":alvo, :quem, :papel, :irrestrito, :externo, :expira, :torres, :versao)"
            ),
            {
                "alvo": alvo,
                "quem": solicitante.id,
                "papel": concessao.papel,
                "irrestrito": concessao.acesso_irrestrito,
                "externo": concessao.externo,
                "expira": concessao.expira_em,
                "torres": list(concessao.torres),
                "versao": concessao.versao_vista,
            },
        )
    except DBAPIError as erro:
        # A função levanta `raise exception` com mensagem escrita para gente:
        # "Acesso externo exige prazo", "Papel desconhecido". Traduzir para
        # `RegraViolada` faz o front mostrar o texto certo em vez de 500.
        raise RegraViolada(_mensagem_do_banco(erro)) from erro

    # A função escreveu por SQL, por fora do ORM, então o mapa de identidade da
    # sessão continua com os valores antigos: qualquer leitura seguinte NESTA
    # sessão devolveria o acesso anterior, inclusive uma que decidisse permissão.
    # Expira só o alvo — `expire_all()` descartaria o estado de objetos sem
    # relação com a concessão, e o efeito apareceria longe daqui.
    alterado = sessao.get(Usuario, alvo)
    if alterado is not None:
        sessao.expire(alterado)
        ligar_pessoa_de_quem_pode_ser_owner(sessao, alterado, solicitante.id)

    # Mesmo motivo do `expire` acima, uma camada adiante: papel e escopo ficam em
    # memória por `autorizacao_cache_segundos` (ver
    # `app/seguranca/cache_de_autorizacao.py`), e sem esta linha a concessão que
    # acabou de ser gravada só valeria quando a entrada vencesse. É o que faz a
    # revogação pela TELA valer no ato. Revogação por SQL direto no banco não
    # passa por aqui e segue limitada ao TTL.
    esquecer_em_todos(alvo)


def _exigir_concessao_manual(
    sessao: Session, alvo: UUID, concessao: Concessao, modo: GruposDosPerfis
) -> None:
    """Confere o fluxo manual com o perfil pelo grupo ligado (convidado, parceiro, Superusuário).

    A conta é lida travada (`for update`) e relida do banco: o login que a classifica ao
    mesmo tempo espera esta transação, ou esta espera o login e confere o que ele gravou.
    """
    conta = sessao.scalar(
        select(Usuario)
        .where(Usuario.id == alvo)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if conta is None:
        return  # a função do banco responde "Usuário não encontrado."
    administra = bool(
        concessao.papel
        and sessao.scalar(
            select(PapelRegistro.administra_acessos).where(
                PapelRegistro.codigo == concessao.papel
            )
        )
    )
    exigir_concessao_manual(
        conta_convidada=conta.convidado,
        email=str(conta.email),
        papel_pedido=concessao.papel,
        externo_pedido=concessao.externo,
        papel_administra=administra,
        modo=modo,
    )


def definir_situacao(
    sessao: Session,
    *,
    alvo: UUID,
    ativa: bool,
    solicitante: UsuarioAtual,
) -> None:
    """Liga e desliga uma conta. É a REMOÇÃO do produto.

    NÃO EXISTE APAGAR PESSOA, e não é omissão: chaves estrangeiras apontam para
    `usuario`, e apagar o autor apagaria a autoria. Desligar preserva o histórico e tira o acesso.

    A ESCRITA É `update` DIRETO, e não pela função `conceder_acesso`: `ativo` não
    é concessão. A trilha não se perde — o gatilho `auditar_acesso_do_usuario`
    vigia `ativo` junto com `papel_id`, e o autor vem do `SET LOCAL` que toda
    requisição autenticada carimba.
    """
    exigir_administrador(solicitante)

    if alvo == solicitante.id:
        # Mesma razão de `conceder`: quem se desliga não consegue se religar, e
        # quem religa é outro administrador — que pode não existir.
        raise RegraViolada(
            "Ninguém desativa a própria conta. Peça a outra pessoa que administre o portal."
        )

    registro = sessao.get(Usuario, alvo)
    if registro is None:
        raise RegraViolada("Pessoa não encontrada.")

    if registro.ativo == ativa:
        # Sem isto, dois cliques seguidos gravariam duas linhas na trilha, a
        # segunda dizendo que `ativo` mudou de `false` para `false`.
        return

    # O CADEADO, e só quando o alvo administra: ver
    # `0010_ultimo_administrador.sql`. Desativar um leitor não pode deixar a
    # plataforma sem administrador, e serializar essas operações com as outras
    # criaria recusas sem motivo.
    #
    # O ARGUMENTO SEQUENCIAL NÃO BASTA: "para desativar é preciso ser
    # administrador ativo, e ninguém desativa a própria conta, logo quem pede
    # sempre permanece" está certo em série e é inútil com duas transações ao
    # mesmo tempo — cada uma olha antes de a outra escrever, e as duas escrevem
    # em linhas diferentes, então nada as serializa. Sem o cadeado, dois
    # administradores desativando um ao outro em paralelo terminam com ZERO
    # ativos.
    alvo_administra = bool(
        registro.papel_id
        and sessao.scalar(
            select(PapelRegistro.administra_acessos).where(
                PapelRegistro.id == registro.papel_id, PapelRegistro.ativo
            )
        )
    )

    if not ativa and alvo_administra:
        # `try`, e não esperar: esperar cria deadlock. `carregar()` já carimbou
        # `ultimo_acesso_em` de quem pede, o que TRAVA a linha dele; se as duas
        # transações esperassem o cadeado, cada uma seguraria a linha que a
        # outra quer. Ver o bloco DEADLOCK em `0010_ultimo_administrador.sql`.
        if not sessao.scalar(
            text(
                "select pg_try_advisory_xact_lock("
                "chave_do_cadeado_de_administradores())"
            )
        ):
            raise RegraViolada(
                "Outra alteração de acesso está em andamento. "
                "Tente de novo em instantes."
            )
    registro.ativo = ativa
    sessao.flush()

    # DEPOIS da escrita, e sob o cadeado: se esta foi a última conta que
    # administrava, a exceção desfaz tudo. Conferir antes exigiria prever qual
    # campo importa; conferir depois pergunta direto o que se quer saber.
    if not ativa and alvo_administra:
        try:
            sessao.execute(text("select exigir_administrador_restante()"))
        except DBAPIError as erro:
            # Sem esta tradução a recusa chega como 500. A função levanta com
            # texto escrito para quem administra ler — o mesmo tratamento que
            # `conceder` já dava, e que aqui faltava.
            raise RegraViolada(_mensagem_do_banco(erro)) from erro

    # A permissão antiga não pode continuar sendo servida de memória.
    #
    # `conceder` já fazia isto, e não fazer aqui criaria a incoerência de
    # REBAIXAR alguém valer no ato e REMOVER a pessoa levar até o TTL do cache.
    esquecer_em_todos(alvo)


#: SQLSTATE de `raise exception` em PL/pgSQL.
#:
#: É o que a nossa função levanta, com texto escrito para gente ler: "Acesso
#: externo exige prazo", "Torre desconhecida: X". Qualquer OUTRO código vem do
#: Postgres, não de nós.
ERRO_LEVANTADO_PELA_FUNCAO = "P0001"


def _mensagem_do_banco(erro: DBAPIError) -> str:
    """Só repassa mensagem que a NOSSA função escreveu.

    O FILTRO É POR SQLSTATE, e não pela primeira linha do erro. Devolver a
    primeira linha de qualquer erro entregaria a forma do schema na tela:

        insert or update on table "usuario" violates foreign key constraint
        "usuario_papel_concedido_por_fkey"

    Nome de tabela e nome de constraint são informação para quem está procurando
    por onde entrar.
    """
    original = getattr(erro, "orig", None)
    codigo = getattr(original, "pgcode", None)

    if codigo == ERRO_LEVANTADO_PELA_FUNCAO:
        bruto = str(getattr(original, "diag", None) and original.diag.message_primary
                    or original)
        return bruto.strip().splitlines()[0]

    # Falha inesperada: o detalhe fica no log, pela cadeia de exceções.
    return "Falha ao aplicar a concessão."
