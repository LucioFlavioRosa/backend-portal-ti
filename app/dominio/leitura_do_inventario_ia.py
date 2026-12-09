"""Leitura dos arquivos do Inventário de Agentes de IA, sem banco (detecção, conversão, validação).

Um motor só para os nove tipos: cada tipo é uma `Especificacao` de `arquivos_do_inventario_ia`. O
tipo sai do conteúdo, nunca do nome ou da extensão (CA-02, IA-V12). Uma linha que não converte
é rejeitada com número e motivo, sem o valor da célula; o arquivo inteiro só é recusado pelos
motivos de `MENSAGENS`.
"""

from __future__ import annotations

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
        "como saiu do Microsoft 365 ou do Copilot Studio, sem mudar a primeira linha."
    ),
    "tipo_divergente": (
        "O arquivo é de um tipo diferente do escolhido no envio. Escolha o tipo certo ou deixe "
        "o portal reconhecer pelo cabeçalho."
    ),
    "arquivo_vazio": (
        "O arquivo não tem nenhuma linha válida. Exporte de novo e confira se o relatório "
        "trouxe dados."
    ),
    "muitas_linhas_rejeitadas": (
        "Linhas rejeitadas demais: o arquivo passa do limite aceito. Veja os motivos no "
        "histórico, exporte de novo e envie outra vez."
    ),
    "arquivo_ilegivel": (
        "Há aspas sem fechar na linha {linha}, coluna {coluna}: o resto do arquivo não pôde ser "
        "lido. Exporte de novo e envie outra vez, sem editar o arquivo."
    ),
    "bloco_json_ausente": (
        "O HTML do Base360 não traz, ou traz ilegíveis, os blocos de dados dos agentes "
        "(mainData e cutData). Envie o painel como foi gerado, sem editar."
    ),
}

_HTML = re.compile(r"\s*<(!doctype\s+html|html)", re.IGNORECASE)

#: Campo do CSV entre aspas (`""` é uma aspa), com o que vier colado depois da aspa que fecha.
_ENTRE_ASPAS = re.compile(r'"([^"]*+(?:""[^"]*+)*+)"([^,\r\n]*)')
_SEM_ASPAS = re.compile(r"[^,\r\n]*")
_FIM_DO_REGISTRO = re.compile(r"\r\n|\n|\r")


class ArquivoRecusado(RegraViolada):
    """O arquivo inteiro não serve (tipo, vazio, rejeição demais, bloco ausente). Vira 422.

    Args:
        motivo: código de `MENSAGENS`, gravado em `ia_importacao.motivo_rejeicao`.
        onde: o que a mensagem do motivo cita (linha e coluna de `arquivo_ilegivel`).
    """

    def __init__(self, motivo: str, **onde: object) -> None:
        super().__init__(MENSAGENS[motivo].format(**onde))
        self.motivo = motivo


class _AspasSemFechar(ValueError):
    """O campo abre aspas e o arquivo acaba antes de elas fecharem (índice do campo)."""

    def __init__(self, indice: int) -> None:
        super().__init__(indice)
        self.indice = indice


class _LinhaInvalida(ValueError):
    """Motivo de rejeição de uma linha, sem o conteúdo dela."""


@dataclass(frozen=True)
class Rejeicao:
    """Linha rejeitada (número do registro no arquivo, motivo sem o valor da célula)."""

    linha: int
    motivo: str


@dataclass(frozen=True)
class AvisoEmitido:
    """Aviso de qualidade com a quantidade de linhas que ele cobre (alerta, ressalva).

    Args:
        linhas: quantas linhas o aviso cobre; nulo no aviso que vale para o arquivo inteiro.
    """

    codigo: str
    mensagem: str
    linhas: int | None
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
        """Conta as linhas com conteúdo no arquivo (aceitas e rejeitadas, total, lidas)."""
        return len(self.linhas) + len(self.rejeitadas)


def _e_html(texto: str) -> bool:
    return bool(_HTML.match(texto[:200]))


def _bloco_json(texto: str, bloco: str) -> str | None:
    """Extrai o conteúdo do `<script id="bloco" type="application/json">` (bloco, JSON, dados).

    Busca de texto, sem expressão regular: um arquivo com a abertura repetida e sem fechamento
    custaria tempo quadrático.
    """
    abertura = f'<script id="{bloco}" type="application/json">'
    inicio = texto.find(abertura)
    if inicio < 0:
        return None
    inicio += len(abertura)
    fim = texto.find("</script>", inicio)
    return texto[inicio:fim] if fim >= 0 else None


def _decodificar(conteudo: bytes) -> str:
    try:
        return conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = conteudo.decode("utf-8", errors="replace")
        if _e_html(texto):
            return texto
        raise ArquivoRecusado("tipo_nao_reconhecido") from None


def _campo(texto: str, inicio: int, indice: int) -> tuple[str, int]:
    """Lê um campo do CSV a partir de `inicio` (valor, posição seguinte), como o módulo `csv`."""
    if texto.startswith('"', inicio):
        achado = _ENTRE_ASPAS.match(texto, inicio)
        if achado is None:
            raise _AspasSemFechar(indice)
        return achado.group(1).replace('""', '"') + achado.group(2), achado.end()
    achado = _SEM_ASPAS.match(texto, inicio)
    return achado.group(), achado.end()


def _registros(texto: str) -> Iterator[list[str]]:
    """Separa o CSV em registros sem teto de tamanho por célula (IA-P18; o teto é o do arquivo).

    Lê como o módulo `csv`: aspas, quebra de linha dentro de campo e texto colado depois da
    aspa que fecha.

    Raises:
        _AspasSemFechar: campo que abre aspas e não fecha até o fim do arquivo.
    """
    posicao = 0
    while posicao < len(texto):
        valores: list[str] = []
        while True:
            valor, posicao = _campo(texto, posicao, len(valores))
            valores.append(valor)
            if not texto.startswith(",", posicao):
                break
            posicao += 1
        fim = _FIM_DO_REGISTRO.match(texto, posicao)
        posicao = fim.end() if fim else len(texto)
        yield valores


def _cabecalho(texto: str) -> set[str]:
    try:
        primeira = next(_registros(texto), [])
    except _AspasSemFechar as erro:
        raise ArquivoRecusado("arquivo_ilegivel", linha=1, coluna=erro.indice + 1) from None
    return {coluna.strip() for coluna in primeira}


def _tipo_do_texto(texto: str) -> str:
    if _e_html(texto):
        # Como o parser: o id do bloco basta para o tipo; a leitura confere o bloco inteiro.
        if f'id="{CLASSIFICACAO_BASE360.assinatura[0]}"' in texto:
            return CLASSIFICACAO_BASE360.tipo
        raise ArquivoRecusado("tipo_nao_reconhecido")
    cabecalho = _cabecalho(texto)
    for especificacao in ESPECIFICACOES_CSV:
        if set(especificacao.assinatura) <= cabecalho:
            return especificacao.tipo
    raise ArquivoRecusado("tipo_nao_reconhecido")


def _registros_csv(texto: str) -> Iterator[tuple[int, dict | str]]:
    """(número do registro, valores por coluna, ou o motivo da rejeição) de cada linha.

    O número conta registros do CSV, com o cabeçalho como 1: um campo com quebra de linha não
    muda a numeração. Linhas sem conteúdo ficam de fora.

    Raises:
        ArquivoRecusado: `arquivo_ilegivel`, com a linha e a coluna das aspas sem fechar.
    """
    leitor = _registros(texto)
    cabecalho = [coluna.strip() for coluna in next(leitor, [])]
    numero = 1
    try:
        for numero, valores in enumerate(leitor, start=2):
            if not any(valor.strip() for valor in valores):
                continue
            if len(valores) != len(cabecalho):
                yield numero, "número de colunas diferente do cabeçalho"
                continue
            yield numero, dict(zip(cabecalho, valores, strict=True))
    except _AspasSemFechar as erro:
        coluna = cabecalho[erro.indice] if erro.indice < len(cabecalho) else erro.indice + 1
        raise ArquivoRecusado("arquivo_ilegivel", linha=numero + 1, coluna=coluna) from None


def _registros_html(texto: str) -> Iterator[tuple[int, dict | str]]:
    """Lista os objetos dos blocos JSON do Base360, numerados em sequência, ou o motivo."""
    numero = 0
    for bloco in CLASSIFICACAO_BASE360.assinatura:
        conteudo = _bloco_json(texto, bloco)
        if conteudo is None:
            raise ArquivoRecusado("bloco_json_ausente")
        try:
            objetos = json.loads(conteudo)
        except ValueError:
            raise ArquivoRecusado("bloco_json_ausente") from None
        if not isinstance(objetos, list):
            raise ArquivoRecusado("bloco_json_ausente")
        for objeto in objetos:
            numero += 1
            yield numero, objeto if isinstance(objeto, dict) else "registro que não é objeto"


def _celula(bruto: object) -> str | None:
    """Passa a célula para texto; no JSON do Base360, número ou lista viram JSON (valor)."""
    if bruto is None or isinstance(bruto, str):
        return bruto
    return json.dumps(bruto, ensure_ascii=False)


def _valor(coluna: Coluna, registro: dict, janela: Janela | None) -> object:
    if coluna.conversao in CONVERSOES_DA_JANELA:
        converter = partial(CONVERSOES_DA_JANELA[coluna.conversao], janela=janela)
    else:
        converter = CONVERSOES[coluna.conversao]
    if len(coluna.origens) > 1:
        return converter({origem: registro.get(origem) for origem in coluna.origens})
    return converter(_celula(registro.get(coluna.origens[0])))


def _converter(especificacao: Especificacao, registro: dict, janela: Janela | None) -> dict:
    linha = {}
    for coluna in especificacao.colunas:
        if any(o not in registro and especificacao.exige(o) for o in coluna.origens):
            raise _LinhaInvalida(f"coluna {coluna.rotulo} ausente no arquivo")
        try:
            linha[coluna.destino] = _valor(coluna, registro, janela)
        except (ValueError, ArithmeticError, TypeError) as erro:
            raise _LinhaInvalida(f"valor inválido na coluna {coluna.rotulo}") from erro
    return linha


def _conferir_chave(especificacao: Especificacao, linha: dict, vistas: set[tuple]) -> None:
    for destino in (*especificacao.chave, *especificacao.obrigatorias):
        if linha[destino] is None:
            raise _LinhaInvalida(f"coluna {especificacao.rotulo(destino)} vazia")
    if especificacao.chave:
        chave = tuple(linha[destino] for destino in especificacao.chave)
        if chave in vistas:
            rotulo = especificacao.rotulo(especificacao.chave[0])
            raise _LinhaInvalida(f"repete a chave de outra linha ({rotulo})")
        vistas.add(chave)


def _janela(especificacao: Especificacao, registros: list) -> Janela | None:
    if not especificacao.janela:
        return None
    valores = [
        registro[especificacao.janela]
        for _, registro in registros
        if isinstance(registro, dict) and registro.get(especificacao.janela)
    ]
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


def _linha(especificacao: Especificacao, numero: int, registro: dict | str, contexto: dict) -> dict:
    if isinstance(registro, str):
        raise _LinhaInvalida(registro)
    linha = _converter(especificacao, registro, contexto["janela"])
    _conferir_chave(especificacao, linha, contexto["vistas"])
    if especificacao.linha_origem:
        linha["linha_origem"] = numero
    return linha


def ler(conteudo: bytes, tipo_informado: str | None = None) -> Resultado:
    """Lê e converte as linhas de um arquivo do inventário (export, CSV, HTML do Base360, carga).

    Args:
        tipo_informado: o tipo que a pessoa escolheu no envio; nulo deixa o conteúdo decidir.
    Returns:
        As linhas aceitas, com as chaves das colunas da tabela do tipo, as rejeitadas e os avisos.
    Raises:
        ArquivoRecusado: tipo não reconhecido, tipo diferente do informado, bloco JSON ausente
            ou aspas sem fechar.
    """
    texto = _decodificar(conteudo)
    tipo = _tipo_do_texto(texto)
    if tipo_informado and tipo_informado != tipo:
        raise ArquivoRecusado("tipo_divergente")
    especificacao = ESPECIFICACOES[tipo]
    origem = _registros_html if especificacao is CLASSIFICACAO_BASE360 else _registros_csv
    registros = list(origem(texto))
    contexto = {"janela": _janela(especificacao, registros), "vistas": set()}
    resultado = Resultado(tipo)
    for numero, registro in registros:
        try:
            resultado.linhas.append(_linha(especificacao, numero, registro, contexto))
        except _LinhaInvalida as erro:
            resultado.rejeitadas.append(Rejeicao(numero, str(erro)))
    return _fechar(especificacao, resultado)


def avaliar(resultado: Resultado, limite: Decimal = LIMITE_DE_REJEICAO) -> tuple[str, ...]:
    """Decide se o arquivo lido segue, pede confirmação ou é recusado (validação, rejeição, aviso).

    Args:
        limite: fração das linhas lidas que pode ser rejeitada (0.05 é 5%).
    Returns:
        Os códigos que pedem confirmação antes da carga (`linhas_rejeitadas` e os avisos que
        pedem); vazio quando a carga segue direto.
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
    return tuple(confirmar)
