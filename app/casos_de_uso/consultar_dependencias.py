"""Ler as ligações de um ativo, já com os nomes e na forma que a ficha e a tela usam."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoImpactoFuncao, Dependencia
from app.banco.tabelas_vocabulario import Funcao
from app.dominio.dependencias import Ligacao, Marcas
from app.esquemas.ativos import DependenciasSaida, FuncaoAfetadaSaida, LigacaoSaida

PREFIXO_DA_FICHA = "ficha:"


def nomes_dos_ativos(sessao: Session, linhas: list[Dependencia]) -> dict[UUID, str]:
    ids = {x for d in linhas for x in (d.origem_id, d.destino_id, d.declarada_no_ativo) if x}
    if not ids:
        return {}
    return {i: n for i, n in sessao.execute(select(Ativo.id, Ativo.nome).where(Ativo.id.in_(ids)))}


def saida_da_ligacao(
    d: Dependencia, nomes: dict[UUID, str], ativo_id: UUID | None = None
) -> LigacaoSaida:
    return LigacaoSaida(
        id=d.id,
        tipo=d.tipo,
        origem_id=d.origem_id,
        origem_nome=nomes.get(d.origem_id, ""),
        destino_id=d.destino_id,
        destino_nome=nomes.get(d.destino_id) if d.destino_id else None,
        destino_externo=d.destino_externo,
        sentido_externo=d.sentido_externo,
        grau=d.grau,
        fluxo=d.fluxo,
        meio=d.meio,
        frequencia=d.frequencia,
        mantido_por=d.mantido_por,
        situacao=d.situacao,
        observacao=d.observacao,
        fonte=d.fonte,
        declarada_no_ativo=d.declarada_no_ativo,
        declarada_nome=nomes.get(d.declarada_no_ativo, ""),
        editavel=d.declarada_no_ativo == ativo_id and d.fonte.startswith(PREFIXO_DA_FICHA),
    )


@dataclass(frozen=True)
class DependenciasDoAtivo:
    saida: DependenciasSaida
    #: Para os resumos de d1 a d4.
    ligacoes: tuple[Ligacao, ...]
    funcoes: tuple[tuple[str, str], ...]


def lado_da_ligacao(d: Dependencia, ativo_id: UUID) -> str:
    if d.destino_externo:
        return d.sentido_externo or "depende"
    if d.tipo == "dados":
        return "recebe" if d.destino_id == ativo_id else "envia"
    return "depende" if d.destino_id == ativo_id else "derruba"


def outro_da_ligacao(d: Dependencia, ativo_id: UUID, nomes: dict[UUID, str]) -> str:
    if d.destino_externo:
        return d.destino_externo
    return nomes.get(d.origem_id if d.destino_id == ativo_id else d.destino_id, "")


def dependencias_do_ativo(sessao: Session, ativo_id: UUID, marcas: Marcas) -> DependenciasDoAtivo:
    linhas = list(
        sessao.scalars(
            select(Dependencia)
            .where(or_(Dependencia.origem_id == ativo_id, Dependencia.destino_id == ativo_id))
            .order_by(Dependencia.criado_em, Dependencia.id)
        )
    )
    nomes = nomes_dos_ativos(sessao, linhas)
    grupos: dict[str, list[LigacaoSaida]] = {
        "recebe": [],
        "envia": [],
        "depende_de": [],
        "derruba": [],
        "externos": [],
    }
    ligacoes = []
    for d in linhas:
        lado = lado_da_ligacao(d, ativo_id)
        saida = saida_da_ligacao(d, nomes, ativo_id)
        grupo = "externos" if d.destino_externo else {"depende": "depende_de"}.get(lado, lado)
        grupos[grupo].append(saida)
        ligacoes.append(
            Ligacao(
                tipo=d.tipo,
                outro=outro_da_ligacao(d, ativo_id, nomes),
                lado=lado,
                grau=d.grau,
                detalhada=bool(d.meio and d.frequencia and d.mantido_por),
            )
        )

    funcoes = list(
        sessao.execute(
            select(AtivoImpactoFuncao.funcao_id, Funcao.nome, AtivoImpactoFuncao.grau)
            .join(Funcao, Funcao.id == AtivoImpactoFuncao.funcao_id)
            .where(AtivoImpactoFuncao.ativo_id == ativo_id)
            .order_by(Funcao.ordem)
        )
    )
    tem = {t for t in (x.tipo for x in linhas)}
    derruba = any(x.tipo == "para" and x.lado == "derruba" for x in ligacoes)
    depende = any(x.tipo == "infra" and x.lado == "depende" for x in ligacoes)
    return DependenciasDoAtivo(
        saida=DependenciasSaida(
            **grupos,
            funcoes_afetadas=[
                FuncaoAfetadaSaida(funcao_id=i, nome=n, grau=g) for i, n, g in funcoes
            ],
            sem_dados=marcas.sem_dados and "dados" not in tem,
            sem_infra=marcas.sem_infra and not depende,
            sem_impacto=marcas.sem_impacto and not derruba and not funcoes,
        ),
        ligacoes=tuple(ligacoes),
        funcoes=tuple((n, g) for _, n, g in funcoes),
    )
