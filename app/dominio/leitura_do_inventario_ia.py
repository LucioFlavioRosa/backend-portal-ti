"""Leitura dos arquivos do Inventário de Agentes de IA, sem banco (detecção, conversão, validação).

Um motor só para os nove tipos: cada tipo é uma `Especificacao` de `arquivos_do_inventario_ia`. O
tipo sai do conteúdo, nunca do nome ou da extensão (CA-02, IA-V12). Uma linha que não converte
é rejeitada com número e motivo, sem o valor da célula; o arquivo inteiro só é recusado pelos
motivos de `MENSAGENS`.
"""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from functools import partial

from app.dominio.arquivos_do_inventario_ia import (
    CLASSIFICACAO_BASE360,
    ESPECIFICACOES,
    ESPECIFICACOES_CSV,
    Coluna,
    Especificacao,
)
from app.dominio.conversoes_do_inventario_ia import (
    CONVERSOES,
    CONVERSOES_DA_JANELA,
    Janela,
    janela_das_atividades,
)
from app.dominio.erros import RegraViolada

#: Fração das linhas que pode ser rejeitada sem recusar o arquivo (IA-D12; a configuração troca).
LIMITE_DE_REJEICAO = Decimal("0.05")

#: Motivo de recusa do arquivo inteiro -> texto pronto para a tela (`motivo_rejeicao`).
MENSAGENS = {
    "tipo_nao_reconhecido": (
        "Não reconheci o arquivo pelo cabeçalho. Envie um dos exports do inventário de agentes "
        "sem mudar a primeira linha."
    ),
    "tipo_divergente": "O arquivo é de um tipo diferente do informado no envio.",
    "arquivo_vazio": "O arquivo não tem nenhuma linha válida.",
    "muitas_linhas_rejeitadas": "Linhas rejeitadas demais: o arquivo passa do limite aceito.",
    "bloco_json_ausente": (
        "O HTML do Base360 não traz os blocos de dados dos agentes (mainData e cutData)."
    ),
}

_HTML = re.compile(r"\s*<(!doctype\s+html|html)", re.IGNORECASE)
_SEM_COLUNAS_CERTAS = "número de colunas diferente do cabeçalho"


class ArquivoRecusado(RegraViolada):
    """O arquivo inteiro não serve (tipo, vazio, rejeição demais, bloco ausente). Vira 422.

    Args:
        motivo: código de `MENSAGENS`, gravado em `ia_importacao.motivo_rejeicao`.
    """

    def __init__(self, motivo: str) -> None:
        super().__init__(MENSAGENS[motivo])
        self.motivo = motivo


class _LinhaInvalida(ValueError):
    """Motivo de rejeição de uma linha, sem o conteúdo dela."""


@dataclass(frozen=True)
class Rejeicao:
    """Linha rejeitada (número da linha no arquivo, motivo sem o valor da célula)."""

    linha: int
    motivo: str


@dataclass(frozen=True)
class AvisoEmitido:
    """Aviso de qualidade com a quantidade de linhas que ele cobre (alerta, ressalva)."""

    codigo: str
    mensagem: str
    linhas: int
    pede_confirmacao: bool


@dataclass
class Resultado:
    """O que se leu de um arquivo (linhas aceitas, rejeitadas, avisos, período)."""

    tipo: str
    linhas: list[dict] = field(default_factory=list)
    rejeitadas: list[Rejeicao] = field(default_factory=list)
    avisos: list[AvisoEmitido] = field(default_factory=list)
    periodo_inicio: date | None = None
    periodo_fim: date | None = None

    @property
    def lidas(self) -> int:
        """Linhas com conteúdo no arquivo, aceitas ou rejeitadas."""
        return len(self.linhas) + len(self.rejeitadas)


@dataclass(frozen=True)
class Avaliacao:
    """Decisão sobre um arquivo lido: o que pede confirmação antes da carga (avisos, ressalvas).

    Lista vazia em `confirmar`: a carga segue direto.
    """

    confirmar: tuple[str, ...]


def _decodificar(conteudo: bytes) -> str:
    try:
        return conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        if _HTML.match(conteudo[:200].decode("utf-8", errors="replace")):
            return conteudo.decode("utf-8", errors="replace")
        raise ArquivoRecusado("tipo_nao_reconhecido") from None


def _cabecalho(texto: str) -> set[str]:
    try:
        primeira = next(csv.reader(io.StringIO(texto[:20000], newline="")), [])
    except csv.Error:
        return set()
    return {coluna.strip() for coluna in primeira}


def _tipo_do_texto(texto: str) -> str:
    if _HTML.match(texto[:200]):
        if f'<script id="{CLASSIFICACAO_BASE360.assinatura[0]}"' in texto:
            return CLASSIFICACAO_BASE360.tipo
        raise ArquivoRecusado("tipo_nao_reconhecido")
    cabecalho = _cabecalho(texto)
    for especificacao in ESPECIFICACOES_CSV:
        if set(especificacao.assinatura) <= cabecalho:
            return especificacao.tipo
    raise ArquivoRecusado("tipo_nao_reconhecido")


def detectar_tipo(conteudo: bytes) -> str:
    """Descobre o tipo do arquivo pelo conteúdo (cabeçalho do CSV, bloco do HTML, assinatura).

    Raises:
        ArquivoRecusado: `tipo_nao_reconhecido`, nenhum tipo casa com o conteúdo.
    """
    return _tipo_do_texto(_decodificar(conteudo))


def _registros_csv(texto: str) -> Iterator[tuple[int, dict | None]]:
    """(número do registro, valores por coluna) de cada linha com conteúdo; nulo se é torta.

    O número conta registros do CSV, com o cabeçalho como 1: um campo com quebra de linha não
    muda a numeração.
    """
    leitor = csv.reader(io.StringIO(texto, newline=""))
    cabecalho = [coluna.strip() for coluna in next(leitor, [])]
    for numero, valores in enumerate(leitor, start=2):
        if not any(valor.strip() for valor in valores):
            continue
        if len(valores) != len(cabecalho):
            yield numero, None
            continue
        yield numero, dict(zip(cabecalho, valores, strict=True))


def _registros_html(texto: str) -> Iterator[tuple[int, dict | None]]:
    """Os objetos dos blocos JSON do Base360, numerados em sequência; nulo se não é objeto."""
    numero = 0
    for bloco in CLASSIFICACAO_BASE360.assinatura:
        achado = re.search(
            rf'<script id="{bloco}" type="application/json">(.*?)</script>', texto, re.S
        )
        if not achado:
            raise ArquivoRecusado("bloco_json_ausente")
        try:
            objetos = json.loads(achado.group(1))
        except ValueError:
            raise ArquivoRecusado("bloco_json_ausente") from None
        for objeto in objetos if isinstance(objetos, list) else []:
            numero += 1
            yield numero, objeto if isinstance(objeto, dict) else None


def _valor(coluna: Coluna, registro: dict, janela: Janela | None) -> object:
    if coluna.conversao in CONVERSOES_DA_JANELA:
        converter = partial(CONVERSOES_DA_JANELA[coluna.conversao], janela=janela)
    else:
        converter = CONVERSOES[coluna.conversao]
    if len(coluna.origens) > 1:
        return converter({origem: registro.get(origem) for origem in coluna.origens})
    bruto = registro.get(coluna.origem)
    return converter(bruto if isinstance(bruto, str) or bruto is None else str(bruto))


def _converter(especificacao: Especificacao, registro: dict, janela: Janela | None) -> dict:
    linha = {}
    for coluna in especificacao.colunas:
        try:
            linha[coluna.destino] = _valor(coluna, registro, janela)
        except (ValueError, ArithmeticError, TypeError) as erro:
            raise _LinhaInvalida(f"valor inválido na coluna {coluna.origem}") from erro
    return linha


def _conferir_chave(especificacao: Especificacao, linha: dict, vistas: set[tuple]) -> None:
    origem = {coluna.destino: coluna.origem for coluna in especificacao.colunas}
    for destino in (*especificacao.chave, *especificacao.obrigatorias):
        if linha[destino] is None:
            raise _LinhaInvalida(f"coluna {origem[destino]} vazia")
    if especificacao.chave:
        chave = tuple(linha[destino] for destino in especificacao.chave)
        if chave in vistas:
            raise _LinhaInvalida(
                f"repete a chave de outra linha ({origem[especificacao.chave[0]]})"
            )
        vistas.add(chave)


def _janela(especificacao: Especificacao, registros: list) -> Janela | None:
    if not especificacao.janela:
        return None
    valores = [r[especificacao.janela] for _, r in registros if r and r.get(especificacao.janela)]
    return janela_das_atividades(valores)


def _como_data(valor: date | datetime) -> date:
    return valor.date() if isinstance(valor, datetime) else valor


def _fechar(especificacao: Especificacao, resultado: Resultado) -> Resultado:
    for aviso in especificacao.avisos:
        linhas = aviso.conta(resultado.linhas) if resultado.linhas else 0
        if linhas:
            resultado.avisos.append(
                AvisoEmitido(aviso.codigo, aviso.mensagem, linhas, aviso.pede_confirmacao)
            )
    if especificacao.periodo:
        datas = [_como_data(linha[especificacao.periodo]) for linha in resultado.linhas]
        datas = sorted(d for d in datas if d)
        if datas:
            resultado.periodo_inicio, resultado.periodo_fim = datas[0], datas[-1]
    return resultado


def ler(conteudo: bytes, tipo_informado: str | None = None) -> Resultado:
    """Lê e converte as linhas de um arquivo do inventário (export, CSV, HTML do Base360).

    Args:
        tipo_informado: o tipo que a pessoa escolheu no envio; nulo deixa o conteúdo decidir.
    Returns:
        As linhas aceitas, com as chaves das colunas da tabela do tipo, as rejeitadas e os avisos.
    Raises:
        ArquivoRecusado: tipo não reconhecido, tipo diferente do informado ou bloco JSON ausente.
    """
    texto = _decodificar(conteudo)
    tipo = _tipo_do_texto(texto)
    if tipo_informado and tipo_informado != tipo:
        raise ArquivoRecusado("tipo_divergente")
    especificacao = ESPECIFICACOES[tipo]
    origem = _registros_html if especificacao is CLASSIFICACAO_BASE360 else _registros_csv
    registros = list(origem(texto))
    janela = _janela(especificacao, registros)
    resultado, vistas = Resultado(tipo), set()
    for numero, registro in registros:
        try:
            if registro is None:
                raise _LinhaInvalida(_SEM_COLUNAS_CERTAS)
            linha = _converter(especificacao, registro, janela)
            _conferir_chave(especificacao, linha, vistas)
        except _LinhaInvalida as erro:
            resultado.rejeitadas.append(Rejeicao(numero, str(erro)))
            continue
        if especificacao.linha_origem:
            linha["linha_origem"] = numero
        resultado.linhas.append(linha)
    return _fechar(especificacao, resultado)


def avaliar(resultado: Resultado, limite: Decimal = LIMITE_DE_REJEICAO) -> Avaliacao:
    """Decide se o arquivo lido segue, pede confirmação ou é recusado (validação, rejeição).

    Args:
        limite: fração das linhas lidas que pode ser rejeitada (0.05 é 5%).
    Returns:
        Os códigos que pedem confirmação: `linhas_rejeitadas` e os avisos que pedem.
    Raises:
        ArquivoRecusado: `arquivo_vazio` sem linha aceita; `muitas_linhas_rejeitadas` acima do
            limite.
    """
    if not resultado.linhas:
        raise ArquivoRecusado("arquivo_vazio")
    if Decimal(len(resultado.rejeitadas)) > limite * resultado.lidas:
        raise ArquivoRecusado("muitas_linhas_rejeitadas")
    confirmar = ["linhas_rejeitadas"] if resultado.rejeitadas else []
    confirmar += [aviso.codigo for aviso in resultado.avisos if aviso.pede_confirmacao]
    return Avaliacao(tuple(confirmar))
