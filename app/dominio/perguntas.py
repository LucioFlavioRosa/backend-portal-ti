"""O que a ficha pede de cada ativo (§5.2 das regras). O catálogo vem de quem chama."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

#: Quais níveis de pergunta cada profundidade pede.
NIVEIS_DA_PROFUNDIDADE = {
    "basica": frozenset(),
    "intermediaria": frozenset({"intermediaria"}),
    "profunda": frozenset({"intermediaria", "profunda"}),
}


@dataclass(frozen=True)
class Dispensa:
    por: str
    codigo: str
    motivo: str


@dataclass(frozen=True)
class Variante:
    por: str
    codigo: str
    texto: str | None = None
    dica: str | None = None


@dataclass(frozen=True)
class Pergunta:
    id: str
    camada: int
    secao: str
    texto: str
    nivel: str
    opcional_na_basica: bool = False
    tipo_resposta: str = "texto"
    tipo_dependencia: str | None = None
    opcoes: tuple[str, ...] | None = None
    dica: str | None = None
    exemplo: str | None = None
    so_para_naturezas: tuple[str, ...] = ()
    ordem: int = 0
    dispensas: tuple[Dispensa, ...] = ()
    variantes: tuple[Variante, ...] = ()


@dataclass(frozen=True)
class ContextoDoAtivo:
    natureza: str | None = None
    profundidade: str | None = None
    gestao: str | None = None
    subtipo: str | None = None
    produto_digital: bool = False


@dataclass(frozen=True)
class PerguntaResolvida:
    id: str
    camada: int
    secao: str
    texto: str
    nivel: str
    tipo_resposta: str
    tipo_dependencia: str | None
    opcoes: tuple[str, ...] | None
    dica: str | None
    exemplo: str | None
    motivo_da_dispensa: str | None


#: Campo da Camada 1 guardado como resposta, sem linha em `pergunta` (MODELO §6).
FERRAMENTA_DA_AUTOMACAO = Pergunta(
    id="a3",
    camada=1,
    secao="paisagem",
    texto="Ferramenta da automação",
    nivel="intermediaria",
    opcional_na_basica=False,
    tipo_resposta="opcoes",
    tipo_dependencia=None,
    opcoes=(
        "Power Automate",
        "UiPath",
        "Automation Anywhere",
        "Script agendado (Python, PowerShell…)",
        "Outra",
    ),
    dica=None,
    exemplo=None,
    so_para_naturezas=("automacao",),
    ordem=0,
    dispensas=(),
    variantes=(),
)

def natureza_casa(p: Pergunta, ctx: ContextoDoAtivo) -> bool:
    """`ext_aegea`, `ext_terceiro` e `produto` são pseudonaturezas de `so_para_naturezas`."""
    if not p.so_para_naturezas:
        return True
    if not ctx.natureza:
        return False
    if ctx.natureza in p.so_para_naturezas:
        return True
    if "produto" in p.so_para_naturezas and ctx.produto_digital:
        return True
    if ctx.natureza == "extensao":
        pseudo = "ext_aegea" if ctx.subtipo == "aegea" else "ext_terceiro"
        return pseudo in p.so_para_naturezas
    return False


def motivo_da_dispensa(p: Pergunta, ctx: ContextoDoAtivo) -> str | None:
    """A gestão vem antes da natureza, como na regra."""
    for por, codigo in (("gestao", ctx.gestao), ("natureza", ctx.natureza)):
        for d in p.dispensas:
            if d.por == por and d.codigo == codigo:
                return d.motivo
    return None


def _nao_se_aplica(p: Pergunta, ctx: ContextoDoAtivo) -> bool:
    return not natureza_casa(p, ctx) or motivo_da_dispensa(p, ctx) is not None


def obrigatorias(catalogo: Iterable[Pergunta], ctx: ContextoDoAtivo) -> tuple[Pergunta, ...]:
    niveis = NIVEIS_DA_PROFUNDIDADE.get(ctx.profundidade or "", frozenset())
    return tuple(p for p in catalogo if p.nivel in niveis and not _nao_se_aplica(p, ctx))


def opcionais(catalogo: Iterable[Pergunta], ctx: ContextoDoAtivo) -> tuple[Pergunta, ...]:
    """Na Básica, d1, d2 e d3 alimentam o Impacto e não viram pendência."""
    if ctx.profundidade != "basica":
        return ()
    return tuple(p for p in catalogo if p.opcional_na_basica and not _nao_se_aplica(p, ctx))


def resolver(p: Pergunta, ctx: ContextoDoAtivo) -> PerguntaResolvida:
    """A pergunta como este ativo a vê. A dica da gestão vence a da natureza."""
    da_gestao = _variante(p, "gestao", ctx.gestao)
    da_natureza = _variante(p, "natureza", ctx.natureza)
    return PerguntaResolvida(
        id=p.id,
        camada=p.camada,
        secao=p.secao,
        texto=(da_gestao.texto if da_gestao and da_gestao.texto else p.texto),
        nivel=p.nivel,
        tipo_resposta=p.tipo_resposta,
        tipo_dependencia=p.tipo_dependencia,
        opcoes=p.opcoes,
        dica=(
            (da_gestao.dica if da_gestao else None)
            or (da_natureza.dica if da_natureza else None)
            or p.dica
        ),
        exemplo=p.exemplo,
        motivo_da_dispensa=motivo_da_dispensa(p, ctx),
    )


def _variante(p: Pergunta, por: str, codigo: str | None) -> Variante | None:
    return next((v for v in p.variantes if v.por == por and v.codigo == codigo), None)


def quem_responde(base: str, gestao: str | None) -> str:
    """Quem responde cada camada muda com a gestão."""
    if not gestao or gestao == "ti":
        return base
    tecnico = "Responsável técnico"
    if gestao == "compartilhada":
        return base.replace(tecnico, f"{tecnico} + administrador funcional (negócio)")
    negocio = "Responsável de negócio"
    texto = base.replace(f"{tecnico} + responsável de negócio", negocio).replace(tecnico, negocio)
    return f"{texto}, com apoio do fornecedor" if gestao == "fornecedor" else texto
