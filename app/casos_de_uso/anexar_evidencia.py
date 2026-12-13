"""A evidência de uma resposta. O byte fica no Blob; o download passa pela API."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.armazenamento import blob
from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import AtivoEvento, Evidencia
from app.casos_de_uso.ler_ficha import (
    alvo_da_edicao,
    buscar_ativo,
    catalogo_de_perguntas,
    contexto_lido,
    papel_de,
    pergunta_que_vale,
)
from app.dominio.erros import NaoAutorizado, NaoEncontrado
from app.dominio.identidade import UsuarioAtual
from app.dominio.perguntas import le_o_respondido
from app.dominio.politica import exigir_edicao_da_ficha

NOME_MAXIMO = 200


#: O suficiente para a assinatura mais longa de `blob.ASSINATURAS`.
INICIO_DO_ARQUIVO = 16


@dataclass(frozen=True)
class ArquivoRecebido:
    nome: str
    tipo: str
    tamanho: int
    #: O multipart já está em disco: vai ao Blob em partes, sem carregar na memória.
    conteudo: BinaryIO


def anexar(
    sessao: Session,
    id: UUID,
    pergunta_id: str,
    arquivo: ArquivoRecebido,
    autor: UsuarioAtual,
    *,
    anotar: bool = True,
) -> Evidencia:
    """Guarda o arquivo no Blob e registra a evidência da pergunta (anexo, upload, prova).

    Confirma a transação antes do envio ao Blob, para devolver a conexão ao pool; a linha da
    evidência entra numa transação nova, que quem chama confirma.

    Args:
        anotar: grava o evento "Evidência anexada" no histórico; quem anota o próprio evento
            (a documentação versionada) passa False.
    Raises:
        NaoAutorizado: a pessoa não edita este ativo, ou a pergunta é restrita.
        RegraViolada: tipo, tamanho, nome ou conteúdo do arquivo fora da regra.
    """
    a = buscar_ativo(sessao, id)
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
    pergunta_que_vale(sessao, pergunta_id, contexto_lido(sessao, a), autor)

    blob.exigir_tipo_aceito(arquivo.tipo)
    blob.exigir_tamanho_aceito(arquivo.tamanho, arquivo.tipo)
    inicio = arquivo.conteudo.read(INICIO_DO_ARQUIVO)
    blob.exigir_arquivo_coerente(arquivo.nome, arquivo.tipo, inicio)
    arquivo.conteudo.seek(0)

    evidencia_id = uuid4()
    caminho = blob.caminho_da_evidencia(
        ativo_id=a.id,
        pergunta_id=pergunta_id,
        dia=datetime.now(UTC).date(),
        arquivo_id=evidencia_id,
        nome=arquivo.nome,
    )
    ativo_id = a.id
    # Devolve a conexão ao pool: um arquivo grande leva minutos até o Blob.
    sessao.commit()
    # Antes da linha: se o banco falhar depois, sobra um byte órfão, que não quebra nada.
    # O contrário deixaria uma evidência apontando para o vazio.
    blob.guardar(caminho, arquivo.conteudo, arquivo.tipo)

    marcar_autor_na_sessao(sessao, autor.id)
    nome = arquivo.nome[:NOME_MAXIMO]
    evidencia = Evidencia(
        id=evidencia_id,
        ativo_id=ativo_id,
        pergunta_id=pergunta_id,
        nome=nome,
        caminho_blob=caminho,
        tamanho=arquivo.tamanho,
        tipo_mime=arquivo.tipo,
        enviada_por=autor.id,
    )
    sessao.add(evidencia)
    if anotar:
        sessao.add(
            AtivoEvento(
                ativo_id=ativo_id,
                tipo="evidencia",
                texto=f"Evidência anexada por {autor.nome}: {nome}",
                dados={"pergunta_id": pergunta_id, "evidencia_id": str(evidencia_id)},
                por=autor.id,
            )
        )
    sessao.flush()
    return evidencia


def baixar(
    sessao: Session, id: UUID, evidencia_id: UUID, usuario: UsuarioAtual
) -> tuple[Evidencia, Iterator[bytes]]:
    evidencia = sessao.scalar(
        select(Evidencia).where(Evidencia.id == evidencia_id, Evidencia.ativo_id == id)
    )
    if evidencia is None:
        raise NaoEncontrado("Registro não encontrado.")
    # A evidência de pergunta restrita é dela: o link sozinho não basta.
    pergunta = next(
        (p for p in catalogo_de_perguntas(sessao) if p.id == evidencia.pergunta_id), None
    )
    if pergunta and not le_o_respondido(pergunta, papel_de(usuario)):
        raise NaoAutorizado("Esta evidência é de uma pergunta restrita a quem decide sobre ela.")
    return evidencia, blob.abrir(evidencia.caminho_blob)
