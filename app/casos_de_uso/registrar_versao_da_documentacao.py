"""Uma versão nova da documentação do ativo (i10): um link ou um arquivo no Blob."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo, AtivoEvento, DocumentacaoVersao
from app.casos_de_uso.anexar_evidencia import ArquivoRecebido, anexar
from app.casos_de_uso.ler_ficha import (
    alvo_da_edicao,
    buscar_ativo,
    contexto_lido,
    documentacao_do_ativo,
    pergunta_que_vale,
)
from app.dominio.documentacao import PERGUNTA_DA_DOCUMENTACAO, conferir_link, proxima_versao
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import exigir_edicao_da_ficha
from app.esquemas.ativos import DocumentacaoDoAtivo


def numero_da_versao_atual(sessao: Session, ativo_id: UUID) -> int:
    """Lê o número da versão atual da documentação (última versão, maior número); 0 sem nenhuma."""
    return sessao.scalar(
        select(func.coalesce(func.max(DocumentacaoVersao.numero), 0)).where(
            DocumentacaoVersao.ativo_id == ativo_id
        )
    )


def gravar_versao(
    sessao: Session,
    ativo_id: UUID,
    numero: int,
    autor: UsuarioAtual,
    *,
    url: str | None = None,
    evidencia_id: UUID | None = None,
) -> None:
    """Grava a versão da documentação e o evento no histórico (nova versão, link, arquivo).

    Não confere nada: quem chama já conferiu o link, a permissão e o número.

    Args:
        numero: o número da versão nova, de `proxima_versao`.
        url: o link já conferido; ausente, a versão é o arquivo de `evidencia_id`.
    """
    tipo = "link" if url else "arquivo"
    sessao.add(
        DocumentacaoVersao(
            ativo_id=ativo_id,
            numero=numero,
            tipo=tipo,
            url=url,
            evidencia_id=evidencia_id,
            enviada_por=autor.id,
        )
    )
    sessao.add(
        AtivoEvento(
            ativo_id=ativo_id,
            tipo="documentacao",
            texto=f"Documentação atualizada por {autor.nome}: versão {numero} ({tipo})",
            dados={
                "pergunta_id": PERGUNTA_DA_DOCUMENTACAO,
                "numero": numero,
                "tipo": tipo,
                "evidencia_id": str(evidencia_id) if evidencia_id else None,
            },
            por=autor.id,
        )
    )
    sessao.flush()


def documentar_no_registro(
    sessao: Session, ativo_id: UUID, link: str | None, autor: UsuarioAtual
) -> None:
    """Grava a versão 1 da documentação do ativo novo com o link do registro (cadastro, i10).

    Args:
        link: o link já conferido por `conferir_link_do_registro`; None não grava nada.
    """
    if link:
        gravar_versao(sessao, ativo_id, 1, autor, url=link)


def _para_documentar(sessao: Session, id: UUID, autor: UsuarioAtual) -> Ativo:
    """Trava o ativo e confere quem documenta; a trava fecha a corrida entre ler e gravar."""
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
    pergunta_que_vale(sessao, PERGUNTA_DA_DOCUMENTACAO, contexto_lido(sessao, a), autor)
    return a


def registrar_link(
    sessao: Session, id: UUID, url: str, versao_atual: int, autor: UsuarioAtual
) -> DocumentacaoDoAtivo:
    """Cria a versão seguinte da documentação com um link (atualizar documentação, URL, wiki).

    Args:
        versao_atual: o número da versão atual que a pessoa viu; 0 sem nenhuma.
    Returns:
        A documentação do ativo, já com a versão nova como atual.
    Raises:
        NaoAutorizado: a pessoa não edita este ativo.
        RegraViolada: link fora de http(s), longo demais ou com usuário e senha.
        Conflito: `versao_atual` não é mais a atual.
    """
    a = _para_documentar(sessao, id, autor)
    link = conferir_link(url)
    numero = proxima_versao(numero_da_versao_atual(sessao, a.id), versao_atual=versao_atual)
    marcar_autor_na_sessao(sessao, autor.id)
    gravar_versao(sessao, a.id, numero, autor, url=link)
    return documentacao_do_ativo(sessao, a.id)


def registrar_arquivo(
    sessao: Session, id: UUID, arquivo: ArquivoRecebido, versao_atual: int, autor: UsuarioAtual
) -> DocumentacaoDoAtivo:
    """Cria a versão seguinte da documentação com um arquivo no Blob (upload, manual, anexo).

    O arquivo é guardado como evidência da i10, com os tipos e o tamanho da evidência, e
    baixa pela rota da evidência. O número é conferido antes do envio, para não guardar à
    toa, e de novo com o ativo travado, depois do envio, que pode levar minutos.

    Args:
        versao_atual: o número da versão atual que a pessoa viu; 0 sem nenhuma.
    Returns:
        A documentação do ativo, já com a versão nova como atual.
    Raises:
        NaoAutorizado: a pessoa não edita este ativo.
        RegraViolada: tipo, tamanho, nome ou conteúdo do arquivo fora da regra.
        Conflito: `versao_atual` não é mais a atual.
    """
    a = _para_documentar(sessao, id, autor)
    proxima_versao(numero_da_versao_atual(sessao, a.id), versao_atual=versao_atual)
    evidencia = anexar(sessao, id, PERGUNTA_DA_DOCUMENTACAO, arquivo, autor, anotar=False)
    a = buscar_ativo(sessao, id, trava=True)
    numero = proxima_versao(numero_da_versao_atual(sessao, a.id), versao_atual=versao_atual)
    gravar_versao(sessao, a.id, numero, autor, evidencia_id=evidencia.id)
    return documentacao_do_ativo(sessao, a.id)
