"""Ler os detalhes da varredura (D1). O ativo pode ser qualquer ponta da ligação.

No Databricks aparecem as ligações em que ele é a outra ponta (`outro_id`); no sistema, as dele.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.banco.busca_por_palavras import contem_todas
from app.banco.tabelas_ativos import Ativo, DetalheDaVarredura
from app.dominio.busca_por_palavras import palavras
from app.dominio.detalhes_da_varredura import (
    OBJETOS_POR_FONTE,
    SENTIDOS,
    contagens,
    dado_pessoal,
    storage,
)
from app.dominio.erros import NaoEncontrado, RegraViolada
from app.esquemas.detalhes_da_varredura import (
    DetalhesNaFicha,
    LigacaoDosDetalhes,
    ObjetoDosDetalhes,
    OutraPonta,
    PaginaDeObjetos,
    ResumoDaFonteNaFicha,
    ResumoDosDetalhes,
)

POR_PAGINA = 100
ORDENS = ("nome", "acessos", "atualizado", "execucoes")
_D = DetalheDaVarredura


def _existe(sessao: Session, ativo_id: UUID) -> None:
    # Sem `ler_ficha`: a ficha importa este módulo para o resumo.
    if sessao.get(Ativo, ativo_id) is None:
        raise NaoEncontrado("Registro não encontrado.")


def _do_ativo(ativo_id: UUID):  # noqa: ANN202
    return or_(_D.ativo_id == ativo_id, _D.outro_id == ativo_id)


def na_ficha(sessao: Session, ativo_id: UUID) -> DetalhesNaFicha | None:
    """Nulo quando não há detalhe nenhum: a tela esconde o botão. Um resumo por fonte."""
    linhas = sessao.execute(
        select(
            _D.fonte,
            func.max(_D.coletado_em),
            func.count(func.distinct(func.concat(_D.ativo_id, "|", _D.ligacao))),
            func.count(),
        )
        .where(_do_ativo(ativo_id))
        .group_by(_D.fonte)
    ).all()
    por_fonte = {
        fonte: ResumoDaFonteNaFicha(coletado_em=coletado_em, ligacoes=ligacoes, objetos=objetos)
        for fonte, coletado_em, ligacoes, objetos in linhas
        if objetos
    }
    return DetalhesNaFicha(**por_fonte) if por_fonte else None


def _fonte(fonte: str) -> str:
    if fonte not in OBJETOS_POR_FONTE:
        raise RegraViolada("A fonte com detalhes é databricks ou azure.")
    return fonte


def resumo(sessao: Session, ativo_id: UUID, fonte: str) -> ResumoDosDetalhes:
    _existe(sessao, ativo_id)
    _fonte(fonte)
    linhas = sessao.execute(
        select(
            _D.ativo_id,
            _D.outro_id,
            _D.ligacao,
            _D.objeto,
            _D.coletado_em,
            _D.atualizado_ou_executado_em,
        ).where(_do_ativo(ativo_id), _D.fonte == fonte)
    ).all()
    grupos: dict[tuple[UUID, str], list] = defaultdict(list)
    for x in linhas:
        grupos[(x.ativo_id, x.ligacao)].append(x)
    pontas = {i for x in linhas for i in (x.ativo_id, x.outro_id) if i}
    nomes = (
        dict(sessao.execute(select(Ativo.id, Ativo.nome).where(Ativo.id.in_(pontas))).all())
        if pontas
        else {}
    )
    saida = []
    for (dono, ligacao), xs in sorted(grupos.items(), key=lambda g: g[0][1].lower()):
        outro = xs[0].outro_id if dono == ativo_id else dono
        datas = [x.atualizado_ou_executado_em for x in xs if x.atualizado_ou_executado_em]
        saida.append(
            LigacaoDosDetalhes(
                ligacao=ligacao,
                outro=OutraPonta(id=outro, nome=nomes.get(outro, "")) if outro else None,
                contagens=contagens((x.objeto for x in xs), fonte),
                ultima_atualizacao=max(datas) if datas else None,
            )
        )
    coletas = [x.coletado_em for x in linhas]
    return ResumoDosDetalhes(coletado_em=max(coletas) if coletas else None, ligacoes=saida)


@dataclass(frozen=True)
class FiltroDosObjetos:
    """Os filtros da lista de objetos (busca, recorte, ordem): os mesmos na tela e no CSV.

    Attributes:
        ligacao: só os objetos desta ligação.
        objetos: os tipos pedidos (tabela, view, job...).
        schema: só os filhos deste schema.
        ambientes: job, pipeline e conexão vêm sem ambiente e não somem com o filtro.
        q: palavras que o nome contém, todas.
        sentidos: leitura, escrita ou as duas.
    """

    fonte: str = "databricks"
    ligacao: str | None = None
    objetos: list[str] | None = None
    schema: str | None = None
    ambientes: list[str] | None = None
    q: str | None = None
    ordem: str = "nome"
    sentidos: list[str] | None = None


def _consulta(ativo_id: UUID, f: FiltroDosObjetos):  # noqa: ANN202
    objetos, ambientes, sentidos = f.objetos, f.ambientes, f.sentidos
    validos = OBJETOS_POR_FONTE[_fonte(f.fonte)]
    if objetos and set(objetos) - set(validos):
        raise RegraViolada(f"O `objeto` é um destes: {', '.join(validos)}.")
    if sentidos and set(sentidos) - set(SENTIDOS):
        raise RegraViolada(f"O `sentido` é um destes: {', '.join(SENTIDOS)}.")
    if f.ordem not in ORDENS:
        raise RegraViolada("Ordene por nome, acessos, atualizado ou execucoes.")
    consulta = select(_D).where(_do_ativo(ativo_id), _D.fonte == _fonte(f.fonte))
    if f.ligacao:
        consulta = consulta.where(_D.ligacao == f.ligacao)
    if objetos:
        # O schema aberto pede tabelas e views juntas: o total e a página já saem certos.
        consulta = consulta.where(_D.objeto.in_(objetos))
    if f.schema:
        consulta = consulta.where(_D.schema_pai == f.schema)
    if ambientes:
        # Job, pipeline e conexão vêm sem ambiente: o filtro não os esconde (P71).
        consulta = consulta.where(or_(_D.ambiente.in_(ambientes), _D.ambiente.is_(None)))
    if sentidos:
        consulta = consulta.where(_D.sentido.in_(sentidos))
    if termos := palavras(f.q or ""):
        consulta = consulta.where(contem_todas([_D.nome], termos))
    coluna = {
        "nome": None,
        "acessos": _D.acessos_90d,
        "atualizado": _D.atualizado_ou_executado_em,
        "execucoes": _D.execucoes_90d,
    }[f.ordem]
    criterios = [_D.nome, _D.id] if coluna is None else [coluna.desc().nulls_last(), _D.nome, _D.id]
    return consulta.order_by(*criterios)


def _saida(d: DetalheDaVarredura) -> ObjetoDosDetalhes:
    return ObjetoDosDetalhes(
        ligacao=d.ligacao,
        objeto=d.objeto,
        schema_pai=d.schema_pai,
        nome=d.nome,
        ambiente=d.ambiente,
        atualizado_ou_executado_em=d.atualizado_ou_executado_em,
        execucoes_90d=d.execucoes_90d,
        ultimo_resultado=d.ultimo_resultado,
        acessos_90d=d.acessos_90d,
        pessoas_90d=d.pessoas_90d,
        servicos_90d=d.servicos_90d,
        detalhe=d.detalhe,
        dado_pessoal=dado_pessoal(d.detalhe),
        storage=storage(d.detalhe),
        sentido=d.sentido,
    )


def objetos(
    sessao: Session, ativo_id: UUID, filtro: FiltroDosObjetos, pagina: int = 1
) -> PaginaDeObjetos:
    _existe(sessao, ativo_id)
    consulta = _consulta(ativo_id, filtro)
    total = sessao.scalar(select(func.count()).select_from(consulta.order_by(None).subquery()))
    itens = sessao.scalars(consulta.offset((pagina - 1) * POR_PAGINA).limit(POR_PAGINA))
    return PaginaDeObjetos(itens=[_saida(d) for d in itens], total=total or 0, pagina=pagina)


def _celula(valor: object) -> str:
    texto = "" if valor is None else str(valor)
    return f"'{texto}" if texto.startswith(("=", "+", "-", "@", "\t", "\r")) else texto


COLUNAS_DO_CSV = (
    "ligacao",
    "objeto",
    "schema_pai",
    "nome",
    "ambiente",
    "atualizado_ou_executado_em",
    "execucoes_90d",
    "ultimo_resultado",
    "acessos_90d",
    "pessoas_90d",
    "servicos_90d",
    "detalhe",
    "sentido",
)


def objetos_em_csv(sessao: Session, ativo_id: UUID, filtro: FiltroDosObjetos) -> bytes:
    """Os mesmos filtros, sem página. `;` e UTF-8 com BOM; fórmula sai como texto."""
    _existe(sessao, ativo_id)
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(COLUNAS_DO_CSV)
    for d in sessao.scalars(_consulta(ativo_id, filtro)):
        escritor.writerow([_celula(getattr(d, c)) for c in COLUNAS_DO_CSV])
    return saida.getvalue().encode("utf-8-sig")
