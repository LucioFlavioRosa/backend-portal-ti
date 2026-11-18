"""Situação dos campos da Camada 1 e completude da ficha (§5.1 e §5.3 das regras)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.dominio.catalogo import regra_de_tecnologia
from app.dominio.perguntas import ContextoDoAtivo

OK = "ok"
PROPOSTA = "proposta"
FALTA = "falta"
NAO_SE_APLICA = "na"

#: Proposta vale meio: alguém ainda precisa confirmar.
_PESO = {OK: 1.0, PROPOSTA: 0.5, FALTA: 0.0}
GESTOES_FORA_DA_TI = frozenset({"fornecedor", "isolada"})


#: Seis campos contam na completude (refinamento de campos, §6.1), quando aplicáveis.
NATUREZAS_SEM_TECNOLOGIAS = frozenset({"modulo", "extensao", "dados"})


def campos_aplicaveis_da_camada_1(ctx: ContextoDoAtivo) -> tuple[str, ...]:
    """O que fica fora: responsável de negócio no componente; tecnologias de base no SaaS,
    no módulo, na extensão, nos dados e no low-code (vêm do sistema principal ou da plataforma).
    """
    so_saas = set(ctx.hospedagens) == {"saas"}
    low_code = ctx.natureza == "desenvolvida" and ctx.quem == "area"
    sem_tecnologias = so_saas or low_code or ctx.natureza in NATUREZAS_SEM_TECNOLOGIAS
    return tuple(
        campo
        for campo, vale in (
            ("responsavel_tecnico", True),
            ("responsavel_negocio", ctx.natureza != "componente"),
            ("n2", True),
            ("criticidade", True),
            ("tolerancia", True),
            ("tecnologias", not sem_tecnologias),
        )
        if vale
    )


#: Nome e quem responde cada campo da Camada 1 (`perguntas.json`, `camada_1_campos`).
CAMPOS_DA_CAMADA_1 = {
    "o_que_faz": ("O que faz", "Responsável técnico"),
    "responsavel_tecnico": ("Responsável técnico", "Gestor da torre"),
    "cmdb": ("Código na CMDB", "Responsável técnico"),
    "n2": ("N2 da torre e owner", "Gestor da torre"),
    "area": ("Área usuária", "Gestor da torre"),
    "situacao": ("Status", "Responsável técnico"),
    "funcoes": ("Funções do mapa de processos", "Responsável de negócio"),
    "onde_roda": ("Onde roda", "Responsável técnico"),
    "responsavel_negocio": ("Responsável de negócio", "Gestor da torre"),
    "criticidade": ("Criticidade", "Responsável de negócio"),
    "tolerancia": ("Tolerância à parada", "Responsável de negócio"),
    "tecnologias": ("Tecnologias de base", "Responsável técnico"),
    "ferramenta_da_automacao": ("Ferramenta da automação", "Responsável técnico"),
}


@dataclass(frozen=True)
class PaisagemDoAtivo:
    natureza: str | None = None
    gestao: str | None = None
    descricao: str | None = None
    responsavel_tecnico: str | None = None
    #: O owner do N2 vale como proposta de responsável técnico fora da TI.
    owner: str | None = None
    cmdb: str | None = None
    n2: str | None = None
    tem_area: bool = False
    situacao: str | None = None
    funcoes_confirmadas: bool = False
    tem_funcoes: bool = False
    hospedagem_confirmada: bool = False
    hospedagens: tuple[str, ...] = ()
    responsavel_negocio: str | None = None
    criticidade: str | None = None
    #: `derivada` é a proposta que sai da triagem: conta meio (§4.1 do refinamento de campos).
    criticidade_origem: str | None = None
    tolerancia: str | None = None
    #: `ativo_tecnologia.origem` de cada tecnologia ligada.
    origens_das_tecnologias: tuple[str, ...] = ()
    #: A resposta `a3`.
    ferramenta_da_automacao: str | None = None
    tipo: str = "sistema"


def _tecnologias_nao_se_aplicam(p: PaisagemDoAtivo) -> bool:
    return not regra_de_tecnologia(p.natureza, p.hospedagens).aplica


def _responsavel_tecnico(p: PaisagemDoAtivo) -> str:
    if p.responsavel_tecnico:
        return OK
    return PROPOSTA if p.gestao in GESTOES_FORA_DA_TI and p.owner else FALTA


def _funcoes(p: PaisagemDoAtivo) -> str:
    if p.funcoes_confirmadas:
        return OK
    return PROPOSTA if p.tem_funcoes else FALTA


def _onde_roda(p: PaisagemDoAtivo) -> str:
    if p.hospedagem_confirmada:
        return OK
    return FALTA if "confirmar" in p.hospedagens else PROPOSTA


def _tecnologias(p: PaisagemDoAtivo) -> str:
    if _tecnologias_nao_se_aplicam(p):
        return NAO_SE_APLICA
    ligadas = [o for o in p.origens_das_tecnologias if o != "exemplo"]
    if not ligadas:
        return FALTA
    return OK if "pessoa" in ligadas else PROPOSTA


def _preenchido(valor: object) -> str:
    return OK if valor else FALTA


def situacao_dos_campos(p: PaisagemDoAtivo) -> dict[str, str]:
    """Os campos de triagem não entram: eles são da classificação."""
    automacao = p.natureza == "automacao"
    return {
        "o_que_faz": _preenchido(p.descricao),
        "responsavel_tecnico": _responsavel_tecnico(p),
        "cmdb": NAO_SE_APLICA if p.gestao == "isolada" else _preenchido(p.cmdb),
        "n2": _preenchido(p.n2),
        "area": _preenchido(p.tem_area),
        "situacao": FALTA if p.situacao == "confirmar" else OK,
        "funcoes": _funcoes(p),
        "onde_roda": _onde_roda(p),
        "responsavel_negocio": _preenchido(p.responsavel_negocio),
        "criticidade": (
            PROPOSTA
            if p.criticidade and p.criticidade_origem == "derivada"
            else _preenchido(p.criticidade)
        ),
        "tolerancia": _preenchido(p.tolerancia),
        "tecnologias": _tecnologias(p),
        "ferramenta_da_automacao": (
            _preenchido(p.ferramenta_da_automacao) if automacao else NAO_SE_APLICA
        ),
    }


def completude(
    p: PaisagemDoAtivo, *, obrigatorias: Iterable[str], respondidas: Iterable[str]
) -> float:
    """"Não sei" conta como respondida: `respondidas` são as com valor não vazio."""
    if p.tipo != "sistema":
        return 1.0
    aplicaveis = [s for s in situacao_dos_campos(p).values() if s != NAO_SE_APLICA]
    pedidas = set(obrigatorias)
    feitas = pedidas & set(respondidas)
    return (sum(_PESO[s] for s in aplicaveis) + len(feitas)) / (len(aplicaveis) + len(pedidas))
