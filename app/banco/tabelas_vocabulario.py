"""Dicionários, capabilities e perguntas. Espelham as migrations `0006`, `0008` e `0009`.

A aplicação só lê os dicionários e as perguntas, que mudam por migration. O Mapa de funções
(`BlocoDeCapability` e `Funcao`) a aplicação também edita (0058).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, SmallInteger, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.banco.sessao import Tabela


class _Dicionario:
    codigo: Mapped[str] = mapped_column(Text, primary_key=True)
    rotulo: Mapped[str] = mapped_column(Text)
    descricao: Mapped[str | None] = mapped_column(Text)
    ordem: Mapped[int] = mapped_column(SmallInteger)
    ativo: Mapped[bool] = mapped_column(Boolean, default=True)


class Natureza(_Dicionario, Tabela):
    __tablename__ = "natureza"

    rotulo_curto: Mapped[str] = mapped_column(Text)


class ModeloGestao(_Dicionario, Tabela):
    __tablename__ = "modelo_gestao"

    rotulo_curto: Mapped[str] = mapped_column(Text)
    fora_da_ti: Mapped[bool] = mapped_column(Boolean, default=False)


class CamadaArquitetura(_Dicionario, Tabela):
    __tablename__ = "camada_arquitetura"

    subtitulo: Mapped[str | None] = mapped_column(Text)


class Hospedagem(_Dicionario, Tabela):
    __tablename__ = "hospedagem"

    subtitulo: Mapped[str | None] = mapped_column(Text)
    e_pendencia: Mapped[bool] = mapped_column(Boolean, default=False)


class SituacaoAtivo(_Dicionario, Tabela):
    __tablename__ = "situacao_ativo"

    conta_na_base: Mapped[bool] = mapped_column(Boolean, default=False)


class Criticidade(_Dicionario, Tabela):
    __tablename__ = "criticidade"

    faixa: Mapped[int] = mapped_column(SmallInteger)


class ToleranciaParada(_Dicionario, Tabela):
    __tablename__ = "tolerancia_parada"

    horas: Mapped[int] = mapped_column(Integer)


class Profundidade(_Dicionario, Tabela):
    __tablename__ = "profundidade"

    nivel: Mapped[int] = mapped_column(SmallInteger)
    meses_do_selo: Mapped[int] = mapped_column(SmallInteger)
    tempo_estimado: Mapped[str | None] = mapped_column(Text)


class TipoDeIdentificador(Tabela):
    """Varreduras na plataforma, V1. O formato fica no dado; o domínio só aplica a regex."""

    __tablename__ = "tipo_de_identificador"

    codigo: Mapped[str] = mapped_column(Text, primary_key=True)
    rotulo: Mapped[str] = mapped_column(Text)
    formato: Mapped[str] = mapped_column(Text)
    exemplo: Mapped[str] = mapped_column(Text)
    ordem: Mapped[int] = mapped_column(Integer)


class TipoTecnologia(_Dicionario, Tabela):
    __tablename__ = "tipo_tecnologia"


class Radar(_Dicionario, Tabela):
    __tablename__ = "radar"

    gravidade: Mapped[int] = mapped_column(SmallInteger)


class TermoDeTecnologia(_Dicionario, Tabela):
    __tablename__ = "termo_de_tecnologia"


class PalavraDeAtivo(_Dicionario, Tabela):
    __tablename__ = "palavra_de_ativo"


class TermoDoGlossario(_Dicionario, Tabela):
    __tablename__ = "termo_do_glossario"

    grupo: Mapped[str] = mapped_column(Text)
    termo: Mapped[str] = mapped_column(Text)
    definicao: Mapped[str] = mapped_column(Text)


class BlocoDeCapability(Tabela):
    """Divisão do Mapa de funções (bloco, grupo de funções de negócio); editada na aplicação."""

    __tablename__ = "bloco_de_capability"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    nome: Mapped[str] = mapped_column(Text)
    #: Pela regra de `dominio.nome_do_ativo.nome_normalizado`; único entre as divisões.
    nome_normalizado: Mapped[str] = mapped_column(Text)
    area: Mapped[str | None] = mapped_column(Text)
    ordem: Mapped[int] = mapped_column(SmallInteger)
    versao: Mapped[int] = mapped_column(Integer, default=1)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Funcao(Tabela):
    """Subdivisão do Mapa de funções (função de negócio, caixa); editada na aplicação."""

    __tablename__ = "funcao"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    bloco_id: Mapped[str] = mapped_column(Text, ForeignKey("bloco_de_capability.id"))
    grupo: Mapped[str | None] = mapped_column(Text)
    nome: Mapped[str] = mapped_column(Text)
    #: Pela regra de `dominio.nome_do_ativo.nome_normalizado`; único dentro da divisão.
    nome_normalizado: Mapped[str] = mapped_column(Text)
    ordem: Mapped[int] = mapped_column(SmallInteger)
    versao: Mapped[int] = mapped_column(Integer, default=1)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Pergunta(Tabela):
    __tablename__ = "pergunta"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    camada: Mapped[int] = mapped_column(SmallInteger)
    secao: Mapped[str] = mapped_column(Text)
    texto: Mapped[str] = mapped_column(Text)
    nivel: Mapped[str] = mapped_column(Text, ForeignKey("profundidade.codigo"))
    opcional_na_basica: Mapped[bool] = mapped_column(Boolean, default=False)
    tipo_resposta: Mapped[str] = mapped_column(Text)
    tipo_dependencia: Mapped[str | None] = mapped_column(Text)
    opcoes: Mapped[list | None] = mapped_column(JSONB)
    dica: Mapped[str | None] = mapped_column(Text)
    exemplo: Mapped[str | None] = mapped_column(Text)
    so_para_naturezas: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    ordem: Mapped[int] = mapped_column(SmallInteger)
    destino: Mapped[str] = mapped_column(Text, default="ficha")
    restrita_a: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    aceita_evidencia: Mapped[bool] = mapped_column(Boolean, default=False)
    rotulo_do_complemento: Mapped[str | None] = mapped_column(Text)


class PerguntaDispensa(Tabela):
    __tablename__ = "pergunta_dispensa"

    pergunta_id: Mapped[str] = mapped_column(Text, ForeignKey("pergunta.id"), primary_key=True)
    por: Mapped[str] = mapped_column(Text, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, primary_key=True)
    motivo: Mapped[str] = mapped_column(Text)


class PerguntaVariante(Tabela):
    __tablename__ = "pergunta_variante"

    pergunta_id: Mapped[str] = mapped_column(Text, ForeignKey("pergunta.id"), primary_key=True)
    por: Mapped[str] = mapped_column(Text, primary_key=True)
    codigo: Mapped[str] = mapped_column(Text, primary_key=True)
    texto: Mapped[str | None] = mapped_column(Text)
    dica: Mapped[str | None] = mapped_column(Text)
