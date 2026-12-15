"""O "Não sei" dos campos do registro: a lista fechada e as regras da marca (D2, D6, D7, D16).

"Não sei" é resposta de uma pessoa, não falta de resposta: fica gravado em
`ativo.campos_nao_sei`, com quem e quando na trilha. O campo nunca guarda o valor e a marca
juntos: responder tira a marca, e marcar "Não sei" tira o valor (Q3).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from app.dominio.erros import RegraViolada

#: Os códigos que aceitam "Não sei", na ordem do modal. A 0053 confere a mesma lista no banco.
CAMPOS_COM_NAO_SEI = (
    "familia",
    "natureza_declarada",
    "fornecedor",
    "torre",
    "lider_da_torre",
    "n2",
    "responsavel_tecnico",
    "bp",
    "responsavel_negocio",
    "criticidade",
    "tolerancia",
    "funcoes",
    "empresa_terceira",
    "acesso_canal",
    "onde_roda",
)
#: Os nomes de gente de cada código, para as frases.
ROTULO = {
    "familia": "a família do produto",
    "natureza_declarada": "o tipo declarado",
    "fornecedor": "o fornecedor",
    "torre": "a torre",
    "lider_da_torre": "o líder da torre",
    "n2": "o N2 da torre",
    "responsavel_tecnico": "o responsável técnico",
    "bp": "o BP de negócio",
    "responsavel_negocio": "o responsável de negócio",
    "criticidade": "a criticidade",
    "tolerancia": "a tolerância à parada",
    "funcoes": "as funções de negócio",
    "empresa_terceira": "a empresa terceira do suporte",
    "acesso_canal": "como pedir acesso ou suporte",
    "onde_roda": "onde ele roda",
}
#: D6: o que o back precisa de verdade, e por que não aceita "Não sei".
CAMPOS_SEM_NAO_SEI = {
    "nome": "O nome não aceita “Não sei”: é ele que identifica o ativo.",
    "descricao": "A descrição não aceita “Não sei”: diga em poucas palavras o que ele faz.",
    "situacao": "O status não aceita “Não sei”: escolha um status da lista.",
    "produto": (
        "O produto digital não aceita “Não sei”: a classificação depende dele. "
        "Responda sim ou não."
    ),
    "owner": "O Owner não aceita “Não sei”: é quem edita a ficha e aprova o selo.",
}
#: A torre em "Não sei" dispensa o líder e o N2 (D7): sem torre, eles não se aplicam.
DISPENSADOS_PELA_TORRE = frozenset({"lider_da_torre", "n2"})
#: D16: o "Não sei" do modelo de gestão, como o da régua, manda o ativo à fila de
#: classificação. Vai em `modelo_gestao`, não na lista: é a falta de gestão, com destino.
GESTAO_NAO_SEI = "ns"
CAMPO_DAS_MARCAS = "campos_nao_sei"


def conferir_marcas(marcas: Iterable[str], respondidos: Mapping[str, bool]) -> None:
    """Confere as marcas "Não sei" do pedido (lista fechada, repetição, valor junto, D6).

    Args:
        marcas: os códigos de `campos_nao_sei`, como vieram.
        respondidos: para cada código da lista, se o pedido também traz um valor (no BP e no
            responsável de negócio, o "não se aplica" conta como valor).
    Raises:
        RegraViolada: código que não aceita "Não sei" (com o campo dele), código fora da
            lista ou repetido (com o campo `campos_nao_sei`), ou valor e marca no mesmo campo.
    """
    marcas = list(marcas)
    for codigo in marcas:
        if codigo in CAMPOS_SEM_NAO_SEI:
            raise RegraViolada(CAMPOS_SEM_NAO_SEI[codigo], campo=codigo)
        if codigo not in ROTULO:
            raise RegraViolada(
                "Só os campos que mostram “Não sei” aceitam essa resposta.",
                campo=CAMPO_DAS_MARCAS,
            )
    if len(set(marcas)) != len(marcas):
        raise RegraViolada("Marque “Não sei” uma vez só em cada campo.", campo=CAMPO_DAS_MARCAS)
    for codigo in marcas:
        if respondidos.get(codigo):
            raise RegraViolada(
                f"Informe {ROTULO[codigo]} ou marque Não sei, não os dois.", campo=codigo
            )


def marcas_que_valem(marcas: Iterable[str], *, herda_onde_roda: bool) -> frozenset[str]:
    """Tira as marcas que outra regra torna sem efeito (torre em Não sei, herança, gravar).

    Args:
        marcas: os códigos já conferidos por `conferir_marcas`.
        herda_onde_roda: o ativo roda dentro de outro sistema ou numa plataforma, e herda
            dele onde roda: a herança vence a marca.
    Returns:
        As marcas que ficam gravadas.
    """
    valem = set(marcas)
    if "torre" in valem:
        valem -= DISPENSADOS_PELA_TORRE
    if herda_onde_roda:
        valem.discard("onde_roda")
    return frozenset(valem)


def gestao_respondida(codigo: str | None) -> str | None:
    """Dá o modelo de gestão respondido, sem o "Não sei" (gestão, fila, D16).

    Returns:
        O código escolhido; nulo sem resposta ou com `ns`.
    """
    return None if codigo == GESTAO_NAO_SEI else codigo


def sem_as_respondidas(marcas: Iterable[str], respondidos: Iterable[str]) -> list[str]:
    """Tira a marca dos campos que acabaram de ser respondidos (responder tira o Não sei).

    Args:
        marcas: as marcas gravadas no ativo.
        respondidos: os códigos que receberam valor agora.
    Returns:
        As marcas que ficam, na ordem da lista fechada.
    """
    fora = set(respondidos)
    return [c for c in CAMPOS_COM_NAO_SEI if c in set(marcas) - fora]
