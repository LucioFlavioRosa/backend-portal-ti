"""Consultar e manter o Mapa de funções: divisões, subdivisões e a transferência de ativos."""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.dominio.identidade import UsuarioAtual
from app.esquemas.mapa_de_funcoes import (
    AtivoNaSubdivisao,
    DivisaoEdicao,
    DivisaoNova,
    DivisaoSaida,
    MapaDeFuncoesSaida,
    SubdivisaoEdicao,
    SubdivisaoNova,
    SubdivisaoSaida,
    Transferencia,
)
from app.esquemas.organizacao import Movimento


def consultar(sessao: Session) -> MapaDeFuncoesSaida:
    raise NotImplementedError


def cadastrar_divisao(sessao: Session, dados: DivisaoNova) -> DivisaoSaida:
    raise NotImplementedError


def editar_divisao(sessao: Session, id: str, dados: DivisaoEdicao) -> DivisaoSaida:
    raise NotImplementedError


def mover_divisao(sessao: Session, id: str, movimento: Movimento) -> MapaDeFuncoesSaida:
    raise NotImplementedError


def remover_divisao(sessao: Session, id: str) -> None:
    raise NotImplementedError


def cadastrar_subdivisao(sessao: Session, dados: SubdivisaoNova) -> SubdivisaoSaida:
    raise NotImplementedError


def editar_subdivisao(sessao: Session, id: str, dados: SubdivisaoEdicao) -> SubdivisaoSaida:
    raise NotImplementedError


def mover_subdivisao(sessao: Session, id: str, movimento: Movimento) -> MapaDeFuncoesSaida:
    raise NotImplementedError


def remover_subdivisao(sessao: Session, id: str) -> None:
    raise NotImplementedError


def ativos_da_subdivisao(sessao: Session, id: str) -> list[AtivoNaSubdivisao]:
    raise NotImplementedError


def transferir_ativo(
    sessao: Session, id: str, dados: Transferencia, autor: UsuarioAtual
) -> list[AtivoNaSubdivisao]:
    raise NotImplementedError
