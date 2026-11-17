"""O que vale como resposta de uma pergunta da ficha. A pergunta já vem resolvida para o ativo."""

from __future__ import annotations

import re

from app.dominio.erros import RegraViolada
from app.dominio.perguntas import Pergunta, PerguntaResolvida

NAO_SEI = "Não sei"
TAMANHO_MAXIMO = 4000
_MES = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
#: Até nove dígitos, com ou sem separador de milhar ("1050", "1.050", "1 050").
_NUMERO = re.compile(r"\d{1,9}|\d{1,3}([.\s]\d{3}){1,2}")


def valor_da_resposta(p: PerguntaResolvida, valor: str | None, *, nao_sei: bool) -> str | None:
    """O valor a gravar. `None` é apagar: resposta vazia é pergunta sem resposta."""
    if p.motivo_da_dispensa:
        raise RegraViolada(f"Esta pergunta não se aplica a este ativo: {p.motivo_da_dispensa}.")
    if nao_sei:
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
    if p.tipo_resposta == "mes" and not _MES.fullmatch(texto):
        raise RegraViolada("Informe o mês no formato aaaa-mm.")
    if p.tipo_resposta == "numero":
        return _numero(texto)
    return texto


def _numero(texto: str) -> str:
    """Inteiro sem sinal; ponto e espaço de milhar saem. Grava-se só o número."""
    if not _NUMERO.fullmatch(texto):
        raise RegraViolada("Informe só o número, sem texto. Ex.: 1050.")
    return str(int(re.sub(r"[.\s]", "", texto)))


SIM = "Sim"


def complemento_da_resposta(p: Pergunta, valor: str | None, complemento: str | None) -> str | None:
    """O complemento ("Qual?", o link) só acompanha o "Sim" de quem tem complemento."""
    texto = (complemento or "").strip()
    if texto and not p.rotulo_do_complemento:
        raise RegraViolada("Esta pergunta não tem complemento: responda só Sim ou Não.")
    if len(texto) > TAMANHO_MAXIMO:
        raise RegraViolada(f"Complemento longo demais: o limite é {TAMANHO_MAXIMO} caracteres.")
    return texto if texto and valor == SIM else None
