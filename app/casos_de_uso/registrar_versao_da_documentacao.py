"""Uma versão nova da documentação do ativo (i10): um link ou um arquivo no Blob."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo, AtivoEvento, DocumentacaoVersao
from app.casos_de_uso.anexar_evidencia import (
    ArquivoRecebido,
    apagar_guardado,
    conferir_quem_anexa,
    gravar_evidencia,
    guardar_arquivo,
)
from app.casos_de_uso.ler_ficha import buscar_ativo, documentacao_do_ativo
from app.dominio.documentacao import (
    DOCUMENTACAO_MUDOU,
    PERGUNTA_DA_DOCUMENTACAO,
    conferir_link,
    proxima_versao,
)
from app.dominio.erros import Conflito
from app.dominio.identidade import UsuarioAtual
from app.esquemas.ativos import DocumentacaoDoAtivo

#: A unique de `(ativo_id, numero)`: a segunda versão com o mesmo número é um 409.
NUMERO_UNICO = "documentacao_versao_numero_unico"


def numero_da_versao_atual(sessao: Session, ativo_id: UUID) -> int:
    """Lê o número da versão atual da documentação (última versão, maior número); 0 sem nenhuma."""
    return sessao.scalar(
        select(func.coalesce(func.max(DocumentacaoVersao.numero), 0)).where(
            DocumentacaoVersao.ativo_id == ativo_id
        )
    )


def _numero_seguinte(sessao: Session, ativo_id: UUID, versao_atual: int) -> int:
    """Dá o número da versão nova contra o gravado (próxima versão, concorrência, 409)."""
    return proxima_versao(numero_da_versao_atual(sessao, ativo_id), versao_atual=versao_atual)


def gravar_versao_de_link(
    sessao: Session, ativo_id: UUID, numero: int, url: str, autor: UsuarioAtual
) -> None:
    """Grava uma versão `link` da documentação e o evento (nova versão, URL, wiki).

    Não confere nada: quem chama já conferiu o link, a permissão e o número.

    Raises:
        Conflito: outra versão com o mesmo número entrou antes.
    """
    versao = DocumentacaoVersao(
        ativo_id=ativo_id, numero=numero, tipo="link", url=url, enviada_por=autor.id
    )
    _gravar(sessao, versao, autor)


def gravar_versao_de_arquivo(
    sessao: Session, ativo_id: UUID, numero: int, evidencia_id: UUID, autor: UsuarioAtual
) -> None:
    """Grava uma versão `arquivo` da documentação e o evento (nova versão, upload, manual).

    Não confere nada: quem chama já gravou a evidência e conferiu a permissão e o número.

    Raises:
        Conflito: outra versão com o mesmo número entrou antes.
    """
    versao = DocumentacaoVersao(
        ativo_id=ativo_id,
        numero=numero,
        tipo="arquivo",
        evidencia_id=evidencia_id,
        enviada_por=autor.id,
    )
    _gravar(sessao, versao, autor)


def _gravar(sessao: Session, versao: DocumentacaoVersao, autor: UsuarioAtual) -> None:
    """Grava a versão e o evento `documentacao`; o número repetido vira 409."""
    evidencia = str(versao.evidencia_id) if versao.evidencia_id else None
    try:
        with sessao.begin_nested():
            sessao.add(versao)
            sessao.add(
                AtivoEvento(
                    ativo_id=versao.ativo_id,
                    tipo="documentacao",
                    texto=(
                        f"Documentação atualizada por {autor.nome}: "
                        f"versão {versao.numero} ({versao.tipo})"
                    ),
                    dados={
                        "pergunta_id": PERGUNTA_DA_DOCUMENTACAO,
                        "numero": versao.numero,
                        "tipo": versao.tipo,
                        "evidencia_id": evidencia,
                    },
                    por=autor.id,
                )
            )
    except IntegrityError as erro:
        if getattr(erro.orig.diag, "constraint_name", None) != NUMERO_UNICO:
            raise
        raise Conflito(DOCUMENTACAO_MUDOU) from erro


def documentar_no_registro(
    sessao: Session, ativo_id: UUID, link: str | None, autor: UsuarioAtual
) -> None:
    """Grava a versão 1 da documentação do ativo novo com o link do registro (cadastro, i10).

    Args:
        link: o link já conferido por `conferir_link_do_registro`; None não grava nada.
    """
    if link:
        gravar_versao_de_link(sessao, ativo_id, 1, link, autor)


def _para_documentar(sessao: Session, id: UUID, autor: UsuarioAtual) -> Ativo:
    """Trava o ativo e confere quem documenta (permissão, owner, i10, trava de linha).

    A trava fecha a corrida entre ler o número da versão atual e gravar a seguinte.

    Raises:
        NaoEncontrado: o ativo não existe.
        NaoAutorizado: a pessoa não edita este ativo.
    """
    a = buscar_ativo(sessao, id, trava=True)
    conferir_quem_anexa(sessao, a, PERGUNTA_DA_DOCUMENTACAO, autor)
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
    numero = _numero_seguinte(sessao, a.id, versao_atual)
    marcar_autor_na_sessao(sessao, autor.id)
    gravar_versao_de_link(sessao, a.id, numero, link, autor)
    return documentacao_do_ativo(sessao, a.id)


def registrar_arquivo(
    sessao: Session, id: UUID, arquivo: ArquivoRecebido, versao_atual: int, autor: UsuarioAtual
) -> DocumentacaoDoAtivo:
    """Cria a versão seguinte da documentação com um arquivo no Blob (upload, manual, anexo).

    O arquivo é guardado como evidência da i10, com os tipos e o tamanho da evidência, e
    baixa pela rota da evidência. O envio solta a transação; depois dele, o ativo é travado
    de novo e a permissão, a pergunta e o número são conferidos outra vez, antes de gravar a
    evidência. Qualquer recusa depois do envio apaga o arquivo enviado.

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
    _numero_seguinte(sessao, a.id, versao_atual)
    guardado = guardar_arquivo(sessao, a.id, PERGUNTA_DA_DOCUMENTACAO, arquivo)
    try:
        a = _para_documentar(sessao, id, autor)
        numero = _numero_seguinte(sessao, a.id, versao_atual)
        marcar_autor_na_sessao(sessao, autor.id)
        evidencia = gravar_evidencia(
            sessao, a.id, PERGUNTA_DA_DOCUMENTACAO, guardado, arquivo, autor
        )
        gravar_versao_de_arquivo(sessao, a.id, numero, evidencia.id, autor)
    except Exception:
        apagar_guardado(guardado)
        raise
    return documentacao_do_ativo(sessao, a.id)
