"""Sugestão da varredura (varreduras na plataforma, V2). Sem banco.

O que a varredura encontra é sugestão a confirmar: não conta como resposta, não gera derivado nem
ligação e não entra nos indicadores. Só uma pessoa a transforma em `declarada`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.dominio.erros import RegraViolada

ORIGEM = "varredura"
FONTES = ("entra", "azure", "databricks", "illumio")
#: "da Azure", "do Entra ID": o artigo vai junto, para as frases.
_FONTE_COM_ARTIGO = {
    "entra": ("Entra ID", "do"),
    "azure": ("Azure", "da"),
    "databricks": ("Databricks", "do"),
    "illumio": ("Illumio", "do"),
}
#: Origens de gente: a varredura não as sobrescreve.
ORIGENS_DE_GENTE = frozenset({"declarada", "derivada", "carga"})
PENDENCIA = "Confirmar o que veio da varredura"


class Resultado(StrEnum):
    """O resultado de cada sugestão, com os nomes do relatório do importador (V4)."""

    SUGERIDA = "sugerida"
    IGUAL = "igual"
    SUBSTITUIU = "substituiu_varredura_anterior"
    DIVERGENCIA = "divergencia_aberta"
    JA_DESCARTADA = "ja_descartada"


@dataclass(frozen=True)
class Sugestao:
    valor: str
    fonte: str
    em: date
    evidencia: str | None = None


@dataclass(frozen=True)
class Atual:
    """O que a ficha tem hoje no alvo. Valor vazio é alvo sem resposta."""

    valor: str | None
    origem: str | None
    fonte: str | None = None
    em: date | None = None


@dataclass(frozen=True)
class ConflitoDaVarredura:
    """A sugestão que diverge do que a ficha diz hoje. `na_ficha` vazio: não há conflito."""

    alvo: str  # 'resposta:<pergunta>' ou 'hospedagem'
    valor: str
    fonte: str
    em: date
    na_ficha: str
    camada: int
    assunto: str


def normalizar(valor: str) -> str:
    return " ".join(valor.split()).lower()


FONTE_FORA_DA_LISTA = "A fonte é entra, azure, databricks ou illumio."


def conferir_fonte(fonte: str | None) -> None:
    """Recusa a fonte da varredura fora da lista (Entra, Azure, Databricks, Illumio).

    Raises:
        RegraViolada: com a lista das fontes aceitas.
    """
    if fonte not in FONTES:
        raise RegraViolada(FONTE_FORA_DA_LISTA)


def rotulo_da_fonte(fonte: str) -> str:
    return _FONTE_COM_ARTIGO.get(fonte, (fonte, "da"))[0]


def decidir(atual: Atual | None, sugestao: Sugestao, *, descartada: bool) -> Resultado:
    """§15.2: descartada não volta; a varredura não sobrescreve gente; a mais nova vence."""
    if descartada:
        return Resultado.JA_DESCARTADA
    if atual is None or not (atual.valor or "").strip():
        return Resultado.SUGERIDA
    mesmo_valor = normalizar(atual.valor) == normalizar(sugestao.valor)
    if atual.origem != ORIGEM:
        return Resultado.IGUAL if mesmo_valor else Resultado.DIVERGENCIA
    # Varredura sobre varredura: só a coleta mais nova substitui; empate fica (fonte: P66).
    if atual.em is not None and sugestao.em <= atual.em:
        return Resultado.IGUAL
    return Resultado.SUBSTITUIU


def assinatura(alvo: str, fonte: str, valor: str) -> str:
    """Resolvida com "Manter a ficha", não reabre com o mesmo valor da mesma fonte."""
    return f"{alvo}|{fonte}|{normalizar(valor)}"


def _data(d: date) -> str:
    return f"{d:%d/%m/%Y}"


def fonte_com_artigo(fonte: str) -> str:
    """O nome da fonte com o artigo, para as frases: "do Entra ID", "da Azure"."""
    nome, artigo = _FONTE_COM_ARTIGO.get(fonte, (fonte, "da"))
    return f"{artigo} {nome}"


def texto_da_divergencia(fonte: str, em: date, sugerido: str, na_ficha: str) -> str:
    return (
        f"A varredura {fonte_com_artigo(fonte)} de {_data(em)} indica {sugerido}; "
        f"a ficha diz {na_ficha}."
    )


def texto_do_confirmado(fonte: str, em: date) -> str:
    return f"Confirmado (varredura {rotulo_da_fonte(fonte)} de {_data(em)})"
