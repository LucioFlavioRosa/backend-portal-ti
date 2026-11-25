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
    herdam_se_vazias,
    motivo_da_dispensa,
    natureza_casa,
)

RESPONSABILIDADE_DO_SAAS = "Responsabilidade do fornecedor (SaaS)"
_SUSTENTACAO_POR_GESTAO = {
    "fornecedor": "Fornecedor do produto",
    "compartilhada": "Área de negócio + TI",
    "isolada": "A própria área de negócio",
}
#: A primeira pergunta da triagem é a de processo crítico; a segunda, a de dados pessoais;
#: a terceira, a de acesso pela internet ou operação por terceiro.
_TRIAGEM_DE_PROCESSO_CRITICO = 0
_TRIAGEM_DE_DADOS_PESSOAIS = 1
_TRIAGEM_DE_INTERNET = 2
#: Fora do SaaS, o ativo roda na Aegea: os dados ficam no Brasil.
_HOSPEDAGENS_DA_AEGEA = frozenset({"azure", "onprem", "unidades"})
SEM_INFRA_DA_AEGEA = "Não depende de serviços de infraestrutura da Aegea"
CRITICIDADE_PROPOSTA = "Alta"
#: `ativo.criticidade_origem` da proposta que sai da triagem (conta meio na completude).
ORIGEM_DA_PROPOSTA = "derivada"


@dataclass(frozen=True)
class FonteDosDerivados:
    triagem: Sequence[str] = ()
    origens: Sequence[str] = ()
    gestao: str | None = None
    quem: str | None = None
    hospedagens: Sequence[str] = ()
    hospedagem_recusada: bool = False
    natureza: str | None = None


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


def _da_triagem(lista: Sequence[str], indice: int = _TRIAGEM_DE_DADOS_PESSOAIS) -> str | None:
    return lista[indice] if len(lista) > indice else None


def _resposta_da_triagem(f: FonteDosDerivados, indice: int) -> str | None:
    """A resposta só vale se alguém a deu: a da carga (`padrao`) e a marcada pelo SaaS no
    registro (`derivada`) não geram derivado."""
    if _da_triagem(f.origens, indice) in (None, "padrao", ORIGEM_DA_PROPOSTA):
        return None
    return _da_triagem(f.triagem, indice)


def _sustentacao(f: FonteDosDerivados) -> str | None:
    """A gestão vem antes de quem construiu (provisório, PENDENCIAS P28)."""
    if f.gestao in _SUSTENTACAO_POR_GESTAO:
        return _SUSTENTACAO_POR_GESTAO[f.gestao]
    if f.quem == "fabrica":
        return "Fábrica de software contratada"
    if f.quem == "ti" and f.natureza == "desenvolvida":
        return "Equipe interna da Aegea"
    return None


def derivados(f: FonteDosDerivados) -> dict[str, Derivado]:
    """Tabela da §6.1 e §4.1 do README de refinamento de campos. Triagem que veio da carga não
    gera derivado: ninguém a respondeu."""
    saida: dict[str, Derivado] = {}
    if _da_triagem(f.triagem) == "nao" and _da_triagem(f.origens) == "declarada":
        saida["s1"] = Derivado("Não", "registro")
    sustentacao = _sustentacao(f)
    if sustentacao:
        saida["o2"] = Derivado(sustentacao, "registro")
    so_saas = tuple(f.hospedagens) == ("saas",) and not f.hospedagem_recusada
    if so_saas:
        for pergunta in ("i11", "i4", "i5", "i6"):
            saida[pergunta] = Derivado(RESPONSABILIDADE_DO_SAAS, "onde_roda")
        saida["d2"] = Derivado(SEM_INFRA_DA_AEGEA, "onde_roda")
        saida["s3"] = Derivado("Pela internet", "onde_roda")
    else:
        if "saas" not in f.hospedagens and set(f.hospedagens) & _HOSPEDAGENS_DA_AEGEA:
            saida["s2"] = Derivado("Brasil", "onde_roda")
        # "Não é SaaS" vale para quem não roda só no SaaS (provisório, PENDENCIAS P29).
        internet = _resposta_da_triagem(f, _TRIAGEM_DE_INTERNET)
        if internet == "sim":
            saida["s3"] = Derivado("Internet e rede interna", "registro")
        elif internet == "nao":
            saida["s3"] = Derivado("Rede interna ou VPN/ZTNA", "registro")
    return saida


def origens_da_triagem(triagem: Sequence[str], hospedagens: Iterable[str]) -> list[str]:
    """§4.3: no SaaS a pergunta 3 vem marcada "Sim" no registro. Se continua "Sim", é a
    derivada; se a pessoa mudou, é declarada."""
    origens = ["declarada"] * len(triagem)
    if "saas" in set(hospedagens) and _da_triagem(triagem, _TRIAGEM_DE_INTERNET) == "sim":
        origens[_TRIAGEM_DE_INTERNET] = ORIGEM_DA_PROPOSTA
    return origens


def criticidade_derivada(
    triagem: Sequence[str],
    origens: Sequence[str],
    atual: str | None,
    origem_atual: str | None,
) -> tuple[str | None, str | None]:
    """Processo crítico na triagem propõe criticidade Alta. A de uma pessoa nunca é trocada;
    a proposta some quando a triagem deixa de dizer sim."""
    if atual and origem_atual != ORIGEM_DA_PROPOSTA:
        return atual, origem_atual
    critico = (
        _da_triagem(origens, _TRIAGEM_DE_PROCESSO_CRITICO) not in (None, "padrao")
        and _da_triagem(triagem, _TRIAGEM_DE_PROCESSO_CRITICO) == "sim"
    )
    return (CRITICIDADE_PROPOSTA, ORIGEM_DA_PROPOSTA) if critico else (None, None)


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
        # No módulo e na extensão, o vazio vale a resposta do pai: o derivado não a esconde.
        do_pai = bool(ctx.herda_de) and pergunta in herdam_se_vazias(ctx.natureza)
        if p is None or not natureza_casa(p, ctx) or motivo_da_dispensa(p, ctx) or do_pai:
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
