"""A simulação de parada: carrega o grafo, chama a regra e devolve com nomes."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import not_, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoFuncao,
    Dependencia,
)
from app.banco.tabelas_vocabulario import BlocoDeCapability, Funcao, SituacaoAtivo
from app.casos_de_uso.consultar_dependencias import (
    RodaDentro,
    dependencias_do_ativo,
    ligacoes_para_a_propagacao,
    nomes_dos_ativos,
    quem_roda_dentro,
    saida_da_ligacao,
    saida_de_quem_roda_dentro,
)
from app.casos_de_uso.ler_ficha import buscar_ativo
from app.casos_de_uso.sugestoes_da_varredura import FONTE_DA_FICHA_POR_TIPO
from app.dominio.dependencias import Marcas
from app.dominio.impacto import DENTRO, Afetado, Aresta, simular
from app.esquemas.ativos import (
    AfetadoSaida,
    CoberturaSaida,
    FuncaoNaSimulacao,
    ImpactoSaida,
    LigacaoSaida,
)

#: Ligações declaradas nas seções de infraestrutura e de impacto da ficha: ficam no banco, mas o
#: Impacto conta só o registro, a d1 e a varredura (P90).
FONTES_FORA_DO_IMPACTO = (FONTE_DA_FICHA_POR_TIPO["infra"], FONTE_DA_FICHA_POR_TIPO["para"])


def _ligacoes_do_impacto(sessao: Session) -> list[Dependencia]:
    """Lista as ligações que entram no Impacto (simulação de parada, grafo, arestas, cobertura).

    Returns:
        As ligações com destino conhecido, sem as declaradas nas seções d2 e d3 da ficha.
    """
    return list(
        sessao.scalars(
            select(Dependencia).where(
                Dependencia.destino_id.is_not(None),
                not_(Dependencia.fonte.in_(FONTES_FORA_DO_IMPACTO)),
            )
        )
    )


def _cobertura(sessao: Session, arestas: list[Dependencia]) -> CoberturaSaida:
    """Das fichas da base, quantas dizem do que dependem e o que para junto."""
    base = set(
        sessao.scalars(
            select(Ativo.id)
            .join(SituacaoAtivo, SituacaoAtivo.codigo == Ativo.situacao)
            .where(SituacaoAtivo.conta_na_base, Ativo.tipo == "sistema")
        )
    )
    # A cobertura conta só as ligações do Impacto; as respostas d2 e d3 não entram (P90).
    infra: set[UUID] = set()
    para: set[UUID] = set()
    for d in arestas:
        if d.a_confirmar:
            continue
        if d.tipo == "infra":
            infra.add(d.destino_id)
        elif d.tipo == "para":
            para.add(d.origem_id)
    return CoberturaSaida(
        fichas=len(base), informam_infra=len(base & infra), informam_para=len(base & para)
    )


def simulacao(sessao: Session, id: UUID) -> ImpactoSaida:
    ativo = buscar_ativo(sessao, id)
    linhas = _ligacoes_do_impacto(sessao)
    arestas = [
        Aresta(
            str(d.origem_id),
            str(d.destino_id),
            d.tipo,
            d.grau,
            a_confirmar=d.a_confirmar,
            detalhe=d,
        )
        for d in linhas
    ]
    arestas += [
        Aresta(str(x.pai_id), str(x.filho_id), DENTRO, detalhe=x) for x in quem_roda_dentro(sessao)
    ]

    funcoes: dict[str, list[str]] = {}
    for funcao, a in sessao.execute(
        select(AtivoFuncao.funcao_id, AtivoFuncao.ativo_id)
        .join(Ativo, Ativo.id == AtivoFuncao.ativo_id)
        .where(Ativo.situacao != "desativado")
    ):
        funcoes.setdefault(funcao, []).append(str(a))
    # As funções afetadas declaradas na seção d3 da ficha ficam no banco, mas a simulação usa só
    # as ligações e as funções que o ativo sustenta (P90).
    r = simular(str(id), arestas, funcoes=funcoes, declaradas={})

    nomes = nomes_dos_ativos(sessao, linhas)
    afetados = {UUID(i) for i in (*r.param, *r.degradam, *r.possiveis)}
    dados = {
        x.id: x
        for x in sessao.execute(
            select(Ativo.id, Ativo.nome, Ativo.criticidade, Ativo.tolerancia).where(
                Ativo.id.in_(afetados)
            )
        )
    }

    def via(lista: tuple[Aresta, ...]) -> list[LigacaoSaida]:
        return [
            saida_de_quem_roda_dentro(a.detalhe)
            if isinstance(a.detalhe, RodaDentro)
            else saida_da_ligacao(a.detalhe, nomes)
            for a in lista
        ]

    def afetado(i: str, nivel: int, caminho: tuple[Aresta, ...]) -> AfetadoSaida:
        linha = dados[UUID(i)]
        return AfetadoSaida(
            id=linha.id,
            nome=linha.nome,
            nivel=nivel,
            criticidade=linha.criticidade,
            tolerancia=linha.tolerancia,
            via=via(caminho),
        )

    def por_nivel(grupo: dict[str, Afetado]) -> list[AfetadoSaida]:
        lista = [afetado(i, x.nivel, x.via) for i, x in grupo.items()]
        return sorted(lista, key=lambda y: (y.nivel, y.nome))

    ids = {f.id for f in r.funcoes}
    info = {
        x.id: x
        for x in sessao.execute(
            select(Funcao.id, Funcao.nome, BlocoDeCapability.nome.label("bloco"))
            .join(BlocoDeCapability, BlocoDeCapability.id == Funcao.bloco_id)
            .where(Funcao.id.in_(ids))
            .order_by(BlocoDeCapability.ordem, Funcao.ordem)
        )
    }
    # Só leitura: o mapa da ficha, com a ligação das seções d2 e d3, a externa e a a confirmar.
    depende_de, externos = ligacoes_para_a_propagacao(
        dependencias_do_ativo(sessao, id, Marcas()).saida, id
    )
    return ImpactoSaida(
        id=ativo.id,
        nome=ativo.nome,
        criticidade=ativo.criticidade,
        tolerancia=ativo.tolerancia,
        param=por_nivel(dict(r.param)),
        degradam=por_nivel(dict(r.degradam)),
        possiveis=sorted(
            (afetado(i, 0, c) for i, c in r.possiveis.items()), key=lambda y: y.nome
        ),
        funcoes=[
            FuncaoNaSimulacao(
                id=f.id,
                nome=info[f.id].nome,
                bloco=info[f.id].bloco,
                estado=f.estado,
                por=[UUID(i) for i in f.por],
                total=f.total,
                declarada=f.declarada,
            )
            for f in sorted(r.funcoes, key=lambda f: list(info).index(f.id))
        ],
        cobertura=_cobertura(sessao, linhas),
        depende_de=depende_de,
        externos=externos,
    )


def todas_as_ligacoes(sessao: Session) -> list[LigacaoSaida]:
    linhas = list(sessao.scalars(select(Dependencia).order_by(Dependencia.criado_em)))
    nomes = nomes_dos_ativos(sessao, linhas)
    return [saida_da_ligacao(d, nomes) for d in linhas]
