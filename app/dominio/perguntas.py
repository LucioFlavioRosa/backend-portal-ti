"""O que a ficha pede de cada ativo (§5.2 das regras). O catálogo vem de quem chama."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

#: As perguntas das camadas 2 a 5 que o modal de registro grava, e se cada uma é obrigatória
#: (o mesmo R-OBR do modal). A ficha só pergunta estas; o resto do catálogo é `retirada`.
#: d1 vem das Integrações (linhas ou "não troca dados").
PERGUNTAS_DO_REGISTRO: dict[str, bool] = {
    "d1": True,
    "o2": True,
    "s4": True,
    "o3": False,
    "i8": False,
    "i10": False,
}
#: A resposta da o2 que dispensa dizer a empresa terceira.
SUPORTE_INTERNO = "Equipe interna da Aegea"
#: As perguntas cujo complemento acompanha toda resposta, menos as listadas: na o2, a empresa
#: terceira vale para todo suporte que não é só da equipe interna. As outras guardam o
#: complemento só com "Sim".
COMPLEMENTO_SALVO_EXCETO: dict[str, frozenset[str]] = {
    "o2": frozenset({SUPORTE_INTERNO}),
}
#: As opções que o modal de registro oferece, quando são menos que as do catálogo: as outras
#: continuam válidas na ficha e nas respostas já gravadas.
OPCOES_DO_REGISTRO: dict[str, tuple[str, ...]] = {
    "o2": (
        "AMS (sustentação terceirizada)",
        "Equipe interna da Aegea",
        "Fornecedor do produto",
        "Misto: interna + terceiros",
        "Fábrica de software contratada",
    ),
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
    #: `ficha`; `restrita` (só os papéis de `restrita_a`); `retirada` (não se pergunta nem conta).
    destino: str = "ficha"
    restrita_a: tuple[str, ...] = ()
    aceita_evidencia: bool = False
    rotulo_do_complemento: str | None = None


@dataclass(frozen=True)
class ContextoDoAtivo:
    natureza: str | None = None
    profundidade: str | None = None
    gestao: str | None = None
    subtipo: str | None = None
    produto_digital: bool = False
    #: Quem construiu, de `respostas_do_registro.quem`.
    quem: str | None = None
    hospedagens: tuple[str, ...] = ()
    criticidade: str | None = None
    #: Nome do sistema principal (módulo, extensão) ou da plataforma (dados, low-code).
    herda_de: str | None = None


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
    """Gestão, natureza, quem construiu e hospedagem, nesta ordem (README de refinamento, PR 2)."""
    # Provisório (PENDENCIAS P25): a hospedagem dispensa quando é a única do ativo.
    hospedagem = ctx.hospedagens[0] if len(ctx.hospedagens) == 1 else None
    for por, codigo in (
        ("gestao", ctx.gestao),
        ("natureza", ctx.natureza),
        ("quem", ctx.quem),
        ("hospedagem", hospedagem),
    ):
        if codigo is None:
            continue
        for d in p.dispensas:
            if d.por == por and d.codigo == codigo:
                return d.motivo
    if ctx.herda_de and p.id in herdadas(ctx.natureza, ctx.quem):
        return f"herda de {ctx.herda_de}"
    return None


#: §4.2 do README de refinamento de campos: o que vem da plataforma, só para leitura.
_HERDADAS = {
    "dados": frozenset({"s2", "s4"}),
    # Robô sobre plataforma (Power Automate): como dados e low-code (ajustes pós-teste, B4).
    "automacao": frozenset({"s2", "s4"}),
}
#: Low-code é a solução desenvolvida pela própria área, numa plataforma.
_HERDADAS_DO_LOW_CODE = frozenset({"s2", "s4"})


def herdadas(natureza: str | None, quem: str | None) -> frozenset[str]:
    """A herança é lida do pai na hora da leitura, nunca copiada para o filho."""
    if natureza == "desenvolvida" and quem == "area":
        return _HERDADAS_DO_LOW_CODE
    return _HERDADAS.get(natureza or "", frozenset())


#: Módulo e extensão respondem tudo; o que ficar em branco vale o do sistema principal
#: (decisão do dono do produto, 24/11/2026). Antes, o contrato e a continuidade do módulo
#: eram dispensados, e o resto vinha do pai só para leitura.
_HERDAM_SE_VAZIAS = {
    "modulo": frozenset(
        {"o2", "o3", "o4", "o5", "o8", "o9", "o10", "i4", "i5", "i10", "i11", "i12"}
        | {"d2", "s2", "s3", "s4"}
    ),
    "extensao": frozenset({"i4", "i5", "i11", "i12", "d2", "s2", "s3", "s4"}),
}


def herdam_se_vazias(natureza: str | None) -> frozenset[str]:
    """A resposta própria vale; sem ela, a do pai. Pendência só se nenhum dos dois respondeu."""
    return _HERDAM_SE_VAZIAS.get(natureza or "", frozenset())


def _nao_se_aplica(p: Pergunta, ctx: ContextoDoAtivo) -> bool:
    return not natureza_casa(p, ctx) or motivo_da_dispensa(p, ctx) is not None


def _do_registro(p: Pergunta, ctx: ContextoDoAtivo, *, obrigatoria: bool) -> bool:
    return (
        p.destino == "ficha"
        and PERGUNTAS_DO_REGISTRO.get(p.id) == obrigatoria
        and not _nao_se_aplica(p, ctx)
    )


def obrigatorias(catalogo: Iterable[Pergunta], ctx: ContextoDoAtivo) -> tuple[Pergunta, ...]:
    """Lista as perguntas que o ativo deve responder (obrigatórias, pendências, pedidas, R-OBR).

    São as obrigatórias do modal de registro que valem para o ativo, iguais em qualquer
    profundidade e criticidade. Retirada e restrita não são pedidas a ninguém.
    """
    return tuple(p for p in catalogo if _do_registro(p, ctx, obrigatoria=True))


def opcionais(catalogo: Iterable[Pergunta], ctx: ContextoDoAtivo) -> tuple[Pergunta, ...]:
    """Lista as perguntas opcionais do ativo (opcionais, sem pendência, fora da completude).

    São as opcionais do modal de registro (contingência, vencimento e documentação) que valem
    para o ativo.
    """
    return tuple(p for p in catalogo if _do_registro(p, ctx, obrigatoria=False))


def pode_ver(p: Pergunta, papel: str | None) -> bool:
    """A restrita só aparece, para ler e gravar, aos papéis de `restrita_a`; a retirada, a
    ninguém."""
    return visivel(p.destino, p.restrita_a, papel)


def le_o_respondido(p: Pergunta, papel: str | None) -> bool:
    """Histórico e evidências: a restrição vale mesmo depois de a pergunta ser retirada."""
    return not p.restrita_a or (papel is not None and papel in p.restrita_a)


def visivel(destino: str, restrita_a: Iterable[str] | None, papel: str | None) -> bool:
    if destino == "retirada":
        return False
    if destino == "restrita":
        return papel is not None and papel in (restrita_a or ())
    return True


#: Só tem sentido quando ele roda no SaaS (refinamento de campos, §7, item 4).
OPCAO_SO_NO_SAAS = "Responsabilidade do fornecedor (SaaS)"


def _opcoes(p: Pergunta, ctx: ContextoDoAtivo) -> tuple[str, ...] | None:
    """Fora do SaaS a opção do fornecedor some da tela e a resposta com ela é recusada."""
    if p.opcoes is None or "saas" in ctx.hospedagens:
        return p.opcoes
    return tuple(o for o in p.opcoes if o != OPCAO_SO_NO_SAAS)


def resolver(p: Pergunta, ctx: ContextoDoAtivo) -> PerguntaResolvida:
    """A pergunta como este ativo a vê. A dica da gestão vence a da natureza."""
    da_gestao = _variante(p, "gestao", ctx.gestao)
    da_natureza = _variante(p, "natureza", ctx.natureza)
    return PerguntaResolvida(
        id=p.id,
        camada=p.camada,
        secao=p.secao,
        texto=(
            (da_gestao.texto if da_gestao else None)
            or (da_natureza.texto if da_natureza else None)
            or p.texto
        ),
        nivel=p.nivel,
        tipo_resposta=p.tipo_resposta,
        tipo_dependencia=p.tipo_dependencia,
        opcoes=_opcoes(p, ctx),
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
