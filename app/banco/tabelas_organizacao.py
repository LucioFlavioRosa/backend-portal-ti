"""Tabelas da organização. Espelham a migration `0007`."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Text, func, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.banco import tabelas_acesso  # noqa: F401  # as chaves para `usuario` precisam dela
from app.banco.sessao import Tabela


class _Editavel:
    """Versão otimista e autoria: toda entidade editável tem, e a escrita confere."""

    versao: Mapped[int] = mapped_column(Integer, default=1)
    criado_por: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuario.id")
    )
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Torre(_Editavel, Tabela):
    __tablename__ = "torre"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    nome: Mapped[str] = mapped_column(Text)
    lider: Mapped[str | None] = mapped_column(Text)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    ordem: Mapped[int] = mapped_column(Integer, default=0)
    business_partners: Mapped[bool] = mapped_column(Boolean, default=False)


class N2(_Editavel, Tabela):
    __tablename__ = "n2"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    torre_id: Mapped[str] = mapped_column(Text, ForeignKey("torre.id"))
    nome: Mapped[str] = mapped_column(Text)
    owner: Mapped[str | None] = mapped_column(Text)
    ordem: Mapped[int] = mapped_column(Integer, default=0)


class LiderDaTorre(_Editavel, Tabela):
    """Guarda o líder da torre, uma pessoa do cadastro (gestor, responsável, liderança).

    O ativo escolhe o dele em `ativo.lider_da_torre_id`. O líder substituído fica com
    `ativo` falso, para o histórico dos ativos dizer o nome de antes. `nome_atual` é o
    nome da pessoa; sem pessoa (nome ambíguo na 0051), o `nome` gravado.
    """

    __tablename__ = "lider_da_torre"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    torre_id: Mapped[str] = mapped_column(Text, ForeignKey("torre.id"))
    nome: Mapped[str] = mapped_column(Text)
    ordem: Mapped[int] = mapped_column(Integer, default=0)
    pessoa_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("pessoa.id")
    )
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)


class LiderDaTi(_Editavel, Tabela):
    """A caixa fixa do topo do organograma. Uma linha só, e nenhuma até alguém cadastrar."""

    __tablename__ = "lider_da_ti"

    id: Mapped[bool] = mapped_column(Boolean, primary_key=True, default=True)
    nome: Mapped[str] = mapped_column(Text)
    cargo: Mapped[str | None] = mapped_column(Text)


class Area(_Editavel, Tabela):
    __tablename__ = "area"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    #: Único sem distinguir caixa (`citext` ou índice em `lower(nome)`, conforme o banco).
    nome: Mapped[str] = mapped_column(Text)
    sinonimos: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)


class Pessoa(_Editavel, Tabela):
    __tablename__ = "pessoa"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    nome: Mapped[str] = mapped_column(Text)
    #: Único sem distinguir caixa (`citext` ou índice em `lower(email)`). Compare em minúsculas.
    email: Mapped[str | None] = mapped_column(Text)
    usuario_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuario.id"), unique=True
    )


#: O nome mostrado do líder: o da pessoa, que renomear a pessoa atualiza.
LiderDaTorre.nome_atual = column_property(
    func.coalesce(
        select(Pessoa.nome)
        .where(Pessoa.id == LiderDaTorre.pessoa_id)
        .correlate_except(Pessoa)
        .scalar_subquery(),
        LiderDaTorre.nome,
    )
)
