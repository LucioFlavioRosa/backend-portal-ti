"""Consultar e manter torres, N2, áreas e pessoas."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Text, cast, or_, select
from sqlalchemy.orm import Session

from app.banco.gravar import alterar, inserir
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_organizacao import N2, Area, Pessoa, Torre
from app.dominio.erros import Conflito, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.organizacao import codigo_do_nome
from app.esquemas.organizacao import (
    AreaEdicao,
    AreaNova,
    AreaSaida,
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

_TORRE_REPETIDA = "Já existe uma torre com este nome. Use outro nome ou edite a existente."
_N2_REPETIDO = "Já existe um N2 com este nome nesta torre. Use outro nome ou edite o existente."
_AREA_REPETIDA = "Já existe uma área com este nome. Use outro nome ou edite a existente."
_PESSOA_REPETIDA = "Já existe uma pessoa com este e-mail. Procure por ele e edite o cadastro."


# -- leitura ------------------------------------------------------------------


def consultar(sessao: Session) -> OrganizacaoSaida:
    n2_por_torre: dict[str, list[N2Saida]] = {}
    for n2 in sessao.scalars(select(N2).order_by(N2.nome)):
        n2_por_torre.setdefault(n2.torre_id, []).append(N2Saida.model_validate(n2))

    return OrganizacaoSaida(
        torres=[
            _torre_saida(t, n2_por_torre.get(t.id, []))
            for t in sessao.scalars(select(Torre).order_by(Torre.nome))
        ],
        areas=[
            AreaSaida.model_validate(a) for a in sessao.scalars(select(Area).order_by(Area.nome))
        ],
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
        versao=1,
        criado_por=autor.id,
    )
    return _torre_saida(inserir(sessao, registro, ao_colidir=_TORRE_REPETIDA), [])


def editar_torre(sessao: Session, id: str, dados: TorreEdicao) -> TorreSaida:
    registro = _para_editar(sessao, Torre, id, dados.versao)

    def mudanca() -> None:
        registro.nome = dados.nome
        registro.lider = dados.lider
        registro.ativo = dados.ativo
        _carimbar(registro)

    alterar(sessao, registro, mudanca, ao_colidir=_TORRE_REPETIDA)
    n2 = sessao.scalars(select(N2).where(N2.torre_id == id).order_by(N2.nome))
    return _torre_saida(registro, [N2Saida.model_validate(item) for item in n2])


# -- N2 -----------------------------------------------------------------------


def cadastrar_n2(sessao: Session, dados: N2Novo, autor: UsuarioAtual) -> N2Saida:
    _exigir_torre(sessao, dados.torre_id)
    registro = N2(
        id=codigo_do_nome(f"{dados.torre_id} {dados.nome}"),
        torre_id=dados.torre_id,
        nome=dados.nome,
        owner=dados.owner,
        versao=1,
        criado_por=autor.id,
    )
    return N2Saida.model_validate(inserir(sessao, registro, ao_colidir=_N2_REPETIDO))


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
        raise Conflito(
            "Alguém alterou este cadastro enquanto você editava. "
            "Recarregue a página e confira antes de salvar."
        )
    return registro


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
