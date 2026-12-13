"""A evidência de uma resposta. O byte fica no Blob; o download passa pela API."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import BinaryIO
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.armazenamento import blob
from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo, AtivoEvento, Evidencia
from app.casos_de_uso.ler_ficha import (
    alvo_da_edicao,
    buscar_ativo,
    catalogo_de_perguntas,
    contexto_lido,
    papel_de,
    pergunta_que_vale,
)
from app.dominio.documentacao import exigir_anexo_fora_da_documentacao
from app.dominio.erros import NaoAutorizado, NaoEncontrado
from app.dominio.identidade import UsuarioAtual
from app.dominio.perguntas import le_o_respondido
from app.dominio.politica import exigir_edicao_da_ficha

_log = logging.getLogger(__name__)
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


def conferir_quem_anexa(sessao: Session, a: Ativo, pergunta_id: str, autor: UsuarioAtual) -> None:
    """Confere se a pessoa anexa arquivo nesta pergunta do ativo (permissão, edição, owner).

    Raises:
        NaoAutorizado: a pessoa não edita este ativo, ou a pergunta é restrita.
        RegraViolada: a pergunta saiu da ficha ou não vale para a natureza do ativo.
    """
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
    pergunta_que_vale(sessao, pergunta_id, contexto_lido(sessao, a), autor)


@dataclass(frozen=True)
class ArquivoGuardado:
    """Um arquivo já no Blob, à espera da linha da evidência (upload feito, caminho, blob)."""

    evidencia_id: UUID
    caminho: str


def guardar_arquivo(
    sessao: Session, ativo_id: UUID, pergunta_id: str, arquivo: ArquivoRecebido
) -> ArquivoGuardado:
    """Confere o arquivo e o guarda no Blob, fora da transação (upload, envio, anexo).

    Confirma a transação antes do envio, para devolver a conexão ao pool: um arquivo grande
    leva minutos até o Blob. O que quem chama travou antes deixa de valer.

    Raises:
        RegraViolada: tipo, tamanho, nome ou conteúdo do arquivo fora da regra.
    """
    blob.exigir_tipo_aceito(arquivo.tipo)
    blob.exigir_tamanho_aceito(arquivo.tamanho, arquivo.tipo)
    inicio = arquivo.conteudo.read(INICIO_DO_ARQUIVO)
    blob.exigir_arquivo_coerente(arquivo.nome, arquivo.tipo, inicio)
    arquivo.conteudo.seek(0)

    evidencia_id = uuid4()
    caminho = blob.caminho_da_evidencia(
        ativo_id=ativo_id,
        pergunta_id=pergunta_id,
        dia=datetime.now(UTC).date(),
        arquivo_id=evidencia_id,
        nome=arquivo.nome,
    )
    sessao.commit()
    # Antes da linha: se o banco falhar depois, sobra um byte órfão, que não quebra nada.
    # O contrário deixaria uma evidência apontando para o vazio.
    blob.guardar(caminho, arquivo.conteudo, arquivo.tipo)
    return ArquivoGuardado(evidencia_id=evidencia_id, caminho=caminho)


def gravar_evidencia(
    sessao: Session,
    ativo_id: UUID,
    pergunta_id: str,
    guardado: ArquivoGuardado,
    arquivo: ArquivoRecebido,
    autor: UsuarioAtual,
) -> Evidencia:
    """Grava a linha da evidência de um arquivo já guardado no Blob (registro, anexo, prova)."""
    evidencia = Evidencia(
        id=guardado.evidencia_id,
        ativo_id=ativo_id,
        pergunta_id=pergunta_id,
        nome=arquivo.nome[:NOME_MAXIMO],
        caminho_blob=guardado.caminho,
        tamanho=arquivo.tamanho,
        tipo_mime=arquivo.tipo,
        enviada_por=autor.id,
    )
    sessao.add(evidencia)
    sessao.flush()
    return evidencia


def apagar_guardado(guardado: ArquivoGuardado) -> None:
    """Apaga do Blob o arquivo que ficou sem evidência (órfão, limpeza, desfazer envio).

    Melhor esforço: se o apagamento falhar, fica o registro no log e o byte órfão.
    """
    try:
        blob.apagar(guardado.caminho)
    except Exception:
        _log.exception("Não foi possível apagar o arquivo órfão %s", guardado.caminho)


def anexar(
    sessao: Session, id: UUID, pergunta_id: str, arquivo: ArquivoRecebido, autor: UsuarioAtual
) -> Evidencia:
    """Guarda o arquivo no Blob e registra a evidência da pergunta (anexo, upload, prova).

    A linha da evidência entra numa transação nova, depois do envio, que quem chama confirma.

    Raises:
        NaoAutorizado: a pessoa não edita este ativo, ou a pergunta é restrita.
        RegraViolada: a i10, que se documenta pelas versões, ou arquivo fora da regra.
    """
    a = buscar_ativo(sessao, id)
    conferir_quem_anexa(sessao, a, pergunta_id, autor)
    exigir_anexo_fora_da_documentacao(pergunta_id)
    ativo_id = a.id
    guardado = guardar_arquivo(sessao, ativo_id, pergunta_id, arquivo)

    marcar_autor_na_sessao(sessao, autor.id)
    evidencia = gravar_evidencia(sessao, ativo_id, pergunta_id, guardado, arquivo, autor)
    sessao.add(
        AtivoEvento(
            ativo_id=ativo_id,
            tipo="evidencia",
            texto=f"Evidência anexada por {autor.nome}: {evidencia.nome}",
            dados={"pergunta_id": pergunta_id, "evidencia_id": str(evidencia.id)},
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
