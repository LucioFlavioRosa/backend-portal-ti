"""O que a varredura sugeriu e espera confirmação (V2). Só leitura."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoTecnologia,
    Dependencia,
    Resposta,
    SugestaoEmConflito,
)
from app.banco.tabelas_vocabulario import Pergunta
from app.dominio.varredura import ORIGEM, ConflitoDaVarredura
from app.esquemas.varredura import AConfirmarSaida, ItemDaVarredura, VarreduraSaida


def hospedagem_da_varredura(a: Ativo) -> bool:
    """Onde roda sugerido pela varredura e ainda não confirmado por uma pessoa."""
    return bool(a.hospedagem_varredura_fonte) and not a.hospedagem_confirmada


def da_resposta(r: Resposta | None) -> VarreduraSaida | None:
    if r is None or r.origem != ORIGEM:
        return None
    return VarreduraSaida(
        fonte=r.varredura_fonte, em=r.varredura_em, evidencia=r.varredura_evidencia
    )


def da_hospedagem(a: Ativo) -> VarreduraSaida | None:
    if not hospedagem_da_varredura(a):
        return None
    return VarreduraSaida(fonte=a.hospedagem_varredura_fonte, em=a.hospedagem_varredura_em)


def da_dependencia(d: Dependencia) -> VarreduraSaida | None:
    if not d.a_confirmar:
        return None
    return VarreduraSaida(
        fonte=d.fonte.removeprefix("varredura:"), em=d.varredura_em, evidencia=d.varredura_evidencia
    )


def origem_da_dependencia(d: Dependencia) -> VarreduraSaida | None:
    """De onde veio a dependência já confirmada (rastro, origem, fonte da varredura, P185).

    Returns:
        A fonte, a data da coleta e a evidência da sugestão confirmada; nulo na digitada, na
        que nasceu de resposta e na que ainda espera confirmação.
    """
    if d.a_confirmar or not d.varredura_fonte:
        return None
    return VarreduraSaida(
        fonte=d.varredura_fonte, em=d.varredura_em, evidencia=d.varredura_evidencia
    )


def _do_ativo(ativo_id: UUID):  # noqa: ANN202
    return or_(Dependencia.origem_id == ativo_id, Dependencia.destino_id == ativo_id)


def itens_pendentes(
    sessao: Session, a: Ativo, visiveis: Collection[str] | None = None
) -> list[ItemDaVarredura]:
    """Com `visiveis`, só as respostas das perguntas que a pessoa vê (a restrita, P56)."""
    itens = [
        ItemDaVarredura(alvo="resposta", ref=pid)
        for pid in sessao.scalars(
            select(Resposta.pergunta_id)
            .where(Resposta.ativo_id == a.id, Resposta.origem == ORIGEM)
            .order_by(Resposta.pergunta_id)
        )
        if visiveis is None or pid in visiveis
    ]
    if hospedagem_da_varredura(a):
        itens.append(ItemDaVarredura(alvo="hospedagem", ref="hospedagem"))
    itens += [
        ItemDaVarredura(alvo="tecnologia", ref=str(t))
        for t in sessao.scalars(
            select(AtivoTecnologia.tecnologia_id).where(
                AtivoTecnologia.ativo_id == a.id, AtivoTecnologia.origem == ORIGEM
            )
        )
    ]
    itens += [
        ItemDaVarredura(alvo="dependencia", ref=str(d))
        for d in sessao.scalars(
            select(Dependencia.id).where(_do_ativo(a.id), Dependencia.a_confirmar)
        )
    ]
    return itens


def a_confirmar(
    sessao: Session, a: Ativo, visiveis: Collection[str] | None = None
) -> AConfirmarSaida:
    contagem = {"resposta": 0, "hospedagem": 0, "tecnologia": 0, "dependencia": 0}
    for item in itens_pendentes(sessao, a, visiveis):
        contagem[item.alvo] += 1
    return AConfirmarSaida(
        respostas=contagem["resposta"],
        hospedagem=contagem["hospedagem"],
        tecnologias=contagem["tecnologia"],
        dependencias=contagem["dependencia"],
        total=sum(contagem.values()),
    )


def ativos_com_pendencia(sessao: Session) -> dict[UUID, int]:
    """Quantas sugestões cada ativo tem a confirmar: base para o início e o filtro da lista."""
    total: dict[UUID, int] = {}

    def _somar(linhas) -> None:  # noqa: ANN001
        for ativo_id, n in linhas:
            total[ativo_id] = total.get(ativo_id, 0) + n

    _somar(
        sessao.execute(
            select(Resposta.ativo_id, func.count())
            .where(Resposta.origem == ORIGEM)
            .group_by(Resposta.ativo_id)
        )
    )
    _somar(
        (i, 1)
        for i in sessao.scalars(
            select(Ativo.id).where(
                Ativo.hospedagem_varredura_fonte.is_not(None), ~Ativo.hospedagem_confirmada
            )
        )
    )
    _somar(
        sessao.execute(
            select(AtivoTecnologia.ativo_id, func.count())
            .where(AtivoTecnologia.origem == ORIGEM)
            .group_by(AtivoTecnologia.ativo_id)
        )
    )
    for origem, destino in sessao.execute(
        select(Dependencia.origem_id, Dependencia.destino_id).where(Dependencia.a_confirmar)
    ):
        _somar([(origem, 1)] + ([(destino, 1)] if destino and destino != origem else []))
    return total


def em_conflito(sessao: Session, ativo_id: UUID) -> list[SugestaoEmConflito]:
    return list(
        sessao.scalars(
            select(SugestaoEmConflito)
            .where(SugestaoEmConflito.ativo_id == ativo_id)
            .order_by(SugestaoEmConflito.alvo)
        )
    )


def assuntos_do_catalogo(catalogo: Iterable[Any]) -> dict[str, tuple[int, str]]:
    """Camada e texto de cada pergunta que a divergência pode mostrar a qualquer leitor.

    A pergunta restrita fica de fora: a descrição da divergência traria o valor para quem não a
    vê (PENDENCIAS P56). A retirada não recebe sugestão.
    """
    return {
        p.id: (p.camada, p.texto)
        for p in catalogo
        if p.destino not in ("restrita", "retirada")
    }

def assuntos_das_perguntas(sessao: Session) -> dict[str, tuple[int, str]]:
    return assuntos_do_catalogo(sessao.scalars(select(Pergunta)))


def conflitos(
    linhas: Iterable[SugestaoEmConflito],
    respostas: Mapping[str, object],
    hospedagens: Sequence[str],
    hospedagem_confirmada: bool,
    assuntos: Mapping[str, tuple[int, str]],
) -> tuple[ConflitoDaVarredura, ...]:
    """`respostas` só com as confirmadas: é contra elas que a sugestão diverge."""
    achados = []
    for s in linhas:
        if s.alvo == "hospedagem":
            na_ficha = "|".join(sorted(hospedagens)) if hospedagem_confirmada else ""
            camada, assunto = 1, "Onde roda"
        else:
            pid = s.alvo.removeprefix("resposta:")
            if pid not in assuntos:
                continue
            camada, assunto = assuntos[pid]
            na_ficha = str(respostas.get(pid) or "")
        achados.append(
            ConflitoDaVarredura(
                alvo=s.alvo,
                valor=s.valor,
                fonte=s.fonte,
                em=s.coletado_em,
                na_ficha=na_ficha,
                camada=camada,
                assunto=assunto,
            )
        )
    return tuple(achados)
