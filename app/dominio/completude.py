"""Situação dos campos da Camada 1 e completude da ficha (§5.1 e §5.3 das regras)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from app.dominio.catalogo import regra_de_tecnologia
from app.dominio.dados_do_registro import suporte_por_terceiro
from app.dominio.nao_sei import DISPENSADOS_PELA_TORRE
from app.dominio.perguntas import ContextoDoAtivo

OK = "ok"
PROPOSTA = "proposta"
FALTA = "falta"
NAO_SE_APLICA = "na"
#: Fora da completude e sem "Faltando" (refinamento de campos, §6.1): a CMDB, como pedir
#: acesso, e o que veio do registro, que aparece só para edição.
OPCIONAL = "opcional"
#: A pessoa respondeu "Não sei" (`ativo.campos_nao_sei`): pesa 0 e fica pendente, como a falta.
NAO_SEI_NO_CAMPO = "nao_sei"

#: Proposta vale meio: alguém ainda precisa confirmar.
_PESO = {OK: 1.0, PROPOSTA: 0.5, FALTA: 0.0, NAO_SEI_NO_CAMPO: 0.0}
GESTOES_FORA_DA_TI = frozenset({"fornecedor", "isolada"})
#: O texto gravado quando a pessoa responde "Não sei" (`dominio.respostas.NAO_SEI`).
NAO_SEI = "Não sei"


def respondida(valor: str | None) -> bool:
    """"Não sei" deixa de contar como respondida (refinamento de campos, §6.3): vale 0 e
    continua nas pendências como "Não sei"."""
    return bool(valor) and valor != NAO_SEI


def respondidas_da_ficha(
    gravadas: Mapping[str, str | None], calculadas: Mapping[str, str | None]
) -> set[str]:
    """As respondidas: o valor gravado, ou o calculado das dependências. O "Não sei" gravado
    vence o calculado: a pessoa disse que não sabe, e a pergunta segue pendente."""
    nao_sei = {p for p, v in gravadas.items() if v == NAO_SEI}
    return {p for p, v in gravadas.items() if respondida(v)} | {
        p for p, t in calculadas.items() if t and p not in nao_sei
    }


#: Sete campos contam na completude quando aplicáveis: os seis do §6.1 do refinamento de
#: campos e as funções de negócio (Para que serve).
NATUREZAS_SEM_TECNOLOGIAS = frozenset({"modulo", "extensao", "dados"})


def campos_aplicaveis_da_camada_1(
    ctx: ContextoDoAtivo, *, com_tecnologias: bool = True
) -> tuple[str, ...]:
    """Lista os campos da Camada 1 que contam no ativo (aplicáveis, completude, total de campos).

    O que fica fora: responsável de negócio e funções no componente; tecnologias de base no SaaS,
    no módulo, na extensão, nos dados e no low-code (vêm do sistema principal ou da plataforma).

    Args:
        com_tecnologias: falso tira "tecnologias" de todo ativo (`tecnologias_na_completude`).
    """
    so_saas = set(ctx.hospedagens) == {"saas"}
    low_code = ctx.natureza == "desenvolvida" and ctx.quem == "area"
    sem_tecnologias = (
        not com_tecnologias or so_saas or low_code or ctx.natureza in NATUREZAS_SEM_TECNOLOGIAS
    )
    return tuple(
        campo
        for campo, vale in (
            ("responsavel_tecnico", True),
            ("responsavel_negocio", ctx.natureza != "componente"),
            ("funcoes", ctx.natureza != "componente"),
            ("n2", True),
            ("criticidade", True),
            ("tolerancia", True),
            ("tecnologias", not sem_tecnologias),
        )
        if vale
    )


#: Nome e quem responde cada campo da Camada 1 (`perguntas.json`, `camada_1_campos`).
CAMPOS_DA_CAMADA_1 = {
    "o_que_faz": ("Descrição", "Responsável técnico"),
    "responsavel_tecnico": ("Responsável técnico", "Gestor da torre"),
    "cmdb": ("Código na CMDB", "Responsável técnico"),
    "acesso_suporte": ("Link para pedir acesso ou suporte", "Responsável técnico"),
    "n2": ("N2 da torre e Responsável do N2", "Gestor da torre"),
    "situacao": ("Status", "Responsável técnico"),
    "funcoes": ("Para que serve (funções de negócio)", "Responsável de negócio"),
    "onde_roda": ("Onde roda", "Responsável técnico"),
    "responsavel_negocio": ("Responsável de negócio", "Gestor da torre"),
    "criticidade": ("Criticidade", "Responsável de negócio"),
    "tolerancia": ("Tolerância à parada", "Responsável de negócio"),
    "tecnologias": ("Tecnologias de base", "Responsável técnico"),
    "ferramenta_da_automacao": ("Ferramenta da automação", "Responsável técnico"),
    "familia": ("Família do produto", "Responsável técnico"),
    "fornecedor": ("Fornecedor", "Responsável técnico"),
    "torre": ("Torre", "Gestor da torre"),
    "lider_da_torre": ("Líder da torre", "Gestor da torre"),
    "owner": ("Owner", "Gestor da torre"),
    "bp": ("BP de negócio", "Gestor da torre"),
    "acesso_canal": ("Como pedir acesso ou suporte", "Responsável técnico"),
    "empresa_terceira": ("Empresa terceira do suporte", "Responsável técnico"),
    "natureza_declarada": ("Tipo declarado", "Responsável técnico"),
}
NOME_DO_N2_NA_TORRE_DOS_BPS = "BP da torre e Responsável do BP"
#: Os dados que o modal de registro pergunta: contam em todo sistema, menos
#: quando não se aplicam (líder em torre sem líder, empresa terceira no suporte interno).
CAMPOS_DO_REGISTRO_NA_COMPLETUDE = (
    "familia",
    "fornecedor",
    "torre",
    "lider_da_torre",
    "owner",
    "bp",
    "acesso_canal",
    "empresa_terceira",
)


@dataclass(frozen=True)
class PaisagemDoAtivo:
    natureza: str | None = None
    gestao: str | None = None
    #: Quem construiu (`respostas_do_registro.quem`): separa o low-code.
    quem: str | None = None
    descricao: str | None = None
    responsavel_tecnico: str | None = None
    #: O owner do N2 vale como proposta de responsável técnico fora da TI.
    owner: str | None = None
    cmdb: str | None = None
    acesso_suporte: str | None = None
    n2: str | None = None
    situacao: str | None = None
    funcoes_confirmadas: bool = False
    tem_funcoes: bool = False
    hospedagem_confirmada: bool = False
    #: Onde roda sugerido pela varredura e não confirmado: vale proposta (§15.2).
    hospedagem_da_varredura: bool = False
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
    #: `tecnologias_na_completude` da configuração: falso, "tecnologias" não se aplica.
    tecnologias_na_completude: bool = True
    # Os dados do modal de registro.
    familia: str | None = None
    #: `respostas_do_registro.fornecedor`.
    fornecedor: str | None = None
    torre: str | None = None
    lider_da_torre: str | None = None
    #: A torre tem algum líder cadastrado: sem ele, o líder não se aplica.
    torre_tem_lider: bool = False
    owner_do_registro: str | None = None
    bp: str | None = None
    bp_nao_se_aplica: bool = False
    responsavel_negocio_nao_se_aplica: bool = False
    acesso_canal: str | None = None
    #: A resposta da o2 e o complemento dela (a empresa terceira).
    suporte: str | None = None
    empresa_terceira: str | None = None
    #: Os campos em que a pessoa respondeu "Não sei" (`ativo.campos_nao_sei`).
    nao_sei: frozenset[str] = frozenset()
    #: A torre do ativo é a dos BPs: o BP toma o lugar do N2; o BP de negócio não se aplica.
    torre_dos_bps: bool = False


def nome_do_campo(chave: str, p: PaisagemDoAtivo) -> str:
    """Dá o nome de gente do campo da Camada 1; na torre dos BPs o N2 vira BP (rótulo, texto).

    Args:
        chave: o código do campo em `CAMPOS_DA_CAMADA_1`.
        p: a paisagem do ativo, que diz se a torre é a dos BPs.
    """
    if chave == "n2" and p.torre_dos_bps:
        return NOME_DO_N2_NA_TORRE_DOS_BPS
    return CAMPOS_DA_CAMADA_1[chave][0]


def _aplicaveis(p: PaisagemDoAtivo) -> tuple[str, ...]:
    return campos_aplicaveis_da_camada_1(_contexto(p), com_tecnologias=p.tecnologias_na_completude)


def _contexto(p: PaisagemDoAtivo) -> ContextoDoAtivo:
    return ContextoDoAtivo(natureza=p.natureza, quem=p.quem, hospedagens=p.hospedagens)


def _responsavel_tecnico(p: PaisagemDoAtivo) -> str:
    if p.responsavel_tecnico:
        return OK
    return PROPOSTA if p.gestao in GESTOES_FORA_DA_TI and p.owner else FALTA


def _tecnologias(p: PaisagemDoAtivo) -> str:
    if (
        "tecnologias" not in _aplicaveis(p)
        or not regra_de_tecnologia(p.natureza, p.hospedagens).aplica
    ):
        return NAO_SE_APLICA
    ligadas = [o for o in p.origens_das_tecnologias if o != "exemplo"]
    if not ligadas:
        return FALTA
    return OK if "pessoa" in ligadas else PROPOSTA


def _preenchido(valor: object) -> str:
    return OK if valor else FALTA


def _opcional(valor: object) -> str:
    return OK if valor else OPCIONAL


def situacao_dos_campos(p: PaisagemDoAtivo) -> dict[str, str]:
    """Os campos de triagem não entram: eles são da classificação.

    Sem as caixas "Confirmo onde ele roda" e "Confirmo as funções" (§6.1 do refinamento):
    salvar o campo confirma, e o que veio do registro não fica "Faltando".
    """
    componente = p.natureza == "componente"
    return {
        "o_que_faz": _opcional(p.descricao),
        "responsavel_tecnico": _responsavel_tecnico(p),
        "cmdb": NAO_SE_APLICA if p.gestao == "isolada" else _opcional(p.cmdb),
        "acesso_suporte": _opcional(p.acesso_suporte),
        "n2": _preenchido(p.n2),
        "situacao": OPCIONAL if p.situacao == "confirmar" else OK,
        "funcoes": NAO_SE_APLICA if componente else _preenchido(p.tem_funcoes),
        # A exceção do que veio do registro: "A confirmar" é pendência.
        "onde_roda": (
            PROPOSTA if p.hospedagem_da_varredura else FALTA if "confirmar" in p.hospedagens else OK
        ),
        "responsavel_negocio": (
            NAO_SE_APLICA
            if componente
            else _preenchido(p.responsavel_negocio or p.responsavel_negocio_nao_se_aplica)
        ),
        "criticidade": (
            PROPOSTA
            if p.criticidade and p.criticidade_origem == "derivada"
            else _preenchido(p.criticidade)
        ),
        "tolerancia": _preenchido(p.tolerancia),
        "tecnologias": _tecnologias(p),
        "ferramenta_da_automacao": (
            _opcional(p.ferramenta_da_automacao) if p.natureza == "automacao" else NAO_SE_APLICA
        ),
        **_dados_do_registro(p),
        # O tipo declarado só conta quando a pessoa respondeu "Não sei": aí é pendência.
        "natureza_declarada": NAO_SE_APLICA,
    } | _marcas_nao_sei(p)


def _marcas_nao_sei(p: PaisagemDoAtivo) -> dict[str, str]:
    """Dá a situação dos campos marcados "Não sei": a marca vence o vazio e a proposta.

    A torre em "Não sei" dispensa o líder e o N2, que não se aplicam até ela ser respondida.
    Na torre dos BPs o BP de negócio não se aplica, nem com a marca.
    """
    situacoes = {c: NAO_SEI_NO_CAMPO for c in p.nao_sei if c in CAMPOS_DA_CAMADA_1}
    if "torre" in p.nao_sei:
        situacoes |= dict.fromkeys(DISPENSADOS_PELA_TORRE, NAO_SE_APLICA)
    if p.torre_dos_bps:
        situacoes.pop("bp", None)
    return situacoes


def _dados_do_registro(p: PaisagemDoAtivo) -> dict[str, str]:
    """A situação dos dados do modal; "não se aplica" marcado vale como respondido."""
    terceiro = suporte_por_terceiro(p.suporte)
    return {
        "familia": _preenchido(p.familia),
        "fornecedor": _preenchido(p.fornecedor),
        "torre": _preenchido(p.torre),
        "lider_da_torre": _preenchido(p.lider_da_torre) if p.torre_tem_lider else NAO_SE_APLICA,
        "owner": _preenchido(p.owner_do_registro),
        "bp": NAO_SE_APLICA if p.torre_dos_bps else _preenchido(p.bp or p.bp_nao_se_aplica),
        "acesso_canal": _preenchido(p.acesso_canal),
        "empresa_terceira": _preenchido(p.empresa_terceira) if terceiro else NAO_SE_APLICA,
    }


def _contados(p: PaisagemDoAtivo, situacoes: dict[str, str]) -> list[str]:
    """Os aplicáveis, onde roda e os dados do modal de registro que se aplicam."""
    contam = [
        c
        for c in (
            *_aplicaveis(p),
            "onde_roda",
            *CAMPOS_DO_REGISTRO_NA_COMPLETUDE,
            "natureza_declarada",
        )
        if situacoes[c] != NAO_SE_APLICA
    ]
    return contam


def campos_em_falta(p: PaisagemDoAtivo) -> list[str]:
    situacoes = situacao_dos_campos(p)
    return [c for c in _contados(p, situacoes) if situacoes[c] in (FALTA, NAO_SEI_NO_CAMPO)]


def completude(
    p: PaisagemDoAtivo, *, obrigatorias: Iterable[str], respondidas: Iterable[str]
) -> float:
    """`respondidas` são as com valor que não é "Não sei" (`respondida`)."""
    if p.tipo != "sistema":
        return 1.0
    situacoes = situacao_dos_campos(p)
    campos = [situacoes[c] for c in _contados(p, situacoes)]
    pedidas = set(obrigatorias)
    feitas = pedidas & set(respondidas)
    total = len(campos) + len(pedidas)
    return (sum(_PESO[s] for s in campos) + len(feitas)) / total if total else 1.0
