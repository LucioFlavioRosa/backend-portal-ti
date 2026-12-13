"""Os dados do ativo que o modal de registro pergunta além da classificação (protótipo HTML)."""

from __future__ import annotations

from dataclasses import dataclass

from app.dominio.erros import RegraViolada
from app.dominio.perguntas import OPCOES_DO_REGISTRO, SUPORTE_INTERNO

FAMILIA_MINIMA = 2
FAMILIA_MAXIMA = 200
OUTRO_CANAL_MAXIMO = 200
TECNOLOGIAS_MAXIMO = 2000
#: Como pedir acesso ou suporte: pelo ServiceNow (com o código na CMDB) ou por outro canal.
CANAIS_DE_ACESSO = frozenset({"servicenow", "outros"})

FALTA_FAMILIA = "Informe a família do produto."
FALTA_FORNECEDOR = "Informe o fornecedor."
FALTA_TORRE = "Escolha a torre."
FALTA_LIDER = "Escolha o líder da torre."
FALTA_N2 = "Escolha o N2 da torre."
FALTA_OWNER = "Escolha o owner do ativo."
FALTA_BP = "Escolha o BP de negócio ou marque que não se aplica."
FALTA_NEGOCIO = "Escolha o responsável de negócio ou marque que não se aplica."
FALTA_ACESSO = "Diga como pedir acesso ou suporte: pelo ServiceNow ou por outro canal."
FALTA_ONDE_RODA = "Diga onde ele roda."
FALTA_EMPRESA = "Informe qual empresa terceira dá suporte."


def conferir_textos(
    *,
    familia: str | None = None,
    acesso_canal: str | None = None,
    acesso_outro_canal: str | None = None,
    tecnologias_texto: str | None = None,
) -> None:
    """Confere formato e tamanho dos dados do registro (família, canal de acesso, tecnologias).

    Só confere o que veio preenchido: o vazio é falta, e quem cobra a falta é `falta_no_registro`.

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
    fornecedor: str | None
    torre_id: str | None
    lider_da_torre_id: object | None
    #: A torre escolhida tem algum líder cadastrado.
    torre_tem_lider: bool
    n2_id: str | None
    #: A torre escolhida tem algum N2.
    torre_tem_n2: bool
    owner: bool
    bp_n2_id: str | None
    bp_nao_se_aplica: bool
    negocio: bool
    negocio_nao_se_aplica: bool
    acesso_canal: str | None
    #: Onde roda veio no registro, ou é herdado do sistema principal ou da plataforma.
    onde_roda: bool
    #: A resposta da o2 e o complemento (a empresa terceira); nulos quando não vieram.
    suporte: str | None
    empresa_terceira: str | None


def suporte_por_terceiro(suporte: str | None) -> bool:
    """Diz se a o2 escolhida pede a empresa terceira (terceirizado, AMS, fornecedor, misto).

    Só as opções do registro contam: um valor antigo do catálogo, ou fora da lista, não cobra
    a empresa (a recusa da lista vem depois, com a frase dela).
    """
    return suporte in OPCOES_DO_REGISTRO["o2"] and suporte != SUPORTE_INTERNO


def falta_no_registro(r: RegistroParaConferir) -> str | None:
    """Diz o primeiro dado obrigatório que falta no registro novo (exigência, obrigatório, falta).

    A ordem é a do modal: Identificação, Responsáveis, Suporte e Tecnologia.

    Returns:
        A frase para quem registra, ou nulo quando nada falta.
    """
    terceiro = suporte_por_terceiro(r.suporte)
    respondido = (
        (bool((r.familia or "").strip()), FALTA_FAMILIA),
        (bool((r.fornecedor or "").strip()), FALTA_FORNECEDOR),
        (bool(r.torre_id), FALTA_TORRE),
        (not r.torre_tem_lider or r.lider_da_torre_id is not None, FALTA_LIDER),
        (not r.torre_tem_n2 or bool(r.n2_id), FALTA_N2),
        (r.owner, FALTA_OWNER),
        (bool(r.bp_n2_id) or r.bp_nao_se_aplica, FALTA_BP),
        (r.negocio or r.negocio_nao_se_aplica, FALTA_NEGOCIO),
        (not terceiro or bool((r.empresa_terceira or "").strip()), FALTA_EMPRESA),
        (bool(r.acesso_canal), FALTA_ACESSO),
        (r.onde_roda, FALTA_ONDE_RODA),
    )
    return next((frase for ok, frase in respondido if not ok), None)
