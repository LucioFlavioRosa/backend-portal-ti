"""O que vale como resposta de uma pergunta da ficha. A pergunta já vem resolvida para o ativo."""

from __future__ import annotations

import re

from app.dominio.erros import RegraViolada
from app.dominio.perguntas import COMPLEMENTO_SALVO_EXCETO, Pergunta, PerguntaResolvida

NAO_SEI = "Não sei"
TAMANHO_MAXIMO = 4000
_MES = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
#: P87 (provisório): "Não sei" vale também na pergunta de dependências (a d3), que divide a
#: resposta com a marca "Nada para junto" da lista de dependências; vale a última gravada.
NAO_SEI_NAS_DEPENDENCIAS = True
_PERGUNTAS_SEM_NAO_SEI = frozenset() if NAO_SEI_NAS_DEPENDENCIAS else frozenset({"d3"})
#: P84 (provisório): qualquer ano de quatro dígitos vale, inclusive "0000".
ANO_MINIMO_DO_MES = 0
#: Até nove dígitos, com ou sem separador de milhar ("1050", "1.050", "1 050").
_NUMERO = re.compile(r"\d{1,9}|\d{1,3}([.\s]\d{3}){1,2}")


def valor_da_resposta(p: PerguntaResolvida, valor: str | None, *, nao_sei: bool) -> str | None:
    """O valor a gravar. `None` é apagar: resposta vazia é pergunta sem resposta."""
    if p.motivo_da_dispensa:
        raise RegraViolada(f"Esta pergunta não se aplica a este ativo: {p.motivo_da_dispensa}.")
    if nao_sei:
        if p.id in _PERGUNTAS_SEM_NAO_SEI:
            raise RegraViolada("As dependências se editam na lista de dependências do ativo.")
        return NAO_SEI
    texto = (valor or "").strip()
    if not texto:
        return None
    if p.tipo_resposta == "dependencias":
        raise RegraViolada("As dependências se editam na lista de dependências do ativo.")
    if len(texto) > TAMANHO_MAXIMO:
        raise RegraViolada(f"Resposta longa demais: o limite é {TAMANHO_MAXIMO} caracteres.")
    if p.tipo_resposta in ("opcoes", "sim_nao") and texto not in (p.opcoes or ()):
        raise RegraViolada("Escolha uma das opções da pergunta.")
    if p.tipo_resposta == "mes" and not mes_valido(texto):
        raise RegraViolada("Informe o mês no formato aaaa-mm.")
    if p.tipo_resposta == "numero":
        return _numero(texto)
    return texto


def mes_valido(texto: str) -> bool:
    """Diz se o texto é um mês no formato aaaa-mm (data, competência, prazo, vencimento)."""
    return _MES.fullmatch(texto) is not None and int(texto[:4]) >= ANO_MINIMO_DO_MES


def _numero(texto: str) -> str:
    """Inteiro sem sinal; ponto e espaço de milhar saem. Grava-se só o número."""
    if not _NUMERO.fullmatch(texto):
        raise RegraViolada("Informe só o número, sem texto. Ex.: 1050.")
    return str(int(re.sub(r"[.\s]", "", texto)))


SIM = "Sim"


def complemento_da_resposta(p: Pergunta, valor: str | None, complemento: str | None) -> str | None:
    """Devolve o complemento ("Qual?", empresa terceira) que fica gravado com a resposta, ou nulo.

    Acompanha o "Sim" de quem tem complemento; nas perguntas de `COMPLEMENTO_SALVO_EXCETO`,
    toda resposta que não está na lista de exceções.
    """
    texto = (complemento or "").strip()
    if texto and not p.rotulo_do_complemento:
        raise RegraViolada("Esta pergunta não tem complemento: responda só Sim ou Não.")
    if len(texto) > TAMANHO_MAXIMO:
        raise RegraViolada(f"Complemento longo demais: o limite é {TAMANHO_MAXIMO} caracteres.")
    if not texto or valor is None:
        return None
    excecoes = COMPLEMENTO_SALVO_EXCETO.get(p.id)
    if excecoes is not None:
        return None if valor in excecoes else texto
    return texto if valor == SIM else None
