"""Ler um campo da linha de uma varredura bruta (texto, contagem, data, nome). Sem banco.

As frases de recusa citam a coluna, nunca o valor: o valor de uma linha recusada não volta no
relatório.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_de_contato
from app.dominio.leitor_de_varredura import Identificador
from app.dominio.uso import MAIOR_CONTAGEM

#: A data e, se vier, a hora (com `T` ou espaço) e o fuso; nada mais depois do dia.
_DATA_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[T ][0-9:.]+(?:Z|[+-][0-9:]+)?)?")
_DATA_BR = re.compile(r"(\d{2})/(\d{2})/(\d{4})(?: [0-9:.]+)?")
#: Os fins de nome de domínio de rede (TLD, sufixo de host); a lista é a mesma em toda fonte.
#: Rede interna, os gTLDs antigos e os novos mais registrados; o país (duas letras) vem à parte.
SUFIXOS_DE_DOMINIO = "|".join(
    (
        "local|localdomain|localhost|corp|internal|intranet|lan|home|arpa|test|example|invalid",
        "com|net|org|int|gov|edu|mil|info|biz|name|pro|mobi|asia|tel|travel|jobs|museum|aero|"
        "coop|cat|post|xxx",
        "app|dev|io|ai|cloud|xyz|online|site|store|shop|tech|top|club|live|space|website|fun|icu|"
        "vip|work|email|digital|solutions|services|systems|network|global|world|group|company|"
        "center|agency|media|news|blog|page|link|click|host|hosting|software|technology|today|"
        "life|ltd|llc|inc|plus|one|zone|tools|support|science|design|studio|run|"
        "azure|microsoft|windows|google|amazon|aws",
    )
)
#: Fim da lista, fim de país (duas letras: `.de`, `.com.mx`) ou ponto final (`servidor.com.`).
_FIM_DE_DOMINIO = re.compile(rf"\.(?:{SUFIXOS_DE_DOMINIO}|[a-z]{{2}})$|\.$", re.IGNORECASE)
_MILHAR = re.compile(r"[0-9]{1,3}(\.[0-9]{3})+")
#: Mais algarismos que isso já passa de qualquer contagem (e o `int` do Python recusa
#: textos enormes).
_ALGARISMOS = 12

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

    Conta como domínio o fim da lista `SUFIXOS_DE_DOMINIO`, qualquer fim de duas letras (país)
    e o ponto final: na dúvida, o nome não é guardado.
    """
    return bool(_FIM_DE_DOMINIO.search(nome))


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
