"""Consultar e manter torres, N2, áreas e pessoas."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Text, cast, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.banco.gravar import alterar, inserir
from app.banco.tabelas_acesso import Usuario, UsuarioEscopo
from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import N2, Area, LiderDaTi, Pessoa, Torre
from app.dominio.erros import Conflito, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.organizacao import codigo_do_nome, o_que_impede_remover
from app.esquemas.organizacao import (
    AreaEdicao,
    AreaNova,
    AreaSaida,
    BusinessPartnerNovo,
    LiderEdicao,
    LiderSaida,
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
GRUPO_DE_BPS = "Business Partners"
_GRUPO_FIXO = "O grupo dos Business Partners é fixo: edite, mova ou remova cada BP."

_TORRE_REPETIDA = "Já existe uma torre com este nome. Use outro nome ou edite a existente."
_N2_REPETIDO = "Já existe um N2 com este nome nesta torre. Use outro nome ou edite o existente."
_AREA_REPETIDA = "Já existe uma área com este nome. Use outro nome ou edite a existente."
_PESSOA_REPETIDA = "Já existe uma pessoa com este e-mail. Procure por ele e edite o cadastro."


# -- leitura ------------------------------------------------------------------


def consultar(sessao: Session) -> OrganizacaoSaida:
    n2_por_torre: dict[str, list[N2Saida]] = {}
    for n2 in sessao.scalars(select(N2).order_by(*ORDEM_DO_N2)):
        n2_por_torre.setdefault(n2.torre_id, []).append(N2Saida.model_validate(n2))
    lider = sessao.get(LiderDaTi, True)

    return OrganizacaoSaida(
        lider=LiderSaida.model_validate(lider) if lider else None,
        torres=[
            _torre_saida(t, n2_por_torre.get(t.id, []))
            for t in sessao.scalars(select(Torre).order_by(*ORDEM_DA_TORRE))
        ],
        areas=[
            AreaSaida.model_validate(a) for a in sessao.scalars(select(Area).order_by(Area.nome))
        ],
    )


def carimbo_da_estrutura(sessao: Session) -> tuple:
    """Muda a cada edição da estrutura, inclusive remoção: entra na chave da tela em cache.

    Uma consulta só, e barata: são algumas dezenas de linhas. Toda edição carimba
    `atualizado_em`, e a contagem pega a remoção.
    """
    return tuple(
        sessao.execute(
            select(
                select(func.max(Torre.atualizado_em)).scalar_subquery(),
                select(func.count()).select_from(Torre).scalar_subquery(),
                select(func.max(N2.atualizado_em)).scalar_subquery(),
                select(func.count()).select_from(N2).scalar_subquery(),
                select(LiderDaTi.atualizado_em).scalar_subquery(),
            )
        ).one()
    )


def buscar_pessoas(sessao: Session, q: str | None) -> list[PessoaSaida]:
    consulta = select(Pessoa).order_by(Pessoa.nome).limit(TETO_DA_BUSCA)
    termo = (q or "").strip()
    if termo:
        # O que a pessoa digita é texto: `%` e `_` não podem virar curinga.
        padrao = "%" + termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        consulta = consulta.where(
            or_(
                Pessoa.nome.ilike(padrao, escape="\\"),
                cast(Pessoa.email, Text).ilike(padrao, escape="\\"),
            )
        )
    return [_pessoa_saida(p) for p in sessao.scalars(consulta)]


# -- torres -------------------------------------------------------------------


def cadastrar_torre(sessao: Session, dados: TorreNova, autor: UsuarioAtual) -> TorreSaida:
    registro = Torre(
        id=codigo_do_nome(dados.nome),
        nome=dados.nome,
        lider=dados.lider,
        ativo=True,
        ordem=_proxima_ordem(sessao, select(func.max(Torre.ordem))),
        business_partners=False,
        versao=1,
        criado_por=autor.id,
    )
    return _torre_saida(inserir(sessao, registro, ao_colidir=_TORRE_REPETIDA), [])


def editar_torre(sessao: Session, id: str, dados: TorreEdicao) -> TorreSaida:
    registro = _para_editar(sessao, Torre, id, dados.versao)
    if registro.business_partners and dados.nome != registro.nome:
        raise RegraViolada(_GRUPO_FIXO)

    def mudanca() -> None:
        registro.nome = dados.nome
        registro.lider = dados.lider
        registro.ativo = dados.ativo
        _carimbar(registro)

    alterar(sessao, registro, mudanca, ao_colidir=_TORRE_REPETIDA)
    n2 = sessao.scalars(select(N2).where(N2.torre_id == id).order_by(*ORDEM_DO_N2))
    return _torre_saida(registro, [N2Saida.model_validate(item) for item in n2])


def mover_torre(sessao: Session, id: str, movimento: Movimento) -> OrganizacaoSaida:
    alvo = sessao.get(Torre, id)
    if alvo is None:
        raise NaoEncontrado("Torre não encontrada.")
    if alvo.business_partners:
        raise RegraViolada(_GRUPO_FIXO)
    _trocar_com_a_vizinha(sessao, Torre, ~Torre.business_partners, ORDEM_DA_TORRE, id, movimento)
    return consultar(sessao)


def remover_torre(sessao: Session, id: str) -> None:
    registro = sessao.get(Torre, id, with_for_update=True)
    if registro is None:
        raise NaoEncontrado("Torre não encontrada.")
    if registro.business_partners:
        raise RegraViolada(_GRUPO_FIXO)
    # A mesma trava da concessão de acesso (0019): o escopo não tem chave estrangeira,
    # e só ela impede contar zero acessos enquanto alguém concede um.
    sessao.execute(select(func.pg_advisory_xact_lock(func.chave_da_torre(id))))
    _remover(
        sessao,
        registro,
        "Esta torre",
        sistemas=_contar(sessao, select(func.count()).where(Ativo.torre_id == id)),
        n2=_contar(sessao, select(func.count()).where(N2.torre_id == id)),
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
    """O primeiro BP cria o grupo. Dois ao mesmo tempo: o índice único deixa um grupo só."""
    sessao.execute(
        insert(Torre)
        .values(
            id=codigo_do_nome(GRUPO_DE_BPS),
            nome=GRUPO_DE_BPS,
            ativo=True,
            ordem=0,
            business_partners=True,
            versao=1,
            criado_por=autor.id,
        )
        .on_conflict_do_nothing()
    )
    grupo = sessao.scalar(select(Torre.id).where(Torre.business_partners))
    if grupo is None:
        raise Conflito(
            f"Já existe uma torre chamada {GRUPO_DE_BPS}. Renomeie-a para criar o grupo dos BPs."
        )
    return cadastrar_n2(sessao, N2Novo(torre_id=grupo, nome=dados.nome, owner=dados.owner), autor)


def mover_n2(sessao: Session, id: str, movimento: Movimento) -> OrganizacaoSaida:
    alvo = sessao.get(N2, id)
    if alvo is None:
        raise NaoEncontrado("N2 não encontrado.")
    _trocar_com_a_vizinha(sessao, N2, N2.torre_id == alvo.torre_id, ORDEM_DO_N2, id, movimento)
    return consultar(sessao)


def remover_n2(sessao: Session, id: str) -> None:
    registro = sessao.get(N2, id, with_for_update=True)
    if registro is None:
        raise NaoEncontrado("N2 não encontrado.")
    _remover(
        sessao,
        registro,
        "Este N2",
        sistemas=_contar(sessao, select(func.count()).where(Ativo.n2_id == id)),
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


# -- áreas --------------------------------------------------------------------


def cadastrar_area(sessao: Session, dados: AreaNova, autor: UsuarioAtual) -> AreaSaida:
    registro = Area(nome=dados.nome, sinonimos=dados.sinonimos, versao=1, criado_por=autor.id)
    return AreaSaida.model_validate(inserir(sessao, registro, ao_colidir=_AREA_REPETIDA))


def editar_area(sessao: Session, id: UUID, dados: AreaEdicao) -> AreaSaida:
    registro = _para_editar(sessao, Area, id, dados.versao)

    def mudanca() -> None:
        registro.nome = dados.nome
        registro.sinonimos = dados.sinonimos
        _carimbar(registro)

    return AreaSaida.model_validate(alterar(sessao, registro, mudanca, ao_colidir=_AREA_REPETIDA))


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


def _torre_saida(torre: Torre, n2: list[N2Saida]) -> TorreSaida:
    return TorreSaida(
        id=torre.id,
        nome=torre.nome,
        lider=torre.lider,
        ativo=torre.ativo,
        ordem=torre.ordem,
        business_partners=torre.business_partners,
        versao=torre.versao,
        n2=n2,
    )


def _pessoa_saida(pessoa: Pessoa) -> PessoaSaida:
    return PessoaSaida(
        id=pessoa.id,
        nome=pessoa.nome,
        email=pessoa.email,
        tem_acesso=pessoa.usuario_id is not None,
        versao=pessoa.versao,
    )
