"""Ler um campo da linha de uma varredura bruta (texto, contagem, data, nome). Sem banco.

As frases de recusa citam a coluna, nunca o valor: o valor de uma linha recusada não volta no
relatório.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import date
from pathlib import Path

from app.dominio.busca_por_palavras import sem_acento
from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_de_contato
from app.dominio.leitor_de_varredura import Identificador
from app.dominio.uso import MAIOR_CONTAGEM

#: A data e, se vier, a hora (com `T` ou espaço) e o fuso; nada mais depois do dia.
_DATA_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[T ][0-9:.]+(?:Z|[+-][0-9:]+)?)?")
_DATA_BR = re.compile(r"(\d{2})/(\d{2})/(\d{4})(?: [0-9:.]+)?")
#: Os fins de domínio: os TLDs da IANA, versionados em `tlds_da_iana.txt` (para renovar, baixe a
#: lista de data.iana.org/TLD/ e troque o arquivo), e os nomes de rede interna, que a IANA não tem.
_FINS_DE_DOMINIO = frozenset(
    linha.strip()
    for linha in Path(__file__).with_name("tlds_da_iana.txt").read_text("utf-8").splitlines()
    if linha.strip() and not linha.startswith("#")
) | {"local", "localdomain", "corp", "internal", "intranet", "lan", "home"}
_MILHAR = re.compile(r"[0-9]{1,3}(\.[0-9]{3})+")
#: Mais algarismos que isso já passa de qualquer contagem (e o `int` do Python recusa
#: textos enormes).
_ALGARISMOS = 12

#: As chaves da tag de aplicação no JSON `tags` (sem acento, minúsculas), como o
#: `tagAplicacao` da varredura da Azure.
TAGS_DE_APLICACAO = ("aplicacao", "application", "app", "sistema", "applicationname")

Chave = tuple[str, str]
"""(tipo de identificador técnico, valor): o que se procura em `ativo_identificador`."""


def identificadores(chaves: tuple[Chave, ...]) -> tuple[Identificador, ...]:
    """As chaves como identificadores da ponta (chave técnica, tipo e valor), na ordem."""
    return tuple(Identificador(tipo, valor) for tipo, valor in chaves)


def nome_comparavel(nome: str | None) -> str:
    """O nome para comparar (normalizado, sem caixa, espaços juntados): "A  b" vira "a b"."""
    return " ".join((nome or "").split()).lower()


def nome_valido(nome: str | None, coluna: str) -> str:
    """O nome de sistema da linha (recurso, aplicativo, rótulo), conferido.

    Raises:
        RegraViolada: vazio, acima de 500 caracteres, ou com e-mail ou IP (sem repetir o
            valor).
    """
    if not nome:
        raise RegraViolada(f"A linha veio sem `{coluna}`.")
    if len(nome) > 500:
        raise RegraViolada(f"`{coluna}` passa de 500 caracteres.")
    if motivo := motivo_de_contato(nome):
        raise RegraViolada(motivo)
    return nome


def parece_dominio(nome: str) -> bool:
    """Diz se o nome tem cara de host da rede (domínio, FQDN, TLD no fim: `x.aegea.com.br`).

    Conta como domínio o nome com ponto que termina num TLD da IANA ou num nome de rede interna
    (`.local`, `.corp`…), e o que termina em ponto: na dúvida, o nome não é guardado.
    """
    if "." not in nome:
        return False
    return nome.endswith(".") or nome.rsplit(".", 1)[1].lower() in _FINS_DE_DOMINIO


def texto(campos: Mapping[str, str], coluna: str) -> str | None:
    """O texto da coluna sem espaços nas pontas (célula, valor, campo); vazio vira nulo."""
    return (campos.get(coluna) or "").strip() or None


def sem_casa_decimal_zero(valor: str) -> str:
    """Tira o `.0` do fim do número ("12.0" vira "12": decimal zero, planilha, real, inteiro).

    Número com ponto de milhar ("1.000") fica como veio: o ponto ali não é casa decimal.
    """
    if _MILHAR.fullmatch(valor):
        return valor
    return re.sub(r"\.0+$", "", valor)


def contagem(campos: Mapping[str, str], coluna: str) -> int | None:
    """A contagem inteira da coluna (número, quantidade, total); vazio vira nulo.

    Aceita só algarismos ASCII, com ponto de milhar ou `.0` no fim (a planilha às vezes grava
    o número como decimal).

    Raises:
        RegraViolada: não é um inteiro de 0 a `MAIOR_CONTAGEM`.
    """
    valor = texto(campos, coluna)
    if valor is None:
        return None
    if _MILHAR.fullmatch(valor):
        limpo = valor.replace(".", "")
    else:
        limpo = sem_casa_decimal_zero(valor)
    if (
        not re.fullmatch(f"[0-9]{{1,{_ALGARISMOS}}}", limpo)
        or int(limpo) > MAIOR_CONTAGEM
    ):
        raise RegraViolada(f"`{coluna}` é um inteiro de 0 a {MAIOR_CONTAGEM}.")
    return int(limpo)


def data(campos: Mapping[str, str], coluna: str) -> date | None:
    """A data da coluna (dia, data e hora, carimbo), em AAAA-MM-DD ou DD/MM/AAAA.

    A hora e o fuso que vierem depois são ignorados: só o dia é guardado.

    Raises:
        RegraViolada: o texto não é uma data válida (com ou sem a hora).
    """
    valor = texto(campos, coluna)
    if valor is None:
        return None
    try:
        if m := _DATA_ISO.fullmatch(valor):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := _DATA_BR.fullmatch(valor):
            return date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:
        pass
    raise RegraViolada(f"`{coluna}` precisa de uma data no formato AAAA-MM-DD.")


def verdadeiro(campos: Mapping[str, str], coluna: str) -> bool:
    """Se a coluna diz sim (True, true, sim, 1); qualquer outro valor é não."""
    return (texto(campos, coluna) or "").lower() in ("true", "sim", "1", "yes", "verdadeiro")


def tags_do_json(tags: str | None) -> dict[str, str]:
    """Lê as tags do JSON `tags` (chave sem acento → valor de texto, rótulos, etiquetas).

    JSON ilegível ou fundo demais é tag ausente, não recusa; valor com caractere de controle
    não entra.
    """
    try:
        dados = json.loads(tags or "{}")
    except (ValueError, RecursionError):
        return {}
    if not isinstance(dados, dict):
        return {}
    return {
        sem_acento(str(k)).strip(): v.strip()
        for k, v in dados.items()
        if isinstance(v, str) and v.strip() and v.isprintable()
    }


def tag_das_chaves(tags: dict[str, str], chaves: tuple[str, ...]) -> str | None:
    """Devolve a primeira tag achada entre as chaves (rótulo, etiqueta, valor da tag)."""
    return next((tags[c] for c in chaves if c in tags), None)


def tag_segura(tag: str | None) -> str | None:
    """Devolve a tag que pode ser guardada (segura, limpa, sem contato); com e-mail, IP ou
    controle, nulo."""
    return None if tag and (motivo_de_contato(tag) or not tag.isprintable()) else tag


def tag_de_aplicacao(tags: str | None) -> str | None:
    """Lê a tag de aplicação do JSON `tags` (aplicação, application, sistema, rótulo).

    As chaves são as de `TAGS_DE_APLICACAO`, sem acento nem caixa; com contato, nula.
    """
    return tag_segura(tag_das_chaves(tags_do_json(tags), TAGS_DE_APLICACAO))
