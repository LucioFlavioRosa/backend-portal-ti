"""Tabelas de acesso. Espelham as migrations `0001` e `0002`."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    FetchedValue,
    ForeignKey,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import CITEXT, INET
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.banco.sessao import Tabela


def _bandeira() -> Mapped[bool]:
    """Bandeira de permissão do papel (perfil, direito), desligada por padrão."""
    return mapped_column(Boolean, default=False)


class Papel(Tabela):
    """Conjunto nomeado de bandeiras. O escopo fica em `UsuarioEscopo`."""

    __tablename__ = "papel"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    codigo: Mapped[str] = mapped_column(Text, unique=True)
    nome: Mapped[str] = mapped_column(Text)

    le_inventario: Mapped[bool] = mapped_column(Boolean, default=False)
    registra_ativo: Mapped[bool] = mapped_column(Boolean, default=False)
    edita_ficha_propria: Mapped[bool] = mapped_column(Boolean, default=False)
    edita_ficha_da_torre: Mapped[bool] = mapped_column(Boolean, default=False)
    edita_qualquer_ficha: Mapped[bool] = mapped_column(Boolean, default=False)
    define_responsaveis: Mapped[bool] = mapped_column(Boolean, default=False)
    classifica_fila: Mapped[bool] = mapped_column(Boolean, default=False)
    decide_reclassificacao: Mapped[bool] = mapped_column(Boolean, default=False)
    aprova_selo_de_qualquer_ficha: Mapped[bool] = mapped_column(Boolean, default=False)
    cadastra_tecnologia: Mapped[bool] = mapped_column(Boolean, default=False)
    define_radar: Mapped[bool] = mapped_column(Boolean, default=False)
    aceita_excecao: Mapped[bool] = mapped_column(Boolean, default=False)
    resolve_divergencia: Mapped[bool] = mapped_column(Boolean, default=False)
    certifica_ficha: Mapped[bool] = mapped_column(Boolean, default=True)
    administra_acessos: Mapped[bool] = mapped_column(Boolean, default=False)
    administra_dicionarios: Mapped[bool] = mapped_column(Boolean, default=False)
    mantem_identificadores: Mapped[bool] = mapped_column(Boolean, default=False)
    importa_varredura: Mapped[bool] = mapped_column(Boolean, default=False)
    # Inventário de Agentes de IA (0040).
    governa_agentes_ia: Mapped[bool] = _bandeira()
    importa_agentes_ia: Mapped[bool] = _bandeira()

    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class UsuarioEscopo(Tabela):
    """Torres em que a pessoa escreve."""

    __tablename__ = "usuario_escopo"

    usuario_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="CASCADE"), primary_key=True
    )
    dimensao: Mapped[str] = mapped_column(Text, primary_key=True)
    valor: Mapped[str] = mapped_column(Text, primary_key=True)
    concedido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Usuario(Tabela):
    __tablename__ = "usuario"

    id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    entra_object_id: Mapped[str] = mapped_column(Text, unique=True)
    #: CITEXT: o Entra ID pode devolver a claim com outra caixa.
    email: Mapped[str] = mapped_column(CITEXT, unique=True)
    nome: Mapped[str] = mapped_column(Text)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)
    provisionado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    ultimo_acesso_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: Nulo: autenticado pelo diretório e autorizado a nada, até alguém conceder.
    papel_id: Mapped[int | None] = mapped_column(
        SmallInteger, ForeignKey("papel.id"), nullable=True
    )
    #: Falso e sem linha em `usuario_escopo` não alcança nenhuma torre.
    acesso_irrestrito: Mapped[bool] = mapped_column(Boolean, default=False)
    #: Acesso externo dado à mão, pela tela, com prazo.
    externo: Mapped[bool] = mapped_column(Boolean, default=False)
    #: Convidado B2B, classificado no login (`aplicar_perfil_do_grupo`). Nulo: ainda não
    #: classificado. FetchedValue: o INSERT do ORM deixa a coluna de fora, porque a aplicação
    #: não tem direito de inseri-la (só o login, pela função, a escreve).
    convidado: Mapped[bool | None] = mapped_column(Boolean, FetchedValue(), nullable=True)
    acesso_expira_em: Mapped[date | None] = mapped_column(Date, nullable=True)
    papel_concedido_por: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuario.id"), nullable=True
    )
    papel_concedido_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: Cookie de sessão emitido antes disto é recusado. Sair grava agora (0037).
    sessoes_validas_desde: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AcessoLog(Tabela):
    __tablename__ = "acesso_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    usuario_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuario.id"), nullable=True
    )
    email_tentado: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocorrido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    ip: Mapped[str | None] = mapped_column(INET, nullable=True)
    resultado: Mapped[str] = mapped_column(Text)
