"""Reaproveitar o que já foi dito (§6 das regras).

Derivado é a única resposta que nasce sem uma pessoa, e fica marcado com a origem. Quando a
pessoa altera, vira `declarada`, e nenhum derivado volta a escrever por cima.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from app.dominio.perguntas import (
    ContextoDoAtivo,
    Pergunta,
    PerguntaResolvida,
    motivo_da_dispensa,
    natureza_casa,
)

RESPONSABILIDADE_DO_SAAS = "Responsabilidade do fornecedor (SaaS)"
_SUSTENTACAO_POR_GESTAO = {
    "fornecedor": "Fornecedor do produto",
    "compartilhada": "Área de negócio + TI",
    "isolada": "A própria área de negócio",
}
_QUEM_CONSTRUIU = {
    "ti": "Time interno da Aegea",
    "fabrica": "Fábrica de software contratada",
}
#: A segunda pergunta da triagem é a de dados pessoais.
_TRIAGEM_DE_DADOS_PESSOAIS = 1


@dataclass(frozen=True)
class FonteDosDerivados:
    triagem: Sequence[str] = ()
    origens: Sequence[str] = ()
    gestao: str | None = None
    quem: str | None = None
    hospedagens: Sequence[str] = ()
    hospedagem_recusada: bool = False


@dataclass(frozen=True)
class Derivado:
    valor: str
    derivada_de: str


@dataclass(frozen=True)
class RespostaGravada:
    valor: str | None
    origem: str
    derivada_de: str | None = None


@dataclass(frozen=True)
class PlanoDeDerivados:
    gravar: Mapping[str, Derivado]
    apagar: frozenset[str]


def _da_triagem(lista: Sequence[str]) -> str | None:
    return lista[_TRIAGEM_DE_DADOS_PESSOAIS] if len(lista) > _TRIAGEM_DE_DADOS_PESSOAIS else None


def derivados(f: FonteDosDerivados) -> dict[str, Derivado]:
    """Tabela da §6.1. Triagem que veio da carga não gera derivado: ninguém a respondeu."""
    saida: dict[str, Derivado] = {}
    if _da_triagem(f.triagem) == "nao" and _da_triagem(f.origens) == "declarada":
        saida["s1"] = Derivado("Não", "registro")
    if f.gestao in _SUSTENTACAO_POR_GESTAO:
        saida["o2"] = Derivado(_SUSTENTACAO_POR_GESTAO[f.gestao], "registro")
    if f.quem in _QUEM_CONSTRUIU:
        saida["c2"] = Derivado(_QUEM_CONSTRUIU[f.quem], "registro")
    if tuple(f.hospedagens) == ("saas",) and not f.hospedagem_recusada:
        for pergunta in ("i11", "i4", "i5"):
            saida[pergunta] = Derivado(RESPONSABILIDADE_DO_SAAS, "onde_roda")
    return saida


def aplicar(
    novos: Mapping[str, Derivado],
    gravadas: Mapping[str, RespostaGravada],
    catalogo: Iterable[Pergunta],
    ctx: ContextoDoAtivo,
) -> PlanoDeDerivados:
    """O que muda nas respostas. Só toca derivado intacto ou pergunta sem resposta."""
    por_id = {p.id: p for p in catalogo}
    # Pergunta que saiu da ficha guarda o que tem: o derivado não grava nem apaga nela.
    fora_da_ficha = {pid for pid, p in por_id.items() if p.destino == "retirada"}
    apagar = {
        pergunta
        for pergunta, g in gravadas.items()
        if g.origem == "derivada"
        and pergunta not in fora_da_ficha
        and (pergunta not in novos or novos[pergunta].valor != g.valor)
    }
    gravar: dict[str, Derivado] = {}
    for pergunta, derivado in novos.items():
        if pergunta in fora_da_ficha:
            continue
        p = por_id.get(pergunta)
        if p is None or not natureza_casa(p, ctx) or motivo_da_dispensa(p, ctx):
            # Era derivado de quando a pergunta valia: não sobra numa pergunta que não se aplica.
            atual = gravadas.get(pergunta)
            if atual is not None and atual.origem == "derivada":
                apagar.add(pergunta)
            continue
        atual = gravadas.get(pergunta)
        sem_resposta = atual is None or atual.valor in (None, "")
        if sem_resposta or pergunta in apagar:
            gravar[pergunta] = derivado
            apagar.discard(pergunta)
    return PlanoDeDerivados(gravar=gravar, apagar=frozenset(apagar))


def resumo_do_impacto(d3: str | None) -> str | None:
    """`d3` resume o impacto, salvo quando não diz nada."""
    return d3 if d3 and d3 not in {"Não sei", "Ver ficha"} else None


def _com_dica(r: PerguntaResolvida, texto: str) -> PerguntaResolvida:
    return replace(r, dica=f"{texto} {r.dica}" if r.dica else texto)


def _sem_opcao(r: PerguntaResolvida, opcao: str) -> PerguntaResolvida:
    return replace(r, opcoes=tuple(o for o in r.opcoes or () if o != opcao) or None)


def reaproveitar(
    r: PerguntaResolvida,
    f: FonteDosDerivados,
    *,
    resposta: RespostaGravada | None = None,
    fornecedor: str | None = None,
    areas: Sequence[str] = (),
    resumo_do_impacto: str | None = None,
) -> PerguntaResolvida:
    """§6.2: o que muda na pergunta, sem gravar nada."""
    if (
        r.id == "s1"
        and _da_triagem(f.triagem) == "sim"
        and _da_triagem(f.origens) not in (None, "padrao")
    ):
        r = _com_dica(
            _sem_opcao(r, "Não"),
            "No registro você disse que ele guarda dados pessoais: falta só dizer o tipo.",
        )
    if r.id == "o2" and f.gestao == "ti":
        r = _sem_opcao(r, "A própria área de negócio")
    if r.id == "o4" and fornecedor:
        r = _com_dica(
            r,
            f"Fornecedor informado no registro: {fornecedor}. "
            "Complete com o tipo de contrato e o contato.",
        )
    if r.id == "b1" and areas:
        r = _com_dica(
            r,
            f"Áreas informadas no registro: {', '.join(areas)}. "
            "Diga quem mais usa (diretoria, comitês, relatórios externos).",
        )
    if r.id == "i2" and resumo_do_impacto:
        r = _com_dica(
            r,
            f"Já registrado na Camada 2: {resumo_do_impacto}. "
            "Aqui, descreva o efeito prático (ex.: clientes sem atendimento).",
        )
    if resposta is not None and resposta.origem == "derivada":
        de_onde = (
            "de “Onde roda: SaaS do fornecedor” (Camada 1)"
            if resposta.derivada_de == "onde_roda"
            else "das respostas do registro"
        )
        r = _com_dica(r, f"Preenchida a partir {de_onde}. Corrija se não for o caso.")
    return r
