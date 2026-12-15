"""Os dados do ativo que o modal de registro pergunta além da classificação (protótipo HTML)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from app.dominio.classificacao import SITUACOES_DO_REGISTRO
from app.dominio.erros import Falta, RegraViolada
from app.dominio.nome_do_ativo import DESCRICAO_MINIMA
from app.dominio.perguntas import OPCOES_DO_REGISTRO, SUPORTE_INTERNO

FAMILIA_MINIMA = 2
FAMILIA_MAXIMA = 200
OUTRO_CANAL_MAXIMO = 200
TECNOLOGIAS_MAXIMO = 2000
#: Como pedir acesso ou suporte: pelo ServiceNow (com o código na CMDB) ou por outro canal.
CANAIS_DE_ACESSO = frozenset({"servicenow", "outros"})

OU_NAO_SEI = " ou marque Não sei."
FALTA_DESCRICAO = f"Descreva o que ele faz, com ao menos {DESCRICAO_MINIMA} caracteres."
FALTA_SITUACAO = "Escolha o status do ativo na lista: ele ainda está sem resposta."
FALTA_FAMILIA = "Informe a família do produto" + OU_NAO_SEI
FALTA_NATUREZA_DECLARADA = "Escolha o tipo declarado" + OU_NAO_SEI
FALTA_FORNECEDOR = "Informe o fornecedor" + OU_NAO_SEI
FALTA_TORRE = "Escolha a torre" + OU_NAO_SEI
FALTA_LIDER = "Escolha o líder da torre" + OU_NAO_SEI
FALTA_N2 = "Escolha o N2 da torre" + OU_NAO_SEI
#: Na torre dos BPs o BP toma o lugar do N2, no mesmo campo `n2`.
FALTA_BP_DA_TORRE = "Escolha o BP da torre" + OU_NAO_SEI
#: D6: o Owner não aceita "Não sei".
FALTA_OWNER = "Escolha o Owner do ativo."
FALTA_TECNICO = "Escolha o responsável técnico" + OU_NAO_SEI
FALTA_BP = "Escolha o BP de negócio, marque que não se aplica" + OU_NAO_SEI
FALTA_NEGOCIO = "Escolha o responsável de negócio, marque que não se aplica" + OU_NAO_SEI
FALTA_CRITICIDADE = "Escolha a criticidade" + OU_NAO_SEI
FALTA_TOLERANCIA = "Escolha a tolerância à parada" + OU_NAO_SEI
FALTA_FUNCOES = "Escolha ao menos uma função de negócio no Mapa de Capabilities" + OU_NAO_SEI
FALTA_GESTAO = "Escolha o modelo de gestão" + OU_NAO_SEI
FALTA_ACESSO = (
    "Diga como pedir acesso ou suporte, pelo ServiceNow ou por outro canal," + OU_NAO_SEI
)
FALTA_ONDE_RODA = "Diga onde ele roda" + OU_NAO_SEI
FALTA_EMPRESA = "Informe qual empresa terceira dá suporte" + OU_NAO_SEI


def conferir_textos(
    *,
    familia: str | None = None,
    acesso_canal: str | None = None,
    acesso_outro_canal: str | None = None,
    tecnologias_texto: str | None = None,
) -> None:
    """Confere formato e tamanho dos dados do registro (família, canal de acesso, tecnologias).

    Só confere o que veio preenchido: o vazio é falta, e quem cobra a falta é `faltas_do_registro`.

    Raises:
        RegraViolada: texto curto ou longo demais, ou canal fora da lista.
    """
    familia = (familia or "").strip()
    if familia and not FAMILIA_MINIMA <= len(familia) <= FAMILIA_MAXIMA:
        raise RegraViolada(
            f"Informe a família do produto com {FAMILIA_MINIMA} a {FAMILIA_MAXIMA} caracteres."
        )
    if acesso_canal is not None and acesso_canal not in CANAIS_DE_ACESSO:
        raise RegraViolada("Escolha como pedir acesso entre as opções da lista.")
    if len((acesso_outro_canal or "").strip()) > OUTRO_CANAL_MAXIMO:
        raise RegraViolada(f"Descreva o canal em até {OUTRO_CANAL_MAXIMO} caracteres.")
    if len((tecnologias_texto or "").strip()) > TECNOLOGIAS_MAXIMO:
        raise RegraViolada(
            f"Descreva as tecnologias de base em até {TECNOLOGIAS_MAXIMO} caracteres."
        )


def conferir_nao_se_aplica(escolhido: object, nao_se_aplica: bool, frase: str) -> None:
    """Recusa a pessoa (ou o BP) escolhida junto com "não se aplica" (exclusivo, um ou outro).

    Args:
        escolhido: o id que fica gravado depois da edição; nulo é "ninguém".
        nao_se_aplica: a marca que fica gravada depois da edição.
        frase: a mensagem da recusa.
    Raises:
        RegraViolada: os dois ao mesmo tempo.
    """
    if escolhido is not None and nao_se_aplica:
        raise RegraViolada(frase)


@dataclass(frozen=True)
class RegistroParaConferir:
    """Reúne o que o registro novo precisa trazer (exigência, conferência, obrigatório).

    Já vem com o que só o banco sabe: se a torre tem líder e N2.
    """

    familia: str | None
    natureza_declarada: str | None
    fornecedor: str | None
    torre_id: str | None
    lider_da_torre_id: object | None
    #: A torre escolhida tem algum líder cadastrado.
    torre_tem_lider: bool
    n2_id: str | None
    #: A torre escolhida tem algum N2.
    torre_tem_n2: bool
    owner: bool
    #: O responsável técnico veio, pela lista ou pelo e-mail do diretório.
    tecnico: bool
    bp_n2_id: str | None
    bp_nao_se_aplica: bool
    negocio: bool
    negocio_nao_se_aplica: bool
    criticidade: str | None
    tolerancia: str | None
    #: Veio ao menos uma função de negócio.
    funcoes: bool
    #: As funções se aplicam: o componente técnico não as tem.
    pede_funcoes: bool
    #: O modelo de gestão que vale: o fixo da natureza, o escolhido, ou `ns` ("Não sei").
    gestao: str | None
    acesso_canal: str | None
    #: Onde roda veio no registro, ou é herdado do sistema principal ou da plataforma.
    onde_roda: bool
    #: A resposta da o2 e o complemento (a empresa terceira); nulos quando não vieram.
    suporte: str | None
    empresa_terceira: str | None
    #: As marcas "Não sei" que valem (`nao_sei.marcas_que_valem`).
    nao_sei: frozenset[str] = field(default_factory=frozenset)
    #: A torre escolhida é a dos BPs: o BP toma o lugar do N2 e o BP de negócio não se aplica.
    torre_dos_bps: bool = False


def suporte_por_terceiro(suporte: str | None) -> bool:
    """Diz se a o2 escolhida pede a empresa terceira (terceirizado, AMS, fornecedor, misto).

    Só as opções do registro contam: um valor antigo do catálogo, ou fora da lista, não cobra
    a empresa (a recusa da lista vem depois, com a frase dela).
    """
    return suporte in OPCOES_DO_REGISTRO["o2"] and suporte != SUPORTE_INTERNO


def texto_dado(valor: str | None) -> bool:
    """Diz se o texto veio preenchido, sem contar os espaços (vazio, em branco, informado)."""
    return bool((valor or "").strip())


#: A ordem dos campos no modal de registro: as faltas saem nela (Revisão, 422).
ORDEM_DO_MODAL = (
    "respostas_do_registro",
    "produto",
    "descricao",
    "situacao",
    "familia",
    "natureza_declarada",
    "fornecedor",
    "torre",
    "lider_da_torre",
    "n2",
    "owner",
    "responsavel_tecnico",
    "bp",
    "responsavel_negocio",
    "criticidade",
    "tolerancia",
    "funcoes",
    "modelo_gestao",
    "empresa_terceira",
    "acesso_canal",
    "onde_roda",
)


def na_ordem_do_modal(faltas: Iterable[Falta]) -> list[Falta]:
    """Põe as faltas na ordem do modal, uma por campo (ordenar, Revisão, 422).

    Returns:
        A primeira falta de cada campo, na ordem do modal; campo fora dela vai ao fim.
    """
    por_campo: dict[str | None, Falta] = {}
    for falta in faltas:
        por_campo.setdefault(falta.campo, falta)
    fim = len(ORDEM_DO_MODAL)
    return sorted(
        por_campo.values(),
        key=lambda f: ORDEM_DO_MODAL.index(f.campo) if f.campo in ORDEM_DO_MODAL else fim,
    )


def faltas_da_identificacao(descricao: str | None, situacao: str | None) -> list[Falta]:
    """Lista as faltas da descrição e do status de um ativo que já existe (edição, estado final).

    O registro novo confere os dois na identificação; na edição eles valem pelo que fica
    gravado. O status `confirmar` (a carga ainda sem resposta) não é um status do registro.

    Args:
        descricao: a descrição como fica depois da edição.
        situacao: o status como fica depois da edição.
    Returns:
        As faltas, cada uma com o campo da API; vazia quando os dois estão respondidos.
    """
    faltas = []
    if len((descricao or "").strip()) < DESCRICAO_MINIMA:
        faltas.append(Falta("descricao", FALTA_DESCRICAO))
    if situacao not in SITUACOES_DO_REGISTRO:
        faltas.append(Falta("situacao", FALTA_SITUACAO))
    return faltas


def faltas_do_registro(r: RegistroParaConferir) -> list[Falta]:
    """Lista todos os dados obrigatórios que faltam no registro (faltas, pendências, Revisão).

    A ordem é a do modal: Identificação, Responsáveis, Criticidade, Funções, Suporte e
    Tecnologia. Cada campo da lista do "Não sei" vale respondido com o valor ou com a marca;
    o Owner só com o valor; a gestão aceita o `ns`, que manda o ativo à fila. A
    pré-checagem da Revisão e o envio chamam esta mesma regra.

    Returns:
        As faltas, cada uma com o campo da API e a frase; vazia quando nada falta.
    """
    terceiro = suporte_por_terceiro(r.suporte)
    respondidos = (
        ("familia", texto_dado(r.familia), FALTA_FAMILIA),
        ("natureza_declarada", bool(r.natureza_declarada), FALTA_NATUREZA_DECLARADA),
        ("fornecedor", texto_dado(r.fornecedor), FALTA_FORNECEDOR),
        ("torre", bool(r.torre_id), FALTA_TORRE),
        ("lider_da_torre", not r.torre_tem_lider or r.lider_da_torre_id is not None, FALTA_LIDER),
        (
            "n2",
            not r.torre_tem_n2 or bool(r.n2_id),
            FALTA_BP_DA_TORRE if r.torre_dos_bps else FALTA_N2,
        ),
        ("owner", r.owner, FALTA_OWNER),
        ("responsavel_tecnico", r.tecnico, FALTA_TECNICO),
        ("bp", r.torre_dos_bps or bool(r.bp_n2_id) or r.bp_nao_se_aplica, FALTA_BP),
        ("responsavel_negocio", r.negocio or r.negocio_nao_se_aplica, FALTA_NEGOCIO),
        ("criticidade", bool(r.criticidade), FALTA_CRITICIDADE),
        ("tolerancia", bool(r.tolerancia), FALTA_TOLERANCIA),
        ("funcoes", not r.pede_funcoes or r.funcoes, FALTA_FUNCOES),
        ("modelo_gestao", bool(r.gestao), FALTA_GESTAO),
        ("empresa_terceira", not terceiro or texto_dado(r.empresa_terceira), FALTA_EMPRESA),
        ("acesso_canal", bool(r.acesso_canal), FALTA_ACESSO),
        ("onde_roda", r.onde_roda, FALTA_ONDE_RODA),
    )
    return [
        Falta(campo, frase)
        for campo, ok, frase in respondidos
        if not ok and campo not in r.nao_sei
    ]
