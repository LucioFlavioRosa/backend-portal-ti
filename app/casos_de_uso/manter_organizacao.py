"""Consultar e manter torres, N2, áreas e pessoas."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Text, cast, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.banco.busca_por_palavras import contem_todas
from app.banco.gravar import alterar, inserir
from app.banco.tabelas_acesso import Usuario, UsuarioEscopo
from app.banco.tabelas_ativos import Ativo, AtivoAuditoria
from app.banco.tabelas_organizacao import N2, LiderDaTi, LiderDaTorre, Pessoa, Torre
from app.casos_de_uso.torre_dos_bps import ler_torre_dos_bps
from app.dominio.busca_por_palavras import palavras
from app.dominio.erros import Conflito, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.organizacao import codigo_do_nome, o_que_impede_remover
from app.dominio.politica import e_superusuario
from app.dominio.torre_dos_bps import FALTA_A_TORRE_DOS_BPS
from app.esquemas.organizacao import (
    BusinessPartnerNovo,
    LiderDaTorreEdicao,
    LiderDaTorreNovo,
    LiderDaTorreSaida,
    LiderEdicao,
    LiderSaida,
    LiderUnicoDaTorre,
    Movimento,
    N2Edicao,
    N2Novo,
    N2Saida,
    OrganizacaoSaida,
    PessoaEdicao,
    PessoaNova,
    PessoaSaida,
    TorreEdicao,
    TorreNova,
    TorreSaida,
)

TETO_DA_BUSCA = 50
#: O grupo dos BPs vai por último: ele não ocupa lugar na fila das torres.
ORDEM_DA_TORRE = (Torre.business_partners, Torre.ordem, Torre.nome)
ORDEM_DO_N2 = (N2.ordem, N2.nome)
ORDEM_DO_LIDER = (LiderDaTorre.ordem, LiderDaTorre.nome)
#: O título da torre dos BPs na árvore do Tech for Business.
GRUPO_DE_BPS = "Business Partners"
_TORRE_DOS_BPS_FICA_POR_ULTIMO = (
    "A torre dos BPs fica por último e não se move. Tire a marca dela para movê-la."
)
_TRAVA_DA_MARCA = "torre_dos_bps"

_TORRE_REPETIDA = "Já existe uma torre com este nome. Use outro nome ou edite a existente."
_N2_REPETIDO = "Já existe um N2 com este nome nesta torre. Use outro nome ou edite o existente."
_LIDER_REPETIDO = "Esta torre já tem um líder com este nome. Use outro nome ou edite o existente."
_PESSOA_REPETIDA = "Já existe uma pessoa com este e-mail. Procure por ele e edite o cadastro."


# -- leitura ------------------------------------------------------------------


def consultar(sessao: Session) -> OrganizacaoSaida:
    n2_por_torre: dict[str, list[N2Saida]] = {}
    for n2 in sessao.scalars(select(N2).order_by(*ORDEM_DO_N2)):
        n2_por_torre.setdefault(n2.torre_id, []).append(N2Saida.model_validate(n2))
    lideres = lideres_por_torre(sessao)
    lider = sessao.get(LiderDaTi, True)

    return OrganizacaoSaida(
        lider=LiderSaida.model_validate(lider) if lider else None,
        torres=[
            _torre_saida(t, n2_por_torre.get(t.id, []), lideres.get(t.id, []))
            for t in sessao.scalars(select(Torre).order_by(*ORDEM_DA_TORRE))
        ],
    )


def lideres_por_torre(sessao: Session) -> dict[str, list[LiderDaTorreSaida]]:
    """Lista os líderes de cada torre na ordem do organograma (líder, gestor, liderança)."""
    lideres: dict[str, list[LiderDaTorreSaida]] = {}
    for x in sessao.scalars(_em_vigor(select(LiderDaTorre)).order_by(*ORDEM_DO_LIDER)):
        lideres.setdefault(x.torre_id, []).append(LiderDaTorreSaida.model_validate(x))
    return lideres


def nome_do_lider(lideres: list[LiderDaTorreSaida]) -> str | None:
    """Diz o nome do líder da torre (líder, liderança, subtítulo do organograma).

    Returns:
        Os nomes dos líderes em vigor, unidos por " · "; nulo sem nenhum. O texto antigo
        de `torre.lider` não aparece mais (P98).
    """
    return " · ".join(x.nome for x in lideres) or None


def _em_vigor(consulta):  # noqa: ANN001, ANN202
    """Filtra os líderes em vigor: o substituído fica só para o histórico."""
    return consulta.where(LiderDaTorre.ativo)


def carimbo_da_estrutura(sessao: Session) -> tuple:
    """Muda a cada edição da estrutura, inclusive remoção: versiona a fotografia das telas.

    Uma consulta só, e barata: são algumas dezenas de linhas. Toda edição carimba
    `atualizado_em`, e a contagem pega a remoção. A pessoa que lidera uma torre conta: o nome
    do líder na árvore é o dela.
    """
    lideres = select(LiderDaTorre.pessoa_id).where(LiderDaTorre.ativo)
    return tuple(
        sessao.execute(
            select(
                select(func.max(Torre.atualizado_em)).scalar_subquery(),
                select(func.count()).select_from(Torre).scalar_subquery(),
                select(func.max(N2.atualizado_em)).scalar_subquery(),
                select(func.count()).select_from(N2).scalar_subquery(),
                select(func.max(LiderDaTorre.atualizado_em)).scalar_subquery(),
                select(func.count()).select_from(LiderDaTorre).scalar_subquery(),
                select(LiderDaTi.atualizado_em).scalar_subquery(),
                select(func.max(Pessoa.atualizado_em))
                .where(Pessoa.id.in_(lideres))
                .scalar_subquery(),
            )
        ).one()
    )


#: P81 (provisório): quem lê o inventário vê o e-mail de todas as pessoas do cadastro.
QUEM_LE_VE_EMAIL_DAS_PESSOAS = True


def buscar_pessoas(sessao: Session, q: str | None, leitor: UsuarioAtual) -> list[PessoaSaida]:
    """Busca pessoas do cadastro pelas palavras do nome ou do e-mail (pessoas, cadastro, lista).

    Args:
        leitor: quem pede; sem ver e-mail (P81), recebe a lista sem eles.
    """
    consulta = select(Pessoa).order_by(Pessoa.nome).limit(TETO_DA_BUSCA)
    termos = palavras(q)
    if termos:
        consulta = consulta.where(contem_todas([Pessoa.nome, Pessoa.email], termos))
    pessoas = [_pessoa_saida(p) for p in sessao.scalars(consulta)]
    if QUEM_LE_VE_EMAIL_DAS_PESSOAS or e_superusuario(leitor):
        return pessoas
    return [p.model_copy(update={"email": None}) for p in pessoas]


# -- torres -------------------------------------------------------------------


def cadastrar_torre(sessao: Session, dados: TorreNova, autor: UsuarioAtual) -> TorreSaida:
    registro = Torre(
        id=codigo_do_nome(dados.nome),
        nome=dados.nome,
        ativo=True,
        ordem=_proxima_ordem(sessao, select(func.max(Torre.ordem))),
        business_partners=False,
        versao=1,
        criado_por=autor.id,
    )
    return _torre_saida(inserir(sessao, registro, ao_colidir=_TORRE_REPETIDA), [], [])


def editar_torre(sessao: Session, id: str, dados: TorreEdicao) -> TorreSaida:
    """Edita o nome, o status e a marca de torre dos BPs, com versão otimista (renomear, marcar).

    Marcar a torre tira a marca de quem a tinha; os ativos e os itens não mudam de valor.

    Args:
        dados: `business_partners` nulo deixa a marca como está.
    Raises:
        Conflito: versão desatualizada, ou nome em uso.
    """
    registro = _para_editar(sessao, Torre, id, dados.versao)

    def mudanca() -> None:
        registro.nome = dados.nome
        registro.ativo = dados.ativo
        if dados.business_partners is not None:
            _marcar_como_torre_dos_bps(sessao, registro, dados.business_partners)
        _carimbar(registro)

    alterar(sessao, registro, mudanca, ao_colidir=_TORRE_REPETIDA)
    n2 = sessao.scalars(select(N2).where(N2.torre_id == id).order_by(*ORDEM_DO_N2))
    lideres = sessao.scalars(
        _em_vigor(select(LiderDaTorre))
        .where(LiderDaTorre.torre_id == id)
        .order_by(*ORDEM_DO_LIDER)
    )
    return _torre_saida(
        registro,
        [N2Saida.model_validate(item) for item in n2],
        [LiderDaTorreSaida.model_validate(item) for item in lideres],
    )


def travar_a_marca(sessao: Session) -> None:
    """Trava, até o fim da transação, quem lê ou troca a marca da torre dos BPs (serializar).

    Cadastrar BP e trocar a marca usam a mesma trava: o BP nunca entra na torre que acabou de
    perder a marca.
    """
    sessao.execute(select(func.pg_advisory_xact_lock(func.hashtext(_TRAVA_DA_MARCA))))


def _marcar_como_torre_dos_bps(sessao: Session, registro: Torre, marcar: bool) -> None:
    """Põe ou tira a marca da torre; marcar tira a marca da torre que a tinha (uma só, sem migrar).

    Uma trava de transação serializa duas trocas ao mesmo tempo: o índice único de `torre` só
    deixaria uma passar, com a frase errada. A torre que perde a marca também ganha versão: quem
    a tinha aberta vê o 409 e recarrega.
    """
    if registro.business_partners == marcar:
        return
    travar_a_marca(sessao)
    if marcar:
        for anterior in sessao.scalars(
            select(Torre).where(Torre.business_partners, Torre.id != registro.id).with_for_update()
        ):
            anterior.business_partners = False
            _carimbar(anterior)
        # O índice único confere a cada comando: a marca antiga sai antes de a nova entrar.
        sessao.flush()
    registro.business_partners = marcar


def mover_torre(sessao: Session, id: str, movimento: Movimento) -> OrganizacaoSaida:
    alvo = sessao.get(Torre, id)
    if alvo is None:
        raise NaoEncontrado("Torre não encontrada.")
    if alvo.business_partners:
        raise RegraViolada(_TORRE_DOS_BPS_FICA_POR_ULTIMO)
    _trocar_com_a_vizinha(sessao, Torre, ~Torre.business_partners, ORDEM_DA_TORRE, id, movimento)
    return consultar(sessao)


def remover_torre(sessao: Session, id: str) -> None:
    registro = sessao.get(Torre, id, with_for_update=True)
    if registro is None:
        raise NaoEncontrado("Torre não encontrada.")
    # A mesma trava da concessão de acesso (0019): o escopo não tem chave estrangeira,
    # e só ela impede contar zero acessos enquanto alguém concede um.
    sessao.execute(select(func.pg_advisory_xact_lock(func.chave_da_torre(id))))
    _apagar_os_lideres_sem_historico(sessao, id)
    _remover(
        sessao,
        registro,
        "Esta torre",
        sistemas=_contar(sessao, select(func.count()).where(Ativo.torre_id == id)),
        n2=_contar(sessao, select(func.count()).where(N2.torre_id == id)),
        lideres=_contar(
            sessao, _em_vigor(select(func.count())).where(LiderDaTorre.torre_id == id)
        ),
        acessos=_contar(
            sessao,
            select(func.count()).where(
                UsuarioEscopo.dimensao == "torre", UsuarioEscopo.valor == id
            ),
        ),
    )


# -- N2 -----------------------------------------------------------------------


def cadastrar_n2(sessao: Session, dados: N2Novo, autor: UsuarioAtual) -> N2Saida:
    _exigir_torre(sessao, dados.torre_id)
    registro = N2(
        id=codigo_do_nome(f"{dados.torre_id} {dados.nome}"),
        torre_id=dados.torre_id,
        nome=dados.nome,
        owner=dados.owner,
        ordem=_proxima_ordem(
            sessao, select(func.max(N2.ordem)).where(N2.torre_id == dados.torre_id)
        ),
        versao=1,
        criado_por=autor.id,
    )
    return N2Saida.model_validate(inserir(sessao, registro, ao_colidir=_N2_REPETIDO))


def cadastrar_business_partner(
    sessao: Session, dados: BusinessPartnerNovo, autor: UsuarioAtual
) -> N2Saida:
    """Cadastra um BP na torre marcada como dos BPs (novo BP, parceiro de negócio, item).

    O BP é um item da torre, o mesmo registro que o N2 é nas outras.

    Raises:
        Conflito: nenhuma torre está marcada como dos BPs, ou o nome já está na torre.
    """
    travar_a_marca(sessao)
    grupo = ler_torre_dos_bps(sessao).torre_id
    if grupo is None:
        raise Conflito(FALTA_A_TORRE_DOS_BPS)
    return cadastrar_n2(sessao, N2Novo(torre_id=grupo, nome=dados.nome, owner=dados.owner), autor)


def mover_n2(sessao: Session, id: str, movimento: Movimento) -> OrganizacaoSaida:
    alvo = sessao.get(N2, id)
    if alvo is None:
        raise NaoEncontrado("N2 não encontrado.")
    _trocar_com_a_vizinha(sessao, N2, N2.torre_id == alvo.torre_id, ORDEM_DO_N2, id, movimento)
    return consultar(sessao)


def remover_n2(sessao: Session, id: str) -> None:
    # O BP de negócio também é um N2 (um item da torre dos BPs).
    _remover_se_nenhum_ativo_usa(
        sessao,
        N2,
        id,
        or_(Ativo.n2_id == id, Ativo.bp_n2_id == id),
        "Este N2",
        "N2 não encontrado.",
    )


# -- líderes da torre -----------------------------------------------------------


def _apagar_os_lideres_sem_historico(sessao: Session, torre_id: str) -> None:
    """Apaga os líderes substituídos da torre que nenhum histórico de ativo cita (remover).

    O substituído que a trilha de algum ativo cita fica, para o histórico dizer o nome; com
    ele, a torre não se apaga.

    Raises:
        Conflito: algum líder substituído da torre está no histórico de um ativo.
    """
    citado = (
        select(AtivoAuditoria.id)
        .where(
            AtivoAuditoria.campo == "lider_da_torre_id",
            or_(
                AtivoAuditoria.valor_anterior == cast(LiderDaTorre.id, Text),
                AtivoAuditoria.valor_novo == cast(LiderDaTorre.id, Text),
            ),
        )
        .exists()
    )
    substituidos = (LiderDaTorre.torre_id == torre_id) & ~LiderDaTorre.ativo
    if _contar(sessao, select(func.count()).where(substituidos, citado)):
        raise Conflito(_LIDER_NO_HISTORICO)
    sessao.execute(delete(LiderDaTorre).where(substituidos))


def cadastrar_lider_da_torre(
    sessao: Session, dados: LiderDaTorreNovo, autor: UsuarioAtual
) -> LiderDaTorreSaida:
    """Cadastra o líder da torre sem líder, uma pessoa do cadastro (líder, gestor da torre).

    Raises:
        RegraViolada: a torre já tem líder (trocar é `definir_lider_unico_da_torre`), ou
            falta a pessoa, ou ela não está no cadastro.
    """
    _exigir_torre(sessao, dados.torre_id)
    if _contar(
        sessao, _em_vigor(select(func.count())).where(LiderDaTorre.torre_id == dados.torre_id)
    ):
        raise RegraViolada(_TORRE_JA_TEM_LIDER)
    if dados.pessoa_id is None:
        raise RegraViolada(_PESSOA_DO_LIDER)
    registro = _lider_da_pessoa(sessao, dados.torre_id, dados.pessoa_id, autor)
    sessao.flush()
    sessao.refresh(registro)
    return LiderDaTorreSaida.model_validate(registro)


def editar_lider_da_torre(
    sessao: Session, id: UUID, dados: LiderDaTorreEdicao
) -> LiderDaTorreSaida:
    """Renomeia o líder da torre, com versão otimista (editar, corrigir, trocar o nome).

    Raises:
        Conflito: versão desatualizada ou nome repetido na torre.
    """
    registro = _lider_em_vigor(_para_editar(sessao, LiderDaTorre, id, dados.versao))
    if registro.pessoa_id is not None:
        raise RegraViolada(_NOME_VEM_DA_PESSOA)

    def mudanca() -> None:
        registro.nome = dados.nome
        _carimbar(registro)

    return LiderDaTorreSaida.model_validate(
        alterar(sessao, registro, mudanca, ao_colidir=_LIDER_REPETIDO)
    )


def mover_lider_da_torre(sessao: Session, id: UUID, movimento: Movimento) -> OrganizacaoSaida:
    """Troca o líder de lugar com o vizinho na fila da torre (ordem, posição)."""
    alvo = sessao.get(LiderDaTorre, id)
    if alvo is None:
        raise NaoEncontrado("Líder não encontrado.")
    _lider_em_vigor(alvo)
    filtro = (LiderDaTorre.torre_id == alvo.torre_id) & LiderDaTorre.ativo
    _trocar_com_a_vizinha(sessao, LiderDaTorre, filtro, ORDEM_DO_LIDER, id, movimento)
    return consultar(sessao)


def remover_lider_da_torre(sessao: Session, id: UUID) -> None:
    """Retira o líder da torre que nenhum ativo usa (apagar, excluir).

    Raises:
        Conflito: algum ativo, inclusive desativado, tem este líder.
        RegraViolada: o líder já foi substituído (fica para o histórico).
    """
    alvo = sessao.get(LiderDaTorre, id)
    if alvo is not None:
        _lider_em_vigor(alvo)
    _remover_se_nenhum_ativo_usa(
        sessao,
        LiderDaTorre,
        id,
        Ativo.lider_da_torre_id == id,
        "Este líder",
        "Líder não encontrado.",
    )


_PESSOA_DO_LIDER = "Escolha o líder entre as pessoas cadastradas."
_TORRE_JA_TEM_LIDER = "Esta torre já tem líder. Para trocar, use a troca de líder."
_LIDER_SUBSTITUIDO = "Este líder já foi substituído e fica só no histórico."
_NOME_VEM_DA_PESSOA = "O nome do líder vem da pessoa: corrija o nome no cadastro de pessoas."
_LIDER_NO_HISTORICO = (
    "Esta torre tem líderes no histórico dos sistemas: desative a torre em vez de apagá-la."
)


def _lider_em_vigor(lider: LiderDaTorre) -> LiderDaTorre:
    """Recusa o líder substituído nas rotas antigas (fora de vigor, histórico).

    Raises:
        RegraViolada: o líder já foi substituído.
    """
    if not lider.ativo:
        raise RegraViolada(_LIDER_SUBSTITUIDO)
    return lider


def definir_lider_unico_da_torre(
    sessao: Session, torre_id: str, dados: LiderUnicoDaTorre, autor: UsuarioAtual
) -> TorreSaida:
    """Define o líder único da torre, uma pessoa do cadastro, ou o tira (trocar, escolher).

    O líder da pessoa ganha uma linha nova, ou volta a de quando ela já foi líder ali. Os
    líderes anteriores saem de vigor sem ser apagados, para o histórico dizer o nome de
    antes, e os ativos deles passam ao novo, cada um com a versão seguinte e a troca na
    trilha. Com `pessoa_id` nulo, a torre fica sem líder. Vale para a torre dos BPs também.

    Raises:
        Conflito: versão da torre desatualizada, ou tirar o líder que algum ativo usa.
        RegraViolada: pessoa fora do cadastro.
    """
    torre = _para_editar(sessao, Torre, torre_id, dados.versao)
    atuais = list(
        sessao.scalars(
            _em_vigor(select(LiderDaTorre))
            .where(LiderDaTorre.torre_id == torre_id)
            .with_for_update()
        )
    )
    fica = (
        _lider_da_pessoa(sessao, torre_id, dados.pessoa_id, autor) if dados.pessoa_id else None
    )
    _passar_os_ativos(sessao, [x for x in atuais if x is not fica], fica)
    _carimbar(torre)
    sessao.flush()
    n2 = sessao.scalars(select(N2).where(N2.torre_id == torre_id).order_by(*ORDEM_DO_N2))
    if fica is not None:
        sessao.refresh(fica)
    return _torre_saida(
        torre,
        [N2Saida.model_validate(x) for x in n2],
        [LiderDaTorreSaida.model_validate(fica)] if fica is not None else [],
    )


def _lider_da_pessoa(
    sessao: Session, torre_id: str, pessoa_id: UUID, autor: UsuarioAtual
) -> LiderDaTorre:
    """Devolve a linha do líder da pessoa na torre: a que já é, a de antes religada ou nova.

    Raises:
        RegraViolada: a pessoa não está no cadastro.
    """
    pessoa = sessao.get(Pessoa, pessoa_id)
    if pessoa is None:
        raise RegraViolada(_PESSOA_DO_LIDER)
    ja_foi = sessao.scalars(
        select(LiderDaTorre)
        .where(LiderDaTorre.torre_id == torre_id, LiderDaTorre.pessoa_id == pessoa_id)
        .order_by(LiderDaTorre.ativo.desc(), LiderDaTorre.criado_em.desc())
        .limit(1)
        .with_for_update()
    ).first()
    if ja_foi is None:
        novo = LiderDaTorre(
            torre_id=torre_id,
            nome=pessoa.nome,
            pessoa_id=pessoa.id,
            ordem=1,
            versao=1,
            criado_por=autor.id,
        )
        return inserir(sessao, novo, ao_colidir=_ALGUEM_ALTEROU)
    if not ja_foi.ativo:
        ja_foi.ativo = True
        _carimbar(ja_foi)
    return ja_foi


def _passar_os_ativos(
    sessao: Session, saem: list[LiderDaTorre], fica: LiderDaTorre | None
) -> None:
    """Tira de vigor os líderes substituídos e passa os ativos deles ao novo (trocar, tirar).

    Cada ativo muda pela sessão, com a versão seguinte: o gatilho da trilha grava o líder
    de antes e o de depois.

    Raises:
        Conflito: sem líder novo, algum ativo ainda usa um dos que saem.
    """
    ativos = list(
        sessao.scalars(
            select(Ativo)
            .where(Ativo.lider_da_torre_id.in_([x.id for x in saem]))
            .with_for_update()
        )
    )
    if fica is None and ativos:
        raise Conflito(o_que_impede_remover("Este líder", sistemas=len(ativos)))
    for a in ativos:
        a.lider_da_torre_id = fica.id
        _carimbar(a)
    for x in saem:
        x.ativo = False
        _carimbar(x)


def _remover_se_nenhum_ativo_usa(  # noqa: PLR0913
    sessao: Session,
    tabela,  # noqa: ANN001
    id: str | UUID,
    usado_pelo_ativo,  # noqa: ANN001
    quem: str,
    nao_achado: str,
) -> None:
    """Remove o N2 ou o líder que nenhum ativo usa, travando a linha (apagar, retirar).

    Args:
        usado_pelo_ativo: a condição sobre `Ativo` que conta os sistemas que o usam.
    """
    registro = sessao.get(tabela, id, with_for_update=True)
    if registro is None:
        raise NaoEncontrado(nao_achado)
    _remover(
        sessao,
        registro,
        quem,
        sistemas=_contar(sessao, select(func.count()).where(usado_pelo_ativo)),
    )


# -- líder --------------------------------------------------------------------


def definir_lider(sessao: Session, dados: LiderEdicao, autor: UsuarioAtual) -> LiderSaida:
    """A caixa do topo. A primeira gravação vem com `versao` 0."""
    if dados.versao == 0:
        registro = LiderDaTi(
            id=True, nome=dados.nome, cargo=dados.cargo, versao=1, criado_por=autor.id
        )
        return LiderSaida.model_validate(inserir(sessao, registro, ao_colidir=_ALGUEM_ALTEROU))
    registro = _para_editar(sessao, LiderDaTi, True, dados.versao)

    def mudanca() -> None:
        registro.nome = dados.nome
        registro.cargo = dados.cargo
        _carimbar(registro)

    return LiderSaida.model_validate(alterar(sessao, registro, mudanca, ao_colidir=_ALGUEM_ALTEROU))


def editar_n2(sessao: Session, id: str, dados: N2Edicao) -> N2Saida:
    registro = _para_editar(sessao, N2, id, dados.versao)
    _exigir_torre(sessao, dados.torre_id)

    def mudanca() -> None:
        registro.torre_id = dados.torre_id
        registro.nome = dados.nome
        registro.owner = dados.owner
        _carimbar(registro)

    return N2Saida.model_validate(alterar(sessao, registro, mudanca, ao_colidir=_N2_REPETIDO))


# -- pessoas ------------------------------------------------------------------


def cadastrar_pessoa(sessao: Session, dados: PessoaNova, autor: UsuarioAtual) -> PessoaSaida:
    registro = Pessoa(
        nome=dados.nome,
        email=dados.email,
        usuario_id=_usuario_do_email(sessao, dados.email),
        versao=1,
        criado_por=autor.id,
    )
    return _pessoa_saida(inserir(sessao, registro, ao_colidir=_PESSOA_REPETIDA))


def editar_pessoa(sessao: Session, id: UUID, dados: PessoaEdicao) -> PessoaSaida:
    registro = _para_editar(sessao, Pessoa, id, dados.versao)
    usuario_id = _usuario_do_email(sessao, dados.email)

    def mudanca() -> None:
        registro.nome = dados.nome
        registro.email = dados.email
        registro.usuario_id = usuario_id
        _carimbar(registro)

    return _pessoa_saida(alterar(sessao, registro, mudanca, ao_colidir=_PESSOA_REPETIDA))


# -- apoio --------------------------------------------------------------------


def _para_editar(sessao: Session, tabela, id, versao: int):  # noqa: ANN001, ANN202
    """A trava de linha fecha a corrida entre conferir a versão e gravar."""
    registro = sessao.get(tabela, id, with_for_update=True)
    if registro is None:
        raise NaoEncontrado("Registro não encontrado.")
    if registro.versao != versao:
        raise Conflito(_ALGUEM_ALTEROU)
    return registro


_ALGUEM_ALTEROU = (
    "Alguém alterou este cadastro enquanto você editava. "
    "Recarregue a página e confira antes de salvar."
)


def _proxima_ordem(sessao: Session, maior) -> int:  # noqa: ANN001
    return (sessao.scalar(maior) or 0) + 1


def _contar(sessao: Session, consulta) -> int:  # noqa: ANN001
    return sessao.scalar(consulta) or 0


def _remover(sessao: Session, registro, quem: str, **ligados: int) -> None:  # noqa: ANN001
    impedimento = o_que_impede_remover(quem, **ligados)
    if impedimento:
        raise Conflito(impedimento)
    try:
        with sessao.begin_nested():
            sessao.delete(registro)
            sessao.flush()
    except IntegrityError as erro:
        # Alguém ligou um sistema entre a contagem e a remoção.
        raise Conflito(f"{quem} acabou de receber um sistema. Recarregue a página.") from erro


def _trocar_com_a_vizinha(  # noqa: PLR0913
    sessao: Session,
    tabela,
    filtro,
    ordem,
    id: str,
    movimento: Movimento,  # noqa: ANN001
) -> None:
    """Troca de lugar com a vizinha e renumera a fila de 1 a n.

    Renumerar desfaz o empate e o buraco que cadastro e remoção deixam. As irmãs se
    travam em ordem de id: duas pessoas movendo a mesma fila esperam uma pela outra.
    """
    travadas = sessao.scalars(select(tabela).where(filtro).order_by(tabela.id).with_for_update())
    fila = sorted(travadas, key=lambda x: tuple(getattr(x, c.key) for c in ordem))
    i = next((n for n, x in enumerate(fila) if x.id == id), None)
    if i is None:
        raise NaoEncontrado("Esta caixa acabou de ser removida. Recarregue a página.")
    j = i - 1 if movimento.direcao == "anterior" else i + 1
    if not 0 <= j < len(fila):
        return
    fila[i], fila[j] = fila[j], fila[i]
    for posicao, x in enumerate(fila, start=1):
        if x.ordem != posicao:
            x.ordem = posicao
            _carimbar(x)
    sessao.flush()


def _carimbar(registro) -> None:  # noqa: ANN001
    registro.versao += 1
    registro.atualizado_em = datetime.now(UTC)


def _exigir_torre(sessao: Session, torre_id: str) -> None:
    if sessao.get(Torre, torre_id) is None:
        raise RegraViolada("Escolha uma torre cadastrada.")


def _usuario_do_email(sessao: Session, email: str | None) -> UUID | None:
    if email is None:
        return None
    return sessao.scalar(select(Usuario.id).where(Usuario.email == email))


def _torre_saida(
    torre: Torre, n2: list[N2Saida], lideres: list[LiderDaTorreSaida]
) -> TorreSaida:
    return TorreSaida(
        id=torre.id,
        nome=torre.nome,
        lider=nome_do_lider(lideres),
        ativo=torre.ativo,
        ordem=torre.ordem,
        business_partners=torre.business_partners,
        versao=torre.versao,
        n2=n2,
        lideres=lideres,
    )


def _pessoa_saida(pessoa: Pessoa) -> PessoaSaida:
    return PessoaSaida(
        id=pessoa.id,
        nome=pessoa.nome,
        email=pessoa.email,
        tem_acesso=pessoa.usuario_id is not None,
        versao=pessoa.versao,
    )
