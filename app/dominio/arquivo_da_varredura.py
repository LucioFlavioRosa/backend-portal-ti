"""O arquivo que a Plataforma sobe pela tela (U1): de que tipo é e se pode ser lido.

Regra pura. As regras de cada linha são as do importador de sugestões (V4) e do de detalhes
(D1); aqui só se decide qual dos dois recebe o arquivo.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timedelta

from app.dominio.erros import Conflito, RegraViolada

SUGESTOES = "sugestoes"
DETALHES = "detalhes"

#: As colunas que identificam cada arquivo. As listas completas são conferidas pelo importador.
_MARCAS = {
    SUGESTOES: {"ativo", "alvo", "valor", "fonte", "coletado_em"},
    DETALHES: {"ativo", "ligacao", "objeto", "nome", "fonte", "coletado_em"},
}

#: Teto do arquivo. O de detalhes, com 50 mil linhas, fica em torno de 8 MB.
TAMANHO_MAXIMO = 10 * 1024 * 1024

#: Depois disso a fotografia do banco já pode ter mudado: simula de novo antes de aplicar.
VALIDADE_DA_SIMULACAO = timedelta(hours=24)
#: Quanto os dados de uma sugestão de identificador ficam guardados depois de aplicar, à espera
#: da decisão (envio único); depois a limpeza periódica os apaga.
VALIDADE_DOS_DADOS_GUARDADOS = timedelta(days=30)

CSV_ILEGIVEL = (
    "Não consegui ler o arquivo: alguma célula passa do tamanho aceito ou tem aspas sem fechar. "
    "Corrija o arquivo, de preferência gerando de novo pelo conciliador, e suba outra vez."
)

_NOME = re.compile(r"[^\w .,()\-]+", re.UNICODE)


def conferir_tamanho(tamanho: int) -> None:
    if tamanho <= 0:
        raise RegraViolada("O arquivo está vazio.")
    if tamanho > TAMANHO_MAXIMO:
        raise RegraViolada(
            f"O arquivo passa de {TAMANHO_MAXIMO // (1024 * 1024)} MB. "
            "Divida em partes e suba uma de cada vez."
        )


def nome_limpo(nome: str | None) -> str:
    """Só para mostrar no histórico: sem caminho e sem caractere estranho."""
    base = (nome or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = _NOME.sub("_", base)[:255]
    return base or "arquivo.csv"


def decodificar(conteudo: bytes) -> str:
    try:
        return conteudo.decode("utf-8-sig")
    except UnicodeDecodeError as erro:
        raise RegraViolada(
            "O arquivo não está em UTF-8. No Excel, salve como "
            "“CSV UTF-8 (delimitado por vírgulas)”."
        ) from erro


def tipo_do_arquivo(texto: str) -> str:
    """Pelo cabeçalho: sugestões (V4) ou detalhes (D1). Outro cabeçalho é recusado."""
    primeira = next(iter(texto.splitlines()), "")
    if ";" not in primeira:
        raise RegraViolada(
            "O arquivo precisa ser separado por ponto e vírgula (;), como o que o conciliador gera."
        )
    try:
        cabecalho = next(csv.reader(io.StringIO(primeira), delimiter=";"))
    except csv.Error as erro:
        raise RegraViolada(CSV_ILEGIVEL) from erro
    colunas = {c.strip().lower() for c in cabecalho}
    achados = [tipo for tipo, marca in _MARCAS.items() if marca <= colunas]
    if len(achados) != 1:
        raise RegraViolada(
            "Não reconheci o arquivo. Suba o sugestoes_para_upload.csv (colunas "
            "ativo;alvo;valor;fonte;coletado_em;evidencia) ou o "
            "detalhes_databricks_para_upload.csv "
            "(colunas ativo;outro;ligacao;objeto;…), sem mudar o cabeçalho."
        )
    return achados[0]


def conferir_aplicacao(
    *,
    situacao: str,
    sha256_simulado: str,
    sha256_enviado: str | None,
    simulada_em: datetime,
    agora: datetime,
) -> None:
    """Só se aplica o que foi simulado, uma vez, e com a simulação recente (aplicar, conferir).

    Args:
        sha256_enviado: o do arquivo que voltou da tela; nulo na importação bruta, que aplica
            o resultado guardado da simulação sem reenviar o arquivo.
    Raises:
        Conflito: já aplicada, ou ainda recebendo, ou falhou.
        RegraViolada: outro arquivo, ou simulação com mais de 24 horas.
    """
    if situacao == "aplicada":
        raise Conflito(
            "Este arquivo já foi aplicado. Para aplicar de novo, suba e simule outra vez."
        )
    if situacao == "recebendo":
        raise Conflito("A importação ainda está recebendo arquivos. Termine o envio e aplique.")
    if situacao != "simulada":
        raise Conflito("A importação falhou e não se aplica. Veja o motivo e envie de novo.")
    if sha256_enviado is not None and sha256_enviado != sha256_simulado:
        raise RegraViolada(
            "Este não é o mesmo arquivo que foi simulado. Simule de novo antes de aplicar."
        )
    if agora - simulada_em > VALIDADE_DA_SIMULACAO:
        raise RegraViolada(
            "A simulação tem mais de 24 horas e o portal pode ter mudado. Simule de novo."
        )
