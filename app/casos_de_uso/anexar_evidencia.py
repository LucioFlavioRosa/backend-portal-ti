"""A evidência de uma resposta. O byte fica no Blob; o download passa pela API."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.armazenamento import blob
from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import AtivoEvento, Evidencia
from app.casos_de_uso.ler_ficha import (
    alvo_da_edicao,
    buscar_ativo,
    contexto_do_ativo,
    pergunta_que_vale,
)
from app.dominio.erros import NaoEncontrado
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import exigir_edicao_da_ficha

NOME_MAXIMO = 200


@dataclass(frozen=True)
class ArquivoRecebido:
    nome: str
    tipo: str
    dados: bytes


def anexar(
    sessao: Session, id: UUID, pergunta_id: str, arquivo: ArquivoRecebido, autor: UsuarioAtual
) -> Evidencia:
    a = buscar_ativo(sessao, id)
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
    pergunta_que_vale(sessao, pergunta_id, contexto_do_ativo(a))

    blob.exigir_tipo_aceito(arquivo.tipo)
    blob.exigir_tamanho_aceito(len(arquivo.dados))
    blob.exigir_arquivo_coerente(arquivo.nome, arquivo.tipo, arquivo.dados)

    evidencia_id = uuid4()
    caminho = blob.caminho_da_evidencia(
        ativo_id=a.id,
        pergunta_id=pergunta_id,
        dia=datetime.now(UTC).date(),
        arquivo_id=evidencia_id,
        nome=arquivo.nome,
    )
    # Antes da linha: se o banco falhar depois, sobra um byte órfão, que não quebra nada.
    # O contrário deixaria uma evidência apontando para o vazio.
    blob.guardar(caminho, arquivo.dados, arquivo.tipo)

    marcar_autor_na_sessao(sessao, autor.id)
    nome = arquivo.nome[:NOME_MAXIMO]
    evidencia = Evidencia(
        id=evidencia_id,
        ativo_id=a.id,
        pergunta_id=pergunta_id,
        nome=nome,
        caminho_blob=caminho,
        tamanho=len(arquivo.dados),
        tipo_mime=arquivo.tipo,
        enviada_por=autor.id,
    )
    sessao.add(evidencia)
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="evidencia",
            texto=f"Evidência anexada por {autor.nome}: {nome}",
            dados={"pergunta_id": pergunta_id, "evidencia_id": str(evidencia_id)},
            por=autor.id,
        )
    )
    sessao.flush()
    return evidencia


def baixar(sessao: Session, id: UUID, evidencia_id: UUID) -> tuple[Evidencia, bytes]:
    evidencia = sessao.scalar(
        select(Evidencia).where(Evidencia.id == evidencia_id, Evidencia.ativo_id == id)
    )
    if evidencia is None:
        raise NaoEncontrado("Registro não encontrado.")
    return evidencia, blob.ler(evidencia.caminho_blob)

