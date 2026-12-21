"""Detalhes da varredura (D1): a fotografia dos objetos de cada ligação. Sem banco.

Só leitura na tela, com a data da coleta; a fonte da verdade continua sendo a ferramenta. Não
entra em completude, pendência, divergência, selo nem Avaliação.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_de_contato

FONTES = ("databricks",)
#: Na ordem das contagens e das seções do modal.
OBJETOS = ("catalogo", "schema", "tabela", "view", "job", "pipeline", "conexao", "volume")
AMBIENTES = ("prd", "qas", "dev")
MAX_LINHAS = 50_000
MAIOR_INTEIRO = 2_147_483_647
_ROTULO_DA_FONTE = {"databricks": "Databricks"}
_PLURAL = {
    "catalogo": ("catálogo", "catálogos"),
    "schema": ("schema", "schemas"),
    "tabela": ("tabela", "tabelas"),
    "view": ("view", "views"),
    "job": ("job", "jobs"),
    "pipeline": ("pipeline", "pipelines"),
    "conexao": ("conexão", "conexões"),
    "volume": ("volume", "volumes"),
}


class Sentido(StrEnum):
    """Como o objeto foi usado na coleta (leitura, escrita, uso, direção do acesso).

    Nulo quando não se sabe: o CSV do conciliador não traz.
    """

    LEITURA = "leitura"
    ESCRITA = "escrita"
    LEITURA_E_ESCRITA = "leitura_e_escrita"


SENTIDOS = tuple(s.value for s in Sentido)
_STORAGE = re.compile(r"storage\s+(\S+)")


class Resultado(StrEnum):
    GRAVADO = "gravado"
    IGUAL = "igual"
    IGNORADO = "ignorado_mais_antigo"
    REJEITADO = "rejeitado"


@dataclass(frozen=True)
class ObjetoLido:
    """Uma linha do CSV, conferida. `ativo` e `outro` ainda são códigos."""

    ativo: str
    outro: str | None
    ligacao: str
    objeto: str
    schema_pai: str | None
    nome: str
    ambiente: str | None
    atualizado_ou_executado_em: date | None
    execucoes_90d: int | None
    ultimo_resultado: str | None
    acessos_90d: int | None
    pessoas_90d: int | None
    servicos_90d: int | None
    detalhe: str | None
    fonte: str
    coletado_em: date

    def chave(self) -> tuple[str, str, str]:
        """A unicidade do banco dentro de (ativo, fonte)."""
        return (self.ligacao, self.objeto, self.nome)


def _data(texto: str, campo: str, obrigatoria: bool) -> date | None:
    texto = (texto or "").strip()
    if not texto:
        if obrigatoria:
            raise RegraViolada(f"Informe `{campo}` no formato AAAA-MM-DD.")
        return None
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise RegraViolada(f"Informe `{campo}` no formato AAAA-MM-DD.") from None


def _inteiro(texto: str, campo: str) -> int | None:
    texto = (texto or "").strip()
    if not texto:
        return None
    # `isdigit` aceita `²`, que o `int` recusa: só algarismos ASCII.
    if not re.fullmatch(r"[0-9]+", texto) or int(texto) > MAIOR_INTEIRO:
        raise RegraViolada(f"`{campo}` é um inteiro de 0 a {MAIOR_INTEIRO}.")
    return int(texto)


def _texto(campos: Mapping[str, str], campo: str) -> str | None:
    return (campos.get(campo) or "").strip() or None


def ler_linha(campos: Mapping[str, str]) -> ObjetoLido:
    ativo = _texto(campos, "ativo")
    if not ativo:
        raise RegraViolada("Informe o `ativo`: o código do ativo.")
    fonte = _texto(campos, "fonte")
    if fonte not in FONTES:
        raise RegraViolada("A `fonte` aceita é databricks.")
    objeto = _texto(campos, "objeto")
    if objeto not in OBJETOS:
        raise RegraViolada(f"O `objeto` é um destes: {', '.join(OBJETOS)}.")
    ambiente = _texto(campos, "ambiente")
    if ambiente is not None and ambiente not in AMBIENTES:
        raise RegraViolada("O `ambiente` é prd, qas ou dev.")
    ligacao = _texto(campos, "ligacao") or ""
    if not 3 <= len(ligacao) <= 200:
        raise RegraViolada("A ligação tem de 3 a 200 caracteres.")
    nome = _texto(campos, "nome") or ""
    if not 1 <= len(nome) <= 500:
        raise RegraViolada("Informe o `nome`, com até 500 caracteres.")
    detalhe = _texto(campos, "detalhe")
    if detalhe is not None and len(detalhe) > 300:
        raise RegraViolada("O `detalhe` tem até 300 caracteres.")
    for texto in (nome, detalhe):
        if motivo := motivo_de_contato(texto):
            raise RegraViolada(motivo)
    return ObjetoLido(
        ativo=ativo,
        outro=_texto(campos, "outro"),
        ligacao=ligacao,
        objeto=objeto,
        schema_pai=_texto(campos, "schema"),
        nome=nome,
        ambiente=ambiente,
        atualizado_ou_executado_em=_data(
            campos.get("atualizado_ou_executado_em", ""), "atualizado_ou_executado_em", False
        ),
        execucoes_90d=_inteiro(campos.get("execucoes_90d", ""), "execucoes_90d"),
        ultimo_resultado=_texto(campos, "ultimo_resultado"),
        acessos_90d=_inteiro(campos.get("acessos_90d", ""), "acessos_90d"),
        pessoas_90d=_inteiro(campos.get("pessoas_90d", ""), "pessoas_90d"),
        servicos_90d=_inteiro(campos.get("servicos_90d", ""), "servicos_90d"),
        detalhe=detalhe,
        fonte=fonte,
        coletado_em=_data(campos.get("coletado_em", ""), "coletado_em", True),
    )


def decidir(gravada_em: date | None, nova_em: date, *, igual: bool) -> Resultado:
    """A coleta mais nova substitui a anterior inteira; a mais antiga é ignorada."""
    if gravada_em is not None and nova_em < gravada_em:
        return Resultado.IGNORADO
    if gravada_em == nova_em and igual:
        return Resultado.IGUAL
    # Mesma data com outro conteúdo: a coleta foi gerada de novo e substitui (P69).
    return Resultado.GRAVADO


def contagens(objetos: Iterable[str]) -> dict[str, int]:
    total = dict.fromkeys(OBJETOS, 0)
    for o in objetos:
        total[o] += 1
    return total


def texto_do_evento(coletado_em: date, c: Mapping[str, int], fonte: str = "databricks") -> str:
    """Schemas e tabelas sempre; o resto, quando houver. Catálogo fica fora, como no exemplo."""
    ordem = ("schema", "tabela", *(o for o in OBJETOS if o not in ("schema", "tabela", "catalogo")))
    partes = []
    for objeto in ordem:
        n = c.get(objeto, 0)
        if n or objeto in ("schema", "tabela"):
            singular, plural = _PLURAL[objeto]
            partes.append(f"{n} {singular if n == 1 else plural}")
    rotulo = _ROTULO_DA_FONTE.get(fonte, fonte)
    return (
        f"Detalhes do {rotulo} atualizados (coleta de {coletado_em:%d/%m/%Y}: {', '.join(partes)})"
    )


def dado_pessoal(detalhe: str | None) -> bool:
    """O conciliador marca a tabela com tag de dado pessoal no `detalhe`."""
    return "dado pessoal" in (detalhe or "").lower()


def storage(detalhe: str | None) -> str | None:
    m = _STORAGE.search(detalhe or "")
    return m.group(1) if m else None
