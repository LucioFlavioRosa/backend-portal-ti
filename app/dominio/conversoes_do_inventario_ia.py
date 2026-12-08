"""Conversões dos valores dos exports do Inventário de Agentes de IA, sem banco.

Cada conversão recebe o texto da célula e devolve o valor da coluna, ou levanta `ValueError`
(ou `ArithmeticError`) quando o texto não converte: a linha é rejeitada, não o arquivo. As
regras são as de `docs/handoff/inventario-ia/03-arquivos-de-entrada.md`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

#: GUID que o export usa para "sem valor".
GUID_NULO = "00000000-0000-0000-0000-000000000000"

_MESES = dict(
    zip(
        ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"),
        range(1, 13),
        strict=True,
    )
)
_DATA_POR_EXTENSO = re.compile(r"(\d{1,2}) de ([a-zç]{3})\.? de (\d{4})")
_DATA_CURTA = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_FORMATO_COMPLETO = "%d/%m/%Y %H:%M:%S"
#: Folga, para cada lado, da janela de datas do arquivo de usuários ativos.
FOLGA_DA_JANELA = timedelta(days=31)


def texto(valor: str | None) -> str | None:
    """Limpa o texto da célula (aparar, espaços, vazio, nulo)."""
    valor = (valor or "").strip()
    return valor or None


def minusculo(valor: str | None) -> str | None:
    """Põe em minúsculas o e-mail ou identificador (UPN, id de ambiente, caixa, normalizar)."""
    limpo = texto(valor)
    return limpo.lower() if limpo else None


def guid(valor: str | None) -> str | None:
    """Normaliza o GUID em minúsculas e anula o GUID zerado (identificador, id do bot, uuid)."""
    limpo = minusculo(valor)
    return None if limpo == GUID_NULO else limpo


def sim(valor: str | None) -> bool:
    """Converte o sim ou não do export em booleano (Yes, True, Sim, marca, flag)."""
    return (valor or "").strip().lower() in ("yes", "true", "sim")


def inteiro(valor: str | None) -> int | None:
    """Converte o número inteiro sem separador; vazio vira nulo (inteiro, número, quantidade)."""
    limpo = texto(valor)
    return int(limpo) if limpo else None


def contagem(valor: str | None) -> int:
    """Converte a contagem que o relatório deixa vazia quando é 0 (sessões, total, zero)."""
    return inteiro(valor) or 0


def contagem_com_milhar(valor: str | None) -> int:
    """Converte o número com ponto de milhar dos relatórios em português (`2.587`, milhar)."""
    return contagem((valor or "").replace(".", ""))


def decimal_com_ponto(valor: str | None) -> Decimal | None:
    """Converte o decimal com ponto, aceitando `%` no fim (`6.78%`, percentual, taxa)."""
    limpo = texto((valor or "").strip().rstrip("%"))
    return Decimal(limpo) if limpo else None


def creditos(valor: str | None) -> Decimal:
    """Converte créditos ou quantidade com casas decimais, vazio é 0 (consumo, saldo)."""
    return decimal_com_ponto(valor) or Decimal(0)


def lista(valor: str | None) -> list[str]:
    """Separa a lista por `;`, sem itens vazios (canais, URLs, arquivos carregados, itens)."""
    return [parte.strip() for parte in (valor or "").split(";") if parte.strip()]


def lista_json(valor: str | None) -> list:
    """Lê a lista em JSON das ações personalizadas do agente (custom actions, ações, JSON)."""
    limpo = texto(valor)
    convertido = json.loads(limpo) if limpo else []
    if not isinstance(convertido, list):
        raise ValueError("a coluna deveria trazer uma lista em JSON")
    return convertido


def momento_utc(valor: str | None) -> datetime | None:
    """Converte data e hora `AAAA-MM-DD HH:MM:SSZ` em UTC (criação, modificação, momento)."""
    limpo = texto(valor)
    if not limpo:
        return None
    return datetime.strptime(limpo, "%Y-%m-%d %H:%M:%SZ").replace(tzinfo=UTC)


def data_de_momento_utc(valor: str | None) -> date | None:
    """Extrai a data de um `AAAA-MM-DD 00:00:00Z` (último uso, dia, data UTC)."""
    momento = momento_utc(valor)
    return momento.date() if momento else None


def data_por_extenso(valor: str | None) -> date:
    """Converte a data por extenso em português, `24 de nov. de 2026` (declarativos, mês)."""
    achado = _DATA_POR_EXTENSO.fullmatch((valor or "").strip().lower())
    if not achado or achado.group(2) not in _MESES:
        raise ValueError("data em formato inesperado")
    return date(int(achado.group(3)), _MESES[achado.group(2)], int(achado.group(1)))


def data_americana(valor: str | None) -> date:
    """Converte a data americana `5/29/2026 12:00:00 AM` (mês/dia/ano, consumo por dia, US)."""
    return datetime.strptime((valor or "").strip(), "%m/%d/%Y %I:%M:%S %p").date()


def extras(valores: dict[str, str]) -> dict[str, str]:
    """Guarda brutas as colunas sem uso que vierem preenchidas (extras, sobra, JSON)."""
    return {coluna: valor for coluna, valor in valores.items() if (valor or "").strip()}


@dataclass(frozen=True)
class Janela:
    """Intervalo de datas plausíveis do arquivo de usuários ativos (data trocada, correção).

    Sai das linhas no formato completo, com `FOLGA_DA_JANELA` para cada lado. Sem nenhuma linha
    completa, não há janela e toda data curta é aceita como `AAAA-DD-MM`.
    """

    inicio: datetime | None
    fim: datetime | None

    def contem(self, quando: datetime) -> bool:
        """Diz se a data cai na janela do arquivo (intervalo, plausível, dentro)."""
        return self.inicio is None or self.inicio <= quando <= self.fim


def janela_das_atividades(valores: list[str]) -> Janela:
    """Calcula a janela das datas completas de última atividade (usuários ativos, folga)."""
    completas = []
    for valor in valores:
        try:
            quando = datetime.strptime(valor.strip(), _FORMATO_COMPLETO)
        except ValueError:
            continue
        # Uma data nos extremos do calendário não cabe na folga: fica fora da janela.
        if datetime.min + FOLGA_DA_JANELA <= quando <= datetime.max - FOLGA_DA_JANELA:
            completas.append(quando)
    if not completas:
        return Janela(None, None)
    return Janela(min(completas) - FOLGA_DA_JANELA, max(completas) + FOLGA_DA_JANELA)


def _ler_atividade(valor: str | None, janela: Janela) -> tuple[datetime, bool]:
    bruto = (valor or "").strip()
    try:
        return datetime.strptime(bruto, _FORMATO_COMPLETO), False
    except ValueError:
        pass
    curta = _DATA_CURTA.fullmatch(bruto)
    if not curta:
        raise ValueError("data em formato inesperado")
    ano, primeiro, segundo = map(int, curta.groups())
    # Primeiro AAAA-DD-MM, o formato trocado do export; depois AAAA-MM-DD.
    for dia, mes in ((primeiro, segundo), (segundo, primeiro)):
        try:
            candidata = datetime(ano, mes, dia)
        except ValueError:
            continue
        if janela.contem(candidata):
            return candidata, True
    raise ValueError("data fora da janela do arquivo")


def atividade(valor: str | None, janela: Janela) -> datetime:
    """Última atividade na hora local do export, com dia e mês trocados corrigidos (janela)."""
    return _ler_atividade(valor, janela)[0]


def atividade_corrigida(valor: str | None, janela: Janela) -> bool:
    """Diz se a última atividade veio no formato curto e foi convertida (data trocada)."""
    return _ler_atividade(valor, janela)[1]


#: Nome usado nas especificações -> conversão de uma célula.
CONVERSOES: dict[str, Callable[[Any], Any]] = {
    conversao.__name__: conversao
    for conversao in (texto, minusculo, guid, sim, inteiro, contagem, contagem_com_milhar)
    + (decimal_com_ponto, creditos, lista, lista_json, momento_utc, data_de_momento_utc, extras)
    + (data_por_extenso, data_americana)
}

#: Conversões que dependem da janela de datas do arquivo (usuários ativos).
CONVERSOES_DA_JANELA: dict[str, Callable[[str | None, Janela], Any]] = {
    conversao.__name__: conversao for conversao in (atividade, atividade_corrigida)
}
