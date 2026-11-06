"""O caminho no blob, e o que se recusa na porta.

POR QUE ESTE ARQUIVO EXISTE
---------------------------
Nada aqui toca no banco nem no armazenamento: são as decisões que o upload toma
ANTES de gravar qualquer coisa. Justamente por serem baratas, elas são as que
ninguém testa — e são as que, erradas, deixam dois arquivos ocupando o mesmo
caminho ou um vídeo de 800 MB atravessando a rede antes de ser recusado.
"""

from __future__ import annotations

import re
from datetime import date
from uuid import UUID

import pytest

from app.armazenamento import blob
from app.dominio.erros import RegraViolada

# -- o que se recusa antes de gastar rede --------------------------------------


def test_tipo_fora_da_lista_e_recusado_dizendo_o_que_serve():
    """A mensagem lista os aceitos.

    "Tipo não permitido" manda a pessoa adivinhar; dizer quais servem resolve
    na primeira tentativa.
    """
    with pytest.raises(RegraViolada) as erro:
        blob.exigir_tipo_aceito("application/x-msdownload")

    assert "pdf" in str(erro.value)


def test_o_pdf_passa():
    blob.exigir_tipo_aceito("application/pdf")


def test_arquivo_vazio_e_recusado():
    with pytest.raises(RegraViolada, match="vazio"):
        blob.exigir_tamanho_aceito(0)


def test_acima_do_limite_e_recusado_com_o_tamanho_na_mensagem():
    """Saber que passou não basta: a pessoa precisa saber por quanto."""
    with pytest.raises(RegraViolada) as erro:
        blob.exigir_tamanho_aceito(501 * 1024 * 1024)

    mensagem = str(erro.value)
    assert "501" in mensagem and "500" in mensagem
    #: E o que fazer a respeito, que é a parte que a pessoa consegue agir.
    assert "Reduza" in mensagem


def test_no_limite_exato_passa():
    """O limite é o maior aceito, e não o menor recusado.

    Um `>=` no lugar do `>` recusaria o arquivo de exatamente 25 MB dizendo que
    o limite é 25 MB — a mensagem contradiria a regra.
    """
    blob.exigir_tamanho_aceito(25 * 1024 * 1024)


# -- o tipo declarado nao vale por si -------------------------------------------
#
# Medido pela API antes de existir esta secao: `programa.exe` enviado com
# `Content-Type: application/pdf` voltou 201 e foi guardado. O `Content-Type` do
# multipart e escrito por QUEM ENVIA, e a lista de permitidos, sozinha, so barra
# quem nao tenta.


def test_exe_com_content_type_de_pdf_e_recusado():
    """O caso exato que a API aceitou. Duas conferencias o barram.

    A extensao nao casa com o tipo declarado — e mesmo que casasse, os
    primeiros bytes nao sao os de um PDF.
    """
    with pytest.raises(RegraViolada):
        blob.exigir_arquivo_coerente(
            "programa.exe", "application/pdf", b"MZ\x90\x00\x03"
        )


def test_exe_renomeado_para_pdf_tambem_e_recusado():
    """Trocar a extensao junto com o tipo nao basta.

    A extensao passa a casar, e e a ASSINATURA que barra: `MZ` e um executavel
    do Windows, nao um PDF.
    """
    with pytest.raises(RegraViolada, match="nao corresponde"):
        blob.exigir_arquivo_coerente(
            "programa.pdf", "application/pdf", b"MZ\x90\x00\x03"
        )


def test_pdf_de_verdade_passa():
    blob.exigir_arquivo_coerente("nota.pdf", "application/pdf", b"%PDF-1.7\n")


def test_pdf_verdadeiro_com_nome_de_executavel_e_recusado():
    """O oposto do disfarce, e igualmente perigoso.

    Um PDF legitimo chamado `relatorio.exe` sai do download com esse nome, e o
    Windows o trata como programa. A conferencia de extensao pega os dois lados.
    """
    with pytest.raises(RegraViolada, match="extensao"):
        blob.exigir_arquivo_coerente("relatorio.exe", "application/pdf", b"%PDF-1.7\n")


def test_jpeg_aceita_as_duas_extensoes_de_uso_corrente():
    """`.jpg` e `.jpeg` sao o mesmo formato. Recusar uma seria armadilha."""
    for nome in ("foto.jpg", "foto.jpeg"):
        blob.exigir_arquivo_coerente(nome, "image/jpeg", b"\xff\xd8\xff\xe0")


# -- a rota do arquivo escapa do teto global de corpo ---------------------------


# -- de onde vem a credencial do Storage ---------------------------------------


def test_endereco_https_autentica_pela_identidade(monkeypatch):
    """No Azure a conta tem a chave de acesso DESLIGADA.

    Não existe cadeia de conexão para montar: quem prova quem somos é a
    identidade do contêiner. Montar `from_connection_string` com um endereço
    `https://` falharia dizendo que a cadeia é inválida — erro que não tem
    relação nenhuma com a causa.
    """
    from app.armazenamento import blob

    chamadas = {}

    class ServicoFalso:
        def __init__(self, account_url=None, credential=None):
            chamadas["account_url"] = account_url
            chamadas["credential"] = credential

        @classmethod
        def from_connection_string(cls, cadeia):
            chamadas["cadeia"] = cadeia
            return cls()

    monkeypatch.setattr(blob, "BlobServiceClient", ServicoFalso)
    monkeypatch.setattr(
        "app.seguranca.identidade_azure.credencial", lambda: "a-identidade"
    )

    blob._servico("https://stpainel.blob.core.windows.net/")

    assert chamadas["account_url"] == "https://stpainel.blob.core.windows.net/"
    assert chamadas["credential"] == "a-identidade"
    assert "cadeia" not in chamadas


def test_cadeia_de_conexao_continua_valendo(monkeypatch):
    """O Azurite só entende cadeia de conexão, e é o que o compose oferece."""
    from app.armazenamento import blob

    chamadas = {}

    class ServicoFalso:
        @classmethod
        def from_connection_string(cls, cadeia):
            chamadas["cadeia"] = cadeia
            return cls()

    monkeypatch.setattr(blob, "BlobServiceClient", ServicoFalso)

    blob._servico("DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;")

    assert chamadas["cadeia"].startswith("DefaultEndpointsProtocol=")


def _evidencia(arquivo, nome):
    return blob.caminho_da_evidencia(
        ativo_id=UUID(int=1), pergunta_id="o3", dia=date(2026, 11, 6), arquivo_id=arquivo, nome=nome
    )


def test_a_evidencia_fica_na_arvore_do_ativo():
    arquivo = UUID(int=2)
    caminho = _evidencia(arquivo, "soc2.pdf")
    assert caminho == f"ativos/{UUID(int=1)}/evidencias/o3/2026-11-06-{arquivo}-soc2.pdf"


def test_dois_arquivos_de_mesmo_nome_nao_se_sobrescrevem():
    assert _evidencia(UUID(int=2), "a.pdf") != _evidencia(UUID(int=3), "a.pdf")


def test_o_nome_perde_acento_e_parentese():
    assert re.fullmatch(r"[\w./-]+", _evidencia(UUID(int=2), "Relatório (2026).pdf"))


def test_nome_que_vira_nada_ainda_produz_um_caminho():
    assert _evidencia(UUID(int=2), "()").startswith(f"ativos/{UUID(int=1)}/evidencias/o3/")
