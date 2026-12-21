"""O uso medido do ativo (V3). Só leitura: a ficha, a divergência e a base usam daqui."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import AtivoIdentificador, LoginDoAtivo, UsoDoAtivo, UsoPorFonte
from app.banco.tabelas_vocabulario import SituacaoAtivo
from app.dominio.casamento_da_varredura import fontes_dos_tipos
from app.dominio.leitores import entra
from app.dominio.uso import Medicao, UsoDaFonte, antiga, situacao_do_uso
from app.dominio.varredura import FONTES
from app.esquemas.uso import LoginSaida, Uso90DiasSaida, UsoDaFonteSaida, UsoSaida


def medicao_de(u: UsoDoAtivo | None) -> Medicao | None:
    if u is None:
        return None
    return Medicao(
        pessoas_que_usam=u.pessoas_que_usam,
        acessos_30d=u.acessos_30d,
        sem_uso_90d=u.sem_uso_90d,
        medido_em=u.medido_em,
        origem=u.origem,
        fonte=u.fonte,
        combinada=u.combinada,
    )


def medicao(sessao: Session, ativo_id: UUID) -> Medicao | None:
    return medicao_de(sessao.get(UsoDoAtivo, ativo_id))


def todas(sessao: Session) -> dict[UUID, Medicao]:
    return {u.ativo_id: medicao_de(u) for u in sessao.scalars(select(UsoDoAtivo))}


def rotulos_de_situacao(sessao: Session) -> dict[str, str]:
    return {s.codigo: s.rotulo for s in sessao.scalars(select(SituacaoAtivo))}


def uso_da_fonte(u: UsoPorFonte | None) -> UsoDaFonte | None:
    """Lê a linha gravada do uso por fonte como a regra a usa (coleta, medição da fonte)."""
    if u is None:
        return None
    return UsoDaFonte(
        fonte=u.fonte,
        com_atividade_90d=u.com_atividade_90d,
        acessos=u.acessos,
        coletado_em=u.coletado_em,
    )


def por_fonte(sessao: Session, ativo_id: UUID) -> list[UsoDaFonte]:
    """O que cada fonte da varredura mediu no ativo, na ordem das fontes (Entra, Azure…)."""
    medidas = {
        u.fonte: uso_da_fonte(u)
        for u in sessao.scalars(select(UsoPorFonte).where(UsoPorFonte.ativo_id == ativo_id))
    }
    return [medidas[f] for f in FONTES if f in medidas]


def fontes_que_cobrem(sessao: Session, ativo_id: UUID) -> frozenset[str]:
    """As plataformas de que o ativo tem identificador técnico (cobertura do uso, fontes)."""
    return fontes_dos_tipos(
        sessao.scalars(
            select(AtivoIdentificador.tipo).where(AtivoIdentificador.ativo_id == ativo_id)
        )
    )


def em_90_dias(sessao: Session, ativo_id: UUID) -> Uso90DiasSaida:
    """O uso nos últimos 90 dias pelas fontes da varredura: sim, não ou sem informação."""
    medidas = por_fonte(sessao, ativo_id)
    cobrem = fontes_que_cobrem(sessao, ativo_id)
    medidas_por_fonte = {u.fonte for u in medidas}
    return Uso90DiasSaida(
        situacao=situacao_do_uso(medidas, cobrem),
        fontes=[
            UsoDaFonteSaida(
                fonte=u.fonte,
                com_atividade_90d=u.com_atividade_90d,
                acessos=u.acessos,
                coletado_em=u.coletado_em,
                cobre=u.fonte in cobrem,
            )
            for u in medidas
        ],
        fontes_que_cobrem=[f for f in FONTES if f in cobrem],
        fontes_sem_coleta=[f for f in FONTES if f in cobrem and f not in medidas_por_fonte],
    )


def do_ativo(sessao: Session, ativo_id: UUID, hoje: date) -> UsoSaida | None:
    u = sessao.get(UsoDoAtivo, ativo_id)
    if u is None:
        return None
    return UsoSaida(
        pessoas_que_usam=u.pessoas_que_usam,
        acessos_30d=u.acessos_30d,
        sem_uso_90d=u.sem_uso_90d,
        medido_em=u.medido_em,
        origem=u.origem,
        fonte=u.fonte,
        antiga=antiga(u.medido_em, hoje),
        versao=u.versao,
    )


def login_do_ativo(sessao: Session, ativo_id: UUID) -> LoginSaida | None:
    """O login do ativo pelo Entra ID na ficha (sucesso, falha, último login); nulo sem coleta."""
    login = sessao.get(LoginDoAtivo, (ativo_id, entra.FONTE))
    if login is None:
        return None
    return LoginSaida(
        fonte=login.fonte,
        periodo_dias=login.periodo_dias,
        sucesso=login.sucesso,
        falha=login.falha,
        ultimo_login=login.ultimo_login,
        # Nenhum arquivo traz pessoas distintas (Q4): sempre sem informação.
        pessoas_distintas=None,
        coletado_em=login.coletado_em,
    )
