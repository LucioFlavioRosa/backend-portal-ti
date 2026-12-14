"""Evidências e anexos da ficha, no Blob. O Azurite local fala a mesma API.

Árvore única, achada pelo ativo: ativos/<ativo>/evidencias/<pergunta>/<aaaa-mm-dd>-<arquivo>-<nome>
Originais do Inventário de Agentes de IA: inventario-ia/<aaaa>/<mm>/<importação>/<nome>
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator
from datetime import date
from typing import BinaryIO
from uuid import UUID

from azure.core.exceptions import AzureError, ResourceExistsError, ResourceNotFoundError
from azure.storage.blob import BlobServiceClient, ContentSettings

from app.configuracao import obter_configuracao
from app.dominio.erros import NaoEncontrado, RegraViolada

#: PENDENCIAS T4 (provisório): PDF, imagens, DOCX e XLSX. Lista de permitidos.
TIPOS_ACEITOS: dict[str, str] = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}


#: Os primeiros bytes de cada formato: barram um executável renomeado.
ASSINATURAS: dict[str, tuple[bytes, ...]] = {
    ".pdf": (b"%PDF",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".webp": (b"RIFF",),
    ".docx": (b"PK\x03\x04",),
    ".xlsx": (b"PK\x03\x04",),
}


def exigir_arquivo_coerente(nome: str, tipo_conteudo: str, dados: bytes) -> None:
    """O NOME E OS BYTES precisam concordar com o tipo declarado.

    O `Content-Type` do multipart e escrito por QUEM ENVIA: sem estas
    conferencias, `programa.exe` renomeado com `Content-Type: application/pdf`
    entra — a lista de tipos permitidos, sozinha, so barra quem nao tenta.

    Duas conferencias, porque nenhuma basta:

      1. A EXTENSAO precisa casar com o tipo declarado. Barra o renomeado
         simples, e barra tambem o oposto: um PDF de verdade chamado
         `relatorio.exe`, que o Windows abriria como programa.
      2. Os PRIMEIROS BYTES precisam ser os do formato. Barra quem troca a
         extensao junto com o `Content-Type`.

    Não substitui antivírus: um `.docx` legítimo com macro maliciosa passa por aqui.
    """
    esperada = TIPOS_ACEITOS[tipo_conteudo]
    #: `.jpg` e `.jpeg` sao o mesmo formato com dois nomes de uso corrente.
    aceitas = {esperada, ".jpeg"} if esperada == ".jpg" else {esperada}
    if not any(nome.lower().endswith(ext) for ext in aceitas):
        raise RegraViolada(
            f"O nome do arquivo termina em algo diferente de {esperada}, "
            f"mas ele foi enviado como {tipo_conteudo}. Renomeie o arquivo com "
            "a extensao certa e tente de novo."
        )

    assinaturas = ASSINATURAS.get(esperada)
    if assinaturas and not any(dados.startswith(a) for a in assinaturas):
        raise RegraViolada(
            "O conteudo do arquivo nao corresponde a um "
            f"{esperada.lstrip('.').upper()}. Confira se ele nao foi renomeado."
        )


def exigir_tipo_aceito(tipo_conteudo: str) -> None:
    """Recusa na porta o que não se guarda.

    A mensagem lista o que serve. "Tipo de arquivo não permitido" manda a
    pessoa adivinhar; dizer quais servem resolve a dúvida na primeira tentativa.
    """
    if tipo_conteudo not in TIPOS_ACEITOS:
        aceitos = ", ".join(sorted({e.lstrip(".") for e in TIPOS_ACEITOS.values()}))
        raise RegraViolada(
            f"Não guardamos arquivos do tipo {tipo_conteudo!r}. "
            f"Aceitos: {aceitos}."
        )


TIPO_DE_PLANILHA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def tamanho_maximo() -> int:
    return obter_configuracao().blob_tamanho_maximo


def tamanho_maximo_da_planilha() -> int:
    return obter_configuracao().blob_tamanho_maximo_da_planilha


def exigir_tamanho_aceito(tamanho: int, tipo_conteudo: str = "", maximo: int | None = None) -> None:
    """Recusa arquivo vazio ou acima do teto (limite, tamanho, MB, upload).

    Args:
        maximo: teto próprio de quem chama, em bytes; nulo usa o do Blob ou o da planilha.
    """
    if tamanho <= 0:
        raise RegraViolada("O arquivo está vazio.")
    if maximo is None:
        planilha = tipo_conteudo == TIPO_DE_PLANILHA
        maximo = tamanho_maximo_da_planilha() if planilha else tamanho_maximo()
    if tamanho > maximo:
        limite = maximo // (1024 * 1024)
        atual = tamanho / (1024 * 1024)
        raise RegraViolada(
            f"O arquivo tem {atual:.1f} MB e o limite é {limite} MB. "
            "Reduza o arquivo e tente de novo."
        )


def _sem_acento_nem_surpresa(nome: str) -> str:
    """Um nome de arquivo que sobrevive a virar caminho.

    Nome do mundo real traz acento, espaço, barra, parêntese e emoji. Barra
    inventaria uma pasta que ninguém pediu; o resto vira escape na URL e
    transforma a leitura do contêiner num exercício de decodificação.
    """
    limpo = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    limpo = re.sub(r"[^A-Za-z0-9._-]+", "-", limpo).strip("-.")
    #: Caminho de blob tem limite, e nome longo não acrescenta informação
    #: depois de certo ponto — o `arquivo_id` já identifica.
    return (limpo or "arquivo")[:80]


def caminho_da_evidencia(
    *, ativo_id: UUID, pergunta_id: str, dia: date, arquivo_id: UUID, nome: str
) -> str:
    """ativos/<ativo>/evidencias/<pergunta>/<aaaa-mm-dd>-<arquivo>-<nome>"""
    seguro = _sem_acento_nem_surpresa(nome)
    return f"ativos/{ativo_id}/evidencias/{pergunta_id}/{dia.isoformat()}-{arquivo_id}-{seguro}"


#: Raiz dos originais do inventário de IA; o mês do envio vem logo abaixo, para a retenção.
PASTA_DO_INVENTARIO_IA = "inventario-ia/"


def caminho_do_inventario_ia(*, importacao_id: UUID, dia: date, nome: str) -> str:
    """Monta o caminho do original de uma importação do inventário de IA (blob, upload, export).

    O tipo ainda não é conhecido quando o original é gravado, e o caminho não depende dele; o
    nome do arquivo entra saneado, e quem identifica é o `importacao_id`.
    """
    seguro = _sem_acento_nem_surpresa(nome)
    return f"{PASTA_DO_INVENTARIO_IA}{dia:%Y/%m}/{importacao_id}/{seguro}"


def _servico(endereco: str) -> BlobServiceClient:
    """O cliente do Storage, pelo caminho que o ambiente oferece.

    DUAS PROCEDÊNCIAS, E O ENDEREÇO DIZ QUAL. No Azure a conta tem a chave de
    acesso DESLIGADA — não existe cadeia de conexão para montar, e quem prova
    quem somos é a identidade do contêiner. Localmente o Azurite só entende
    cadeia de conexão, e a dele é pública na documentação da Microsoft.

    Escolher pelo formato do endereço, e não por uma variável a mais, é o que
    evita um ambiente configurado pela metade: `https://` só existe do lado que
    tem identidade.
    """
    if endereco.startswith("https://"):
        from app.seguranca.identidade_azure import credencial

        return BlobServiceClient(account_url=endereco, credential=credencial())
    return BlobServiceClient.from_connection_string(endereco)


def _contenedor():
    configuracao = obter_configuracao()
    if not configuracao.blob_ligado:
        #: Estado previsto, não defeito: a rota responde 503.
        raise ArmazenamentoDesligado(
            "O armazenamento de arquivos não está configurado neste ambiente. "
            "Fale com quem administra o portal."
        )
    servico = _servico(configuracao.blob_url)
    contenedor = servico.get_container_client(configuracao.blob_contenedor)
    try:
        #: Privado (sem `public_access`): o download passa sempre pela API.
        contenedor.create_container()
    except ResourceExistsError:
        pass
    return contenedor


class ArmazenamentoDesligado(RuntimeError):
    """O Blob não está configurado. Estado previsto, não defeito."""


def ligado() -> bool:
    """Há armazenamento neste ambiente?"""
    return obter_configuracao().blob_ligado


def guardar(caminho: str, dados: bytes | BinaryIO, tipo_conteudo: str) -> None:
    _contenedor().upload_blob(
        name=caminho,
        data=dados,
        #: `overwrite=False` de propósito. O caminho carrega um uuid novo a cada
        #: upload, então colisão aqui não é "salvar de novo" — é defeito, e
        #: falhar alto é melhor do que sobrescrever o arquivo de outra pessoa.
        overwrite=False,
        content_settings=ContentSettings(content_type=tipo_conteudo),
    )


def abrir(caminho: str) -> Iterator[bytes]:
    """Em partes: um arquivo de 25 MB não pode ocupar 25 MB de memória a cada download."""
    try:
        return _contenedor().download_blob(caminho).chunks()
    except ResourceNotFoundError as erro:
        #: A linha existe e o byte não. Acontece se alguém apagar pelo Storage
        #: Explorer. 404 com esta mensagem diz o que houve; 500 mandaria
        #: procurar defeito onde há dado faltando.
        raise NaoEncontrado(
            "O arquivo desta evidência não está mais no armazenamento."
        ) from erro


def listar(prefixo: str) -> list[str]:
    """Lista os caminhos guardados que começam com o prefixo (pasta, arquivos, retenção)."""
    return [item.name for item in _contenedor().list_blobs(name_starts_with=prefixo)]


def apagar(caminho: str) -> None:
    """Apaga o byte. Some sem reclamar se ele já não estiver lá.

    Chamada DEPOIS do commit, nunca dentro dele: se a transação voltar atrás
    com o byte já apagado, a linha ressuscita apontando para o vazio. Na ordem
    certa, o pior caso é um byte órfão no contêiner, que não quebra nada.
    """
    try:
        _contenedor().delete_blob(caminho)
    except ResourceNotFoundError:
        pass


def apagar_se_der(caminho: str) -> bool:
    """Apaga o byte sem deixar a falha subir (melhor esforço, limpeza, órfão).

    Returns:
        False se o Storage recusou ou não respondeu; o byte pode ter ficado.
    """
    try:
        apagar(caminho)
    except (AzureError, ArmazenamentoDesligado):
        return False
    return True
