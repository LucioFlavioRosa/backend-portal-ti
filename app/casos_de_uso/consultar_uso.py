"""O uso medido do ativo (V3). Só leitura: a ficha, a divergência e a base usam daqui."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import LoginDoAtivo, UsoDoAtivo
from app.banco.tabelas_vocabulario import SituacaoAtivo
from app.dominio.uso import Medicao, antiga
from app.esquemas.uso import LoginSaida, UsoSaida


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
    )


def medicao(sessao: Session, ativo_id: UUID) -> Medicao | None:
    return medicao_de(sessao.get(UsoDoAtivo, ativo_id))


def todas(sessao: Session) -> dict[UUID, Medicao]:
    return {u.ativo_id: medicao_de(u) for u in sessao.scalars(select(UsoDoAtivo))}


def rotulos_de_situacao(sessao: Session) -> dict[str, str]:
    return {s.codigo: s.rotulo for s in sessao.scalars(select(SituacaoAtivo))}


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
    login = sessao.get(LoginDoAtivo, (ativo_id, "entra"))
    if login is None:
        return None
    return LoginSaida(
        fonte=login.fonte,
        periodo_dias=login.periodo_dias,
        sucesso=login.sucesso,
        falha=login.falha,
        ultimo_login=login.ultimo_login,
        pessoas_distintas=login.pessoas_distintas,
        coletado_em=login.coletado_em,
    )