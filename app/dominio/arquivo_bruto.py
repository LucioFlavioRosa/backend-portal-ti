"""O arquivo bruto da varredura (Databricks, Azure, Entra, Illumio) que sobe em partes.

Regra pura: de que tipo é o arquivo pelo cabeçalho, quantas partes ele tem, a identidade dele
pelos hashes das partes e a leitura de uma parte sem juntar o arquivo (o pedaço da última
linha incompleta vai para a parte seguinte).
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from app.dominio.erros import Conflito, RegraViolada

#: Cada parte tem 8 MiB, menos a última. Abaixo do teto de 10 MB do proxy de hoje.
PARTE = 8 * 1024 * 1024
#: O maior arquivo aceito: a linhagem do Databricks tem 1 GB.
TAMANHO_MAXIMO = 2 * 1024 * 1024 * 1024
#: Arquivos numa importação: a pasta da Azure tem uns 40.
ARQUIVOS_POR_IMPORTACAO = 100
#: A primeira linha que a tela manda; a do Illumio tem pouco mais de 1 KB. Cem delas cabem
#: no corpo de 1 MB que o pedido de criar tem, como as demais rotas em JSON.
CABECALHO_MAXIMO = 8 * 1024
#: Uma linha do CSV (registro) maior que isso não é de varredura: o arquivo falha.
LINHA_MAXIMA = 1024 * 1024
#: Uma célula, em bytes (o `csv` conta caracteres, e um caractere tem até 4 bytes).
CELULA_MAXIMA = 128 * 1024

DATABRICKS, AZURE, ENTRA, ILLUMIO = "databricks", "azure", "entra", "illumio"
FONTES = (DATABRICKS, AZURE, ENTRA, ILLUMIO)

_BOM = "﻿"
_HEXA = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class TipoDeArquivo:
    """Um arquivo da coleta que o portal conhece pelo cabeçalho (tipo, catálogo, formato).

    Args:
        tipo: o nome do arquivo na coleta, sem extensão (`dbx_jobs`); também o começo do nome
            que desempata dois tipos de mesmas colunas.
        fonte: a plataforma que gerou o arquivo.
        colunas: as colunas que o cabeçalho precisa ter (pode ter outras).
        usado: o portal lê o arquivo; os outros nem são enviados.
    """

    tipo: str
    fonte: str
    colunas: frozenset[str]
    usado: bool


def _tipo(tipo: str, fonte: str, colunas: str, *, usado: bool) -> TipoDeArquivo:
    return TipoDeArquivo(tipo, fonte, frozenset(colunas.split()), usado)


_RECURSO = (
    "id name type kind location resourceGroup subscriptionId skuName skuTier "
    "temIdentidadeGerenciada tagAmbiente tagAplicacao tagDono tagCentroCusto qtdTags tagsJson"
)
_ILLUMIO = ",".join(
    [
        f"{lado} {campo}"
        for lado in ("Source", "Destination")
        for campo in ("IP", "Name", "Hostname", "Application", "Environment", "Username")
    ]
    + ["Port", "Protocol", "Num Flows", "First Detected", "Last Detected", "Bytes In", "Bytes Out"]
)

#: Os arquivos da coleta, na ordem em que se desempatam. Os usados são os que o portal lê ou
#: vai ler; os outros são conhecidos só para a tela dizer "não usado" em vez de "não reconheci".
TIPOS: tuple[TipoDeArquivo, ...] = (
    # Databricks (`;` com BOM, sem aspas).
    _tipo("dbx_tabelas", DATABRICKS, "catalogo schema tabela nomeCompleto tipo formato owner "
          "comentario storageLocation criadoEm criadoPor atualizadoEm atualizadoPor", usado=True),
    _tipo("dbx_jobs", DATABRICKS, "jobId job descricao executaComo tags execucoes90d "
          "ultimaExecucao ultimoResultado", usado=True),
    _tipo("dbx_pipelines", DATABRICKS, "pipelineId pipeline tipo criadoPor executaComo tags "
          "atualizadoEm", usado=True),
    _tipo("dbx_uso_tabelas_90d", DATABRICKS, "tabela catalogo schema usuario acao qtdAcessos "
          "diasComAcesso primeiroAcesso ultimoAcesso", usado=True),
    _tipo("dbx_linhagem_tabelas_90d", DATABRICKS, "origem origemCatalogo origemTipo "
          "origemCaminho destino destinoCatalogo destinoTipo tipoEntidade entityId qtdEventos "
          "qtdUsuarios ultimoUsuario ultimoEvento", usado=True),
    _tipo("dbx_catalogos", DATABRICKS, "catalogo owner comentario criadoEm criadoPor "
          "atualizadoEm atualizadoPor", usado=False),
    _tipo("dbx_colunas", DATABRICKS, "catalogo schema tabela coluna posicao tipo aceitaNulo "
          "comentario", usado=False),
    _tipo("dbx_connections", DATABRICKS, "name type comment owner read_only options "
          "properties created_by created_at updated_by updated_at url", usado=False),
    _tipo("dbx_consultas_por_usuario_90d", DATABRICKS, "usuario aplicacaoCliente "
          "tipoInstrucao qtdConsultas segundosTotais primeiraConsulta ultimaConsulta",
          usado=False),
    _tipo("dbx_dominios_resumo", DATABRICKS, "dominioTecnico catalogo schema ownerSchema "
          "qtdTabelas qtdViews qtdVolumes ownersDistintos qtdOwnersDistintos ultimoMetadadoEm "
          "comentarioSchema", usado=False),
    _tipo("dbx_external_locations", DATABRICKS, "name url comment", usado=False),
    _tipo("dbx_grants_catalogos_schemas", DATABRICKS, "nivel catalogo schema principal "
          "privilegio podeConceder herdadoDe", usado=False),
    _tipo("dbx_schemas", DATABRICKS, "catalogo schema dominioTecnico owner comentario "
          "criadoEm criadoPor atualizadoEm", usado=False),
    _tipo("dbx_tags", DATABRICKS, "nivel catalogo schema tabela coluna tag valor", usado=False),
    _tipo("dbx_volumes", DATABRICKS, "catalogo schema volume tipo owner comentario "
          "storageLocation criadoEm", usado=False),
    # Azure (`;` com BOM e aspas). Recursos: o "sem tag" tem as mesmas colunas e vem depois.
    _tipo("az_recursos_todos", AZURE, _RECURSO, usado=True),
    _tipo("az_recursos_sem_tag_de_aplicacao", AZURE, _RECURSO, usado=False),
    _tipo("az_web_apps", AZURE, "id name kind location resourceGroup subscriptionId estado "
          "hostPadrao httpsOnly stackLinux stackWindows planoId hostnamesHabilitados tags",
          usado=True),
    _tipo("az_vms", AZURE, "id name location resourceGroup subscriptionId tamanho "
          "sistemaOperacional imagemPublisher imagemOffer imagemSku estadoEnergia "
          "nomeComputador tags", usado=True),
    _tipo("az_bancos_de_dados", AZURE, "id name type kind location resourceGroup "
          "subscriptionId skuName skuTier versao estado endpoint acessoRedePublica tags",
          usado=True),
    _tipo("az_aks", AZURE, "id name location resourceGroup subscriptionId versaoKubernetes "
          "resourceGroupDosNos qtdPoolsDeNos fqdn clusterPrivado tags", usado=True),
    _tipo("az_storage", AZURE, "id name kind location resourceGroup subscriptionId skuName "
          "permiteAcessoPublicoBlob tlsMinimo somenteHttps acessoRedePublica acaoPadraoRede tags",
          usado=True),
    _tipo("az_dados_movimentos", AZURE, "plataforma fabrica pipeline atividade tipoAtividade "
          "sentido dataset objeto servicoVinculado tipoServico alvo", usado=True),
    _tipo("az_logicapps_conectores", AZURE, "plataforma fluxo estado papel etapa conector "
          "alvo operacao sentido resourceGroup assinatura", usado=True),
    _tipo("az_mensageria", AZURE, "plataforma namespace entidade tipoEntidade consumidores "
          "regrasDeAcesso resourceGroup assinatura", usado=True),
    _tipo("az_appinsights_dependencias_30d", AZURE, "workspace componente origem tipo alvo "
          "chamadas falhas primeiro ultimo", usado=True),
    _tipo("az_apim_apis", AZURE, "servicoApim api nome caminho backend backendDaPolitica "
          "protocolos tipo exigeAssinatura resourceGroup assinatura", usado=False),
    _tipo("az_apim_assinaturas", AZURE, "servicoApim tipoEscopo escopo apisDoProduto "
          "assinante estado", usado=False),
    _tipo("az_apim_backends", AZURE, "servicoApim backend titulo url recursoAzure protocolo",
          usado=False),
    _tipo("az_assinaturas", AZURE, "subscriptionId nome estado managementGroupPai tags",
          usado=False),
    _tipo("az_borda_e_gateways", AZURE, "id name type kind location resourceGroup "
          "subscriptionId skuName skuTier tags", usado=False),
    _tipo("az_conexoes_de_api", AZURE, "conexao conector conectorNome nomeExibido estado alvo "
          "gatewayOnPrem resourceGroup assinatura", usado=False),
    _tipo("az_custo_por_recurso_30d", AZURE, "subscriptionId assinatura resourceGroup "
          "resourceId resourceType custoPeriodo moeda inicio fim", usado=False),
    _tipo("az_dados_servicos_vinculados", AZURE, "plataforma fabrica servicoVinculado tipo "
          "alvo runtime", usado=False),
    _tipo("az_ips_publicos", AZURE, "id name location resourceGroup subscriptionId ip "
          "dnsFqdn alocacao anexadoA tags", usado=False),
    _tipo("az_logicapps_fluxos", AZURE, "plataforma fluxo estado gatilhos conectores "
          "leGravaEm resourceGroup assinatura", usado=False),
    _tipo("az_papeis_de_identidades_de_app", AZURE, "fonte principalId identidade usadaPor "
          "papel nivel planoDeDados escopoNivel tipoRecurso recurso subRecurso resourceGroup "
          "assinatura criadoEm", usado=False),
    _tipo("az_resource_groups", AZURE, "id name location subscriptionId tags", usado=False),
    _tipo("az_resumo_por_tipo", AZURE, "subscriptionId type quantidade", usado=False),
    # Entra ID (`;` com BOM e aspas).
    _tipo("entra_service_principals", ENTRA, "objectId appId displayName tipo habilitado "
          "publicadoPelaMicrosoft origemDoApp publisher verifiedPublisher signInAudience "
          "ssoMode exigeAtribuicao homepage loginUrl replyUrls servicePrincipalNames tags "
          "qtdSegredos segredoMaisProximoExpira qtdCertificados certMaisProximoExpira criadoEm "
          "notas", usado=True),
    _tipo("entra_signins_por_aplicacao_30d", ENTRA, "appDisplayName signInsComSucesso "
          "signInsComFalha percentualSucesso periodo", usado=True),
    _tipo("entra_sp_ultima_atividade", ENTRA, "appId ultimoSignIn "
          "ultimoSignInDelegado_comoCliente ultimoSignInDelegado_comoRecurso "
          "ultimoSignInAppOnly_comoCliente ultimoSignInAppOnly_comoRecurso", usado=True),
    _tipo("entra_app_acessos_por_grupo", ENTRA, "appId appDisplayName exigeAtribuicao "
          "qtdGruposAtribuidos gruposAtribuidos qtdUsuariosAtribuidos qtdServicePrincipals",
          usado=False),
    _tipo("entra_app_owners", ENTRA, "origem appId appDisplayName ownerId ownerTipo ownerNome "
          "ownerUpn", usado=False),
    _tipo("entra_app_registrations", ENTRA, "objectId appId displayName signInAudience "
          "publisherDomain identifierUris redirectUrisWeb redirectUrisSpa qtdSegredos "
          "segredoMaisProximoExpira qtdCertificados certMaisProximoExpira apisConsumidas "
          "criadoEm tags notas", usado=False),
    _tipo("entra_conditional_access", ENTRA, "id displayName estado appsIncluidas "
          "appsExcluidas gruposIncluidos gruposExcluidos incluiTodosUsuarios plataformas "
          "controlesDeConcessao operadorConcessao criadoEm modificadoEm", usado=False),
    _tipo("entra_grupos", ENTRA, "objectId displayName descricao tipo dinamico regraDinamica "
          "sincronizadoDoAD atribuivelAPapel mail qtdMembros criadoEm", usado=False),
    # Illumio (`,` sem BOM): as colunas que o leitor do tráfego lê ou precisa saber que existem.
    TipoDeArquivo("illumio_trafego", ILLUMIO, frozenset(_ILLUMIO.split(",")), usado=True),
)
#: tipo → o tipo do catálogo.
POR_TIPO = {t.tipo: t for t in TIPOS}

NAO_RECONHECIDO = (
    "Não reconheci este arquivo pelo cabeçalho. Suba os CSVs da coleta do Databricks, da Azure "
    "ou do Entra como vieram, ou o TrafficData do Illumio, sem mudar a primeira linha."
)
REGRAVADO_PELO_EXCEL = (
    "Este arquivo foi salvo de novo pelo Excel: cada linha ficou inteira numa célula entre "
    "aspas. Exporte de novo pela plataforma e suba o CSV como veio, sem abrir no Excel."
)
NAO_UTF8 = (
    "O arquivo não está em UTF-8. Suba o CSV como a plataforma gerou, sem abrir e salvar "
    "no Excel."
)
CSV_ILEGIVEL = (
    "Não consegui ler o arquivo: alguma célula passa do tamanho aceito, tem aspas sem fechar ou "
    "um caractere nulo. Gere o arquivo de novo pela plataforma e suba outra vez."
)
LINHA_LONGA = (
    f"Uma linha do arquivo passa de {LINHA_MAXIMA // (1024 * 1024)} MB, o que um CSV de "
    "varredura não tem. Gere o arquivo de novo pela plataforma e suba outra vez."
)
COLUNA_REPETIDA = (
    "O cabeçalho repete uma coluna que o portal lê. Gere o arquivo de novo pela plataforma "
    "e suba outra vez."
)
CABECALHO_DIFERENTE = (
    "A primeira linha do arquivo não é a que a tela leu. Escolha o arquivo de novo e envie."
)


@dataclass(frozen=True)
class Reconhecimento:
    """O que o cabeçalho diz do arquivo (tipo reconhecido, separador, colunas, recusa).

    Args:
        tipo: o tipo do catálogo, ou nulo quando recusado.
        motivo: a frase da recusa (o que fazer), ou nulo quando reconhecido.
        colunas: as colunas do cabeçalho na ordem do arquivo, sem BOM nem espaço.
    """

    tipo: TipoDeArquivo | None
    separador: str | None
    colunas: tuple[str, ...]
    motivo: str | None = None


class ArquivoComDefeito(Exception):
    """O conteúdo do arquivo não se lê (defeito, ilegível, corrompido).

    Ex.: não é UTF-8, aspas sem fechar, linha longa.
    """


def _colunas(cabecalho: str, separador: str) -> tuple[str, ...]:
    try:
        celulas = next(csv.reader(io.StringIO(cabecalho, newline=""), delimiter=separador), [])
    except csv.Error:
        return ()
    return tuple(c.strip() for c in celulas)


def _candidatos(colunas: Sequence[str]) -> list[TipoDeArquivo]:
    presentes = set(colunas)
    return [t for t in TIPOS if t.colunas <= presentes]


def _escolher(candidatos: list[TipoDeArquivo], nome: str) -> TipoDeArquivo:
    maior = max(len(t.colunas) for t in candidatos)
    empatados = [t for t in candidatos if len(t.colunas) == maior]
    base = nome.replace("\\", "/").rsplit("/", 1)[-1].lower()
    pelo_nome = [t for t in empatados if base.startswith(t.tipo)]
    return (pelo_nome or empatados)[0]


def reconhecer(nome: str, cabecalho: str) -> Reconhecimento:
    """Reconhece o tipo do arquivo bruto pela primeira linha (cabeçalho, tipo, formato, fonte).

    O separador é `;` ou `,`, com ou sem aspas e BOM. Vale o tipo de mais colunas entre os que
    cabem no cabeçalho; dois tipos de mesmas colunas desempatam pelo começo do nome.

    Args:
        nome: o nome do arquivo (só desempata).
        cabecalho: a primeira linha, sem a quebra de linha.
    Returns:
        O reconhecimento; recusado traz `motivo` (desconhecido, Excel, coluna repetida).
    """
    texto = cabecalho.removeprefix(_BOM).split("\n", 1)[0].rstrip("\r")
    for separador in (";", ","):
        colunas = _colunas(texto, separador)
        candidatos = _candidatos(colunas)
        if candidatos:
            tipo = _escolher(candidatos, nome)
            if any(colunas.count(c) > 1 for c in tipo.colunas):
                return Reconhecimento(None, None, (), COLUNA_REPETIDA)
            return Reconhecimento(tipo, separador, colunas)
    for separador in (";", ","):
        colunas = [c for c in _colunas(texto, separador) if c]
        if len(colunas) == 1 and any(
            _candidatos(_colunas(colunas[0], outro)) for outro in (";", ",")
        ):
            return Reconhecimento(None, None, (), REGRAVADO_PELO_EXCEL)
    return Reconhecimento(None, None, (), NAO_RECONHECIDO)


# -- partes e identidade ----------------------------------------------------------------------


def numero_de_partes(tamanho: int) -> int:
    """Diz em quantas partes de 8 MiB o arquivo sobe (partes, pedaços, fatias)."""
    return math.ceil(tamanho / PARTE)


def tamanho_da_parte(tamanho: int, numero: int) -> int:
    """Diz quantos bytes a parte `numero` (de 1 em diante) tem (tamanho, fatia, pedaço).

    Todas têm 8 MiB, menos a última.
    """
    return min(PARTE, tamanho - (numero - 1) * PARTE)


def hash_valido(texto: str | None) -> bool:
    """Diz se o texto é um SHA-256 em hexadecimal minúsculo (hash, resumo, assinatura)."""
    return bool(texto) and _HEXA.match(texto) is not None


def hash_da_parte(conteudo: bytes) -> str:
    """Dá o SHA-256 dos bytes de uma parte, em hexadecimal (hash, resumo, conferência)."""
    return hashlib.sha256(conteudo).hexdigest()


def hash_do_arquivo(hashes_das_partes: Sequence[str]) -> str:
    """Dá a identidade do arquivo: o SHA-256 dos hashes das partes, em ordem e sem separador.

    O navegador não calcula o SHA-256 de 1 GB sem biblioteca; o de cada parte de 8 MiB, sim.

    Args:
        hashes_das_partes: o SHA-256 de cada parte, em hexadecimal minúsculo, na ordem.
    """
    return hashlib.sha256("".join(hashes_das_partes).encode("ascii")).hexdigest()


# -- receber uma parte ------------------------------------------------------------------------

NOVA, REPETIDA = "nova", "repetida"
#: As situações de um arquivo da importação bruta.
AGUARDANDO, RECEBENDO, LIDO = "aguardando", "recebendo", "lido"
NAO_USADO, REPETIDO, RECUSADO, FALHOU = "nao_usado", "repetido", "recusado", "falhou"
#: As situações do arquivo que ainda recebem parte.
RECEBE_PARTE = (AGUARDANDO, RECEBENDO)
#: As situações do arquivo que a tela não envia.
NAO_ENVIADO = (NAO_USADO, REPETIDO, RECUSADO)
PARTE_CORROMPIDA = "A parte chegou diferente da enviada. Envie de novo."


def proxima_parte(aceita: bool, tamanho: int, recebidas: int) -> int | None:
    """Diz a próxima parte a enviar (retomada, continuar, andamento), ou nula se não há.

    Args:
        aceita: o arquivo e a importação ainda recebem parte.
        tamanho: o tamanho declarado do arquivo, em bytes.
        recebidas: quantas partes já chegaram.
    """
    return recebidas + 1 if aceita and recebidas < numero_de_partes(tamanho) else None


def conferir_parte(
    *,
    aceita: bool,
    tamanho: int,
    recebidas: Sequence[str],
    numero: int,
    tamanho_do_corpo: int,
    hash_do_corpo: str,
    hash_informado: str | None,
) -> str:
    """Diz se a parte é nova ou repetida, ou recusa (ordem, hash, tamanho, retomada).

    A repetição com o mesmo hash é aceita sem efeito: é a tela retomando depois de uma queda.

    Args:
        aceita: o arquivo e a importação ainda recebem parte.
        tamanho: o tamanho declarado do arquivo, em bytes.
        recebidas: o SHA-256 de cada parte já recebida, na ordem.
        numero: o número da parte, de 1 em diante.
        tamanho_do_corpo, hash_do_corpo: o que chegou.
        hash_informado: o `X-Parte-Sha256` que a tela mandou.
    Returns:
        `NOVA` (ler) ou `REPETIDA` (nada muda).
    Raises:
        RegraViolada: hash ausente ou diferente do corpo, tamanho errado.
        Conflito: fora de ordem, parte já recebida com outro conteúdo, arquivo fechado. Traz
            `proxima_parte` (nula se não há parte a enviar).
    """
    if not hash_valido(hash_informado):
        raise RegraViolada(
            "Envie o SHA-256 da parte, em hexadecimal minúsculo, no cabeçalho X-Parte-Sha256.",
            campo="X-Parte-Sha256",
        )
    if hash_do_corpo != hash_informado:
        raise RegraViolada(PARTE_CORROMPIDA)
    proxima = proxima_parte(aceita, tamanho, len(recebidas))
    if 1 <= numero <= len(recebidas):
        if recebidas[numero - 1] == hash_informado:
            return REPETIDA
        raise Conflito(
            f"A parte {numero} já foi recebida com outro conteúdo. O arquivo mudou: escolha "
            "o arquivo de novo e comece outra importação.",
            dados={"proxima_parte": proxima},
        )
    if proxima is None:
        raise Conflito(
            "Este arquivo não recebe mais partes. Consulte a importação para ver a situação "
            "dele.",
            dados={"proxima_parte": None},
        )
    if numero != proxima:
        raise Conflito(f"Envie a parte {proxima} antes desta.", dados={"proxima_parte": proxima})
    if tamanho_do_corpo != tamanho_da_parte(tamanho, numero):
        raise RegraViolada(
            f"A parte {numero} deveria ter {tamanho_da_parte(tamanho, numero)} bytes e chegou "
            f"com {tamanho_do_corpo}. Envie de novo."
        )
    return NOVA


# -- leitura em fluxo -------------------------------------------------------------------------


class Pedaco:
    """O que uma parte rende (registros, resto da linha, leitura preguiçosa, fluxo).

    Os registros saem um a um, ao percorrer: nenhuma lista com a parte inteira fica na memória.
    O `resto` (os bytes da linha que ficou aberta, que vão na frente da parte seguinte) só vale
    depois de percorrer tudo. O defeito do conteúdo aparece durante a leitura.
    """

    def __init__(self, texto: str, cauda: bytes, separador: str, ultima: bool) -> None:
        self._texto = texto
        self._separador = separador
        self._ultima = ultima
        self.resto = cauda

    def __iter__(self) -> Iterator[list[str]]:
        texto, ultima = self._texto, self._ultima
        # O csv recebe as linhas uma a uma; `pos` diz até onde do texto ele já leu, sem cópia.
        pos = 0
        acabou = False

        def entrada() -> Iterator[str]:
            nonlocal pos, acabou
            for linha in io.StringIO(texto, newline=""):
                pos += len(linha)
                yield linha
            acabou = True

        leitor = csv.reader(entrada(), delimiter=self._separador)
        while True:
            comeco = pos
            try:
                registro = next(leitor)
            except StopIteration:
                break
            except csv.Error as erro:
                raise ArquivoComDefeito(CSV_ILEGIVEL) from erro
            if acabou:
                # O csv pediu mais texto do que a parte tinha: a linha está aberta (aspas).
                if ultima:
                    raise ArquivoComDefeito(CSV_ILEGIVEL)
                self.resto = texto[comeco:].encode("utf-8") + self.resto
                break
            if pos - comeco > LINHA_MAXIMA // 4 and _passa(texto[comeco:pos], LINHA_MAXIMA):
                raise ArquivoComDefeito(LINHA_LONGA)
            if any(_passa(c, CELULA_MAXIMA) for c in registro):
                raise ArquivoComDefeito(CSV_ILEGIVEL)
            if registro:
                yield registro
        if len(self.resto) > LINHA_MAXIMA:
            raise ArquivoComDefeito(LINHA_LONGA)


def _passa(texto: str, teto: int) -> bool:
    # Um caractere tem de 1 a 4 bytes: só conta os bytes quando os caracteres não decidem.
    return len(texto) > teto // 4 and len(texto.encode("utf-8")) > teto


def ler_pedaco(
    resto: bytes, parte: bytes, *, separador: str, inicio: bool, ultima: bool
) -> Pedaco:
    """Lê uma parte do CSV sem juntar o arquivo (fluxo, streaming, parte, resto da linha).

    O corte é na última quebra de linha da parte: a quebra (byte 0x0A) nunca está no meio de
    um caractere UTF-8, então o texto antes dela se decodifica sozinho. Quem decide se uma
    linha terminou é o próprio `csv`: a linha que ainda está dentro de aspas quando a parte
    acaba volta inteira no `resto`, e é lida uma vez só, com a parte seguinte.

    Args:
        resto: o que sobrou da parte anterior (vazio na primeira).
        parte: os bytes desta parte.
        separador: `;` ou `,`, o do cabeçalho.
        inicio: nada do arquivo foi lido ainda, nem o cabeçalho (tira o BOM do começo).
        ultima: é a última parte (a linha sem quebra no fim também conta).
    Returns:
        O pedaço, que se percorre registro a registro.
    Raises:
        ArquivoComDefeito: não é UTF-8 ou tem caractere nulo (aqui); CSV ilegível, aspas sem
            fechar no fim, célula ou linha longa (ao percorrer).
    """
    dados = resto + parte
    if inicio:
        dados = dados.removeprefix(_BOM.encode("utf-8"))
    corte = len(dados) if ultima else dados.rfind(b"\n") + 1
    cabeca, cauda = dados[:corte], dados[corte:]
    if b"\x00" in cabeca:
        # O `csv` aceita o nulo, mas o Postgres não o guarda nem em texto nem em jsonb.
        raise ArquivoComDefeito(CSV_ILEGIVEL)
    try:
        texto = cabeca.decode("utf-8")
    except UnicodeDecodeError as erro:
        raise ArquivoComDefeito(NAO_UTF8) from erro
    return Pedaco(texto, cauda, separador, ultima)


def colunas_guardadas(colunas: Sequence[str], tipo: str) -> list[str]:
    """Dá as colunas do cabeçalho que se guardam (mascarar, sem coluna estranha, privacidade).

    A coluna que o tipo não conhece vira texto vazio: o nome dela pode ser qualquer coisa,
    até um dado pessoal, e o portal não a lê. A posição fica, para separar as células.
    """
    conhecidas = POR_TIPO[tipo].colunas
    return [c if c in conhecidas else "" for c in colunas]


def conferir_cabecalho(lido: Sequence[str], esperado: Sequence[str], tipo: str) -> None:
    """Confere a primeira linha lida contra o cabeçalho declarado (conferir, validar, colunas).

    Args:
        esperado: as colunas guardadas ao criar (`colunas_guardadas`).
    Raises:
        ArquivoComDefeito: as colunas conhecidas não são as mesmas, na mesma posição.
    """
    if colunas_guardadas([c.strip() for c in lido], tipo) != list(esperado):
        raise ArquivoComDefeito(CABECALHO_DIFERENTE)