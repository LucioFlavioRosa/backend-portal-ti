"""Ler o catálogo: situação calculada a cada leitura, porque depende da data de hoje."""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoTecnologia,
    ExcecaoDeTecnologia,
    Tecnologia,
)
from app.dominio.catalogo import (
    TecnologiaDoAtivo,
    nome_da_tecnologia,
    pior_radar,
    regra_de_tecnologia,
    situacao_de_suporte,
    situacao_do_ativo,
)
from app.dominio.erros import NaoEncontrado
from app.dominio.relogio import Relogio, RelogioDoSistema
from app.dominio.varredura import ORIGEM as ORIGEM_DA_VARREDURA
from app.esquemas.catalogo import (
    AtivoQueUsa,
    ExcecaoSaida,
    ExcecaoSemLigacao,
    SuporteDoAtivo,
    TecnologiaDaFicha,
    TecnologiaDetalhe,
    TecnologiaSaida,
)
from app.esquemas.varredura import VarreduraSaida

_SISTEMA = RelogioDoSistema()


def saida(
    t: Tecnologia, n_ativos: int, relogio: Relogio = _SISTEMA, *, vinculos: int | None = None
) -> TecnologiaSaida:
    """`n_ativos` conta só quem está em uso; `vinculos`, todas as ligações (o padrão é igual)."""
    return TecnologiaSaida(
        id=t.id,
        nome=nome_da_tecnologia(t.produto, t.versao, t.fabricante),
        tipo=t.tipo,
        fabricante=t.fabricante,
        produto=t.produto,
        versao=t.versao,
        fim_suporte_padrao=t.fim_suporte_padrao,
        fim_suporte_estendido=t.fim_suporte_estendido,
        fonte_da_data=t.fonte_da_data,
        situacao=situacao_de_suporte(t.fim_suporte_padrao, t.fim_suporte_estendido, relogio.hoje()),
        radar=t.radar,
        radar_fonte=t.radar_fonte,
        radar_decidido_em=t.radar_decidido_em,
        versao_registro=t.versao_registro,
        n_ativos=n_ativos,
        pode_excluir=(n_ativos if vinculos is None else vinculos) == 0,
    )


def _quantos_usam(sessao: Session) -> dict[UUID, int]:
    linhas = sessao.execute(
        select(AtivoTecnologia.tecnologia_id, func.count())
        .join(Ativo, Ativo.id == AtivoTecnologia.ativo_id)
        .where(Ativo.situacao != "desativado")
        .group_by(AtivoTecnologia.tecnologia_id)
    )
    return {t: n for t, n in linhas}


def _quantas_ligacoes(sessao: Session) -> dict[UUID, int]:
    """Todas, inclusive de ativo descontinuado: a ligação fica, e a exclusão a recusa (C3)."""
    linhas = sessao.execute(
        select(AtivoTecnologia.tecnologia_id, func.count()).group_by(AtivoTecnologia.tecnologia_id)
    )
    return {t: n for t, n in linhas}


def listar(
    sessao: Session,
    *,
    tipo: str | None = None,
    situacao: str | None = None,
    radar: str | None = None,
    q: str | None = None,
    relogio: Relogio = _SISTEMA,
) -> list[TecnologiaSaida]:
    consulta = (
        select(Tecnologia).where(Tecnologia.ativa).order_by(Tecnologia.produto, Tecnologia.versao)
    )
    if tipo:
        consulta = consulta.where(Tecnologia.tipo == tipo)
    if radar:
        consulta = consulta.where(Tecnologia.radar == radar)
    uso = _quantos_usam(sessao)
    ligacoes = _quantas_ligacoes(sessao)
    lista = [
        saida(t, uso.get(t.id, 0), relogio, vinculos=ligacoes.get(t.id, 0))
        for t in sessao.scalars(consulta)
    ]
    if situacao:
        lista = [t for t in lista if t.situacao == situacao]
    termo = (q or "").strip().lower()
    return [t for t in lista if termo in t.nome.lower()] if termo else lista


def buscar(sessao: Session, id: UUID, *, trava: bool = False) -> Tecnologia:
    """`key_share`: inserir exceção ou ligação pede só a chave, e não deve esperar por isto."""
    t = sessao.get(Tecnologia, id, with_for_update={"key_share": True} if trava else None)
    if t is None:
        raise NaoEncontrado("Registro não encontrado.")
    return t


def excecoes_validas(
    sessao: Session, ativo_id: UUID, relogio: Relogio = _SISTEMA
) -> dict[UUID, ExcecaoDeTecnologia]:
    return {
        e.tecnologia_id: e
        for e in sessao.scalars(
            select(ExcecaoDeTecnologia).where(
                ExcecaoDeTecnologia.ativo_id == ativo_id,
                ExcecaoDeTecnologia.revogada_em.is_(None),
                ExcecaoDeTecnologia.valida_ate >= relogio.hoje(),
            )
        )
    }


def detalhe(sessao: Session, id: UUID, relogio: Relogio = _SISTEMA) -> TecnologiaDetalhe:
    t = buscar(sessao, id)
    linhas = list(
        sessao.execute(
            select(Ativo.id, Ativo.nome, Ativo.criticidade, Ativo.situacao)
            .join(AtivoTecnologia, AtivoTecnologia.ativo_id == Ativo.id)
            .where(AtivoTecnologia.tecnologia_id == id)
            .order_by(Ativo.nome)
        )
    )
    excecoes = {
        e.ativo_id: e.valida_ate
        for e in sessao.scalars(
            select(ExcecaoDeTecnologia).where(
                ExcecaoDeTecnologia.tecnologia_id == id,
                ExcecaoDeTecnologia.revogada_em.is_(None),
                ExcecaoDeTecnologia.valida_ate >= relogio.hoje(),
            )
        )
    }
    em_uso = sum(1 for x in linhas if x.situacao != "desativado")
    return TecnologiaDetalhe(
        **saida(t, em_uso, relogio, vinculos=len(linhas)).model_dump(),
        ativos=[
            AtivoQueUsa(
                id=x.id,
                nome=x.nome,
                criticidade=x.criticidade,
                situacao=x.situacao,
                excecao_ate=excecoes.get(x.id),
            )
            for x in linhas
        ],
    )


def _campos_da_excecao(e: ExcecaoDeTecnologia, aceitas_por: dict[UUID, str]) -> dict:
    return {
        "id": e.id,
        "valida_ate": e.valida_ate,
        "justificativa": e.justificativa,
        "aceita_por": aceitas_por.get(e.aceita_por),
        "aceita_em": e.aceita_em,
    }


class CatalogoDaFicha(NamedTuple):
    tecnologias: list[TecnologiaDaFicha]
    excecoes_sem_ligacao: list[ExcecaoSemLigacao]
    suporte: SuporteDoAtivo
    #: Para a completude.
    origens: tuple[str, ...]


def da_ficha(
    sessao: Session,
    a: Ativo,
    hospedagens: Sequence[str],
    relogio: Relogio = _SISTEMA,
) -> CatalogoDaFicha:
    linhas = list(
        sessao.execute(
            select(Tecnologia, AtivoTecnologia)
            .join(AtivoTecnologia, AtivoTecnologia.tecnologia_id == Tecnologia.id)
            .where(AtivoTecnologia.ativo_id == a.id)
            .order_by(Tecnologia.produto, Tecnologia.versao)
        )
    )
    excecoes = excecoes_validas(sessao, a.id, relogio)
    ids = {e.aceita_por for e in excecoes.values()}
    aceitas_por = (
        {
            i: nome
            for i, nome in sessao.execute(
                select(Usuario.id, Usuario.nome).where(Usuario.id.in_(ids))
            )
        }
        if ids
        else {}
    )
    hoje = relogio.hoje()
    fichas = []
    para_regra = []
    for t, ligada in linhas:
        origem = ligada.origem
        situacao = situacao_de_suporte(t.fim_suporte_padrao, t.fim_suporte_estendido, hoje)
        e = excecoes.get(t.id)
        # A sugestão da varredura não entra no suporte do ativo até uma pessoa confirmar.
        if origem != ORIGEM_DA_VARREDURA:
            para_regra.append(TecnologiaDoAtivo(situacao, e is not None, t.radar))
        fichas.append(
            TecnologiaDaFicha(
                id=t.id,
                nome=nome_da_tecnologia(t.produto, t.versao, t.fabricante),
                tipo=t.tipo,
                fim_suporte_padrao=t.fim_suporte_padrao,
                fim_suporte_estendido=t.fim_suporte_estendido,
                situacao=situacao,
                radar=t.radar,
                radar_fonte=t.radar_fonte,
                origem=origem,
                excecao=ExcecaoSaida(**_campos_da_excecao(e, aceitas_por)) if e else None,
                varredura=(
                    VarreduraSaida(fonte=ligada.varredura_fonte, em=ligada.varredura_em)
                    if origem == ORIGEM_DA_VARREDURA
                    else None
                ),
            )
        )
    suporte = SuporteDoAtivo(
        situacao=situacao_do_ativo(a.natureza, hospedagens, para_regra),
        motivo=regra_de_tecnologia(a.natureza, hospedagens).motivo,
        radar=pior_radar(a.natureza, hospedagens, para_regra),
    )
    ligadas = {t.id for t, _ in linhas}
    soltas = [e for e in excecoes.values() if e.tecnologia_id not in ligadas]
    nomes = {
        t.id: nome_da_tecnologia(t.produto, t.versao, t.fabricante)
        for t in (
            sessao.scalars(
                select(Tecnologia).where(Tecnologia.id.in_({e.tecnologia_id for e in soltas}))
            )
            if soltas
            else ()
        )
    }
    return CatalogoDaFicha(
        fichas,
        [
            ExcecaoSemLigacao(
                **_campos_da_excecao(e, aceitas_por),
                tecnologia_id=e.tecnologia_id,
                tecnologia_nome=nomes[e.tecnologia_id],
            )
            for e in soltas
        ],
        suporte,
        tuple(ligada.origem for _, ligada in linhas),
    )
