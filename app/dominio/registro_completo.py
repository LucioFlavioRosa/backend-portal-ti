"""As regras do corpo do registro completo: o que se confere antes de gravar qualquer coisa."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from app.dominio.dependencias import SEM_DADOS_COM_INTEGRACAO, SENTIDOS
from app.dominio.erros import RegraViolada
from app.dominio.perguntas import FERRAMENTA_DA_AUTOMACAO, OPCOES_DO_REGISTRO

#: RU-P8 (provisório): a plataforma em que ele roda vem em `ferramenta_id`, não como a `a3`.
PERGUNTAS_FORA_DO_REGISTRO = frozenset({FERRAMENTA_DA_AUTOMACAO.id})
PLATAFORMA_COMO_RESPOSTA = (
    "A plataforma em que ele roda vai no campo da plataforma do registro, "
    "não nas respostas da ficha."
)
#: RU-P2 (provisório): `PUT /dependencias` não tem teto; o registro aceita até este.
LIGACOES_DO_REGISTRO_MAXIMO = 50
LIGACAO_SEM_SENTIDO = "Diga se ele recebe dados do outro sistema ou envia dados para ele."
PERGUNTA_REPETIDA = "A mesma pergunta foi respondida duas vezes. Deixe uma resposta por pergunta."
#: A frase de cada pergunta de `OPCOES_DO_REGISTRO` quando a resposta é outra opção do catálogo.
FORA_DAS_OPCOES_DO_REGISTRO = {"o2": "Escolha quem dá suporte entre as opções do registro."}


def conferir_corpo(*, perguntas: Sequence[str], total_de_ligacoes: int, sem_dados: bool) -> None:
    """Confere o corpo do registro completo antes de gravar (respostas, integrações, repetição).

    Args:
        perguntas: os `pergunta_id` de `respostas_da_ficha`, na ordem em que vieram.
        total_de_ligacoes: quantas ligações de dados vieram no corpo.
        sem_dados: a marca "não troca dados com outros sistemas".
    Raises:
        RegraViolada: o corpo pede algo que nenhuma gravação aceitaria.
    """
    if len(set(perguntas)) != len(perguntas):
        raise RegraViolada(PERGUNTA_REPETIDA)
    if PERGUNTAS_FORA_DO_REGISTRO.intersection(perguntas):
        raise RegraViolada(PLATAFORMA_COMO_RESPOSTA)
    if total_de_ligacoes > LIGACOES_DO_REGISTRO_MAXIMO:
        raise RegraViolada(
            f"Informe até {LIGACOES_DO_REGISTRO_MAXIMO} integrações no registro. "
            "As demais entram depois, na ficha."
        )
    if sem_dados and total_de_ligacoes:
        raise RegraViolada(SEM_DADOS_COM_INTEGRACAO)


def conferir_opcao_do_registro(pergunta: str, valor: str | None) -> None:
    """Recusa a opção do catálogo que o modal de registro não oferece (lista do registro, o2).

    Quem chama confere antes a opção contra o catálogo, que tem a frase de valor inexistente.

    Args:
        pergunta: o `pergunta_id` da resposta.
        valor: a opção escolhida; nulo é "Não sei".
    Raises:
        RegraViolada: a opção existe no catálogo, mas não está em `OPCOES_DO_REGISTRO`.
    """
    opcoes = OPCOES_DO_REGISTRO.get(pergunta)
    if opcoes is not None and valor is not None and valor not in opcoes:
        raise RegraViolada(
            FORA_DAS_OPCOES_DO_REGISTRO.get(pergunta, "Escolha uma das opções do registro.")
        )


@dataclass(frozen=True)
class Pontas:
    """As pontas de uma ligação de dados do ativo novo (origem, destino, sentido, externo)."""

    origem_id: UUID
    destino_id: UUID | None = None
    destino_externo: str | None = None
    sentido_externo: str | None = None


def pontas_da_ligacao(
    ativo_id: UUID,
    *,
    sentido: str | None,
    destino_id: UUID | None = None,
    destino_externo: str | None = None,
) -> Pontas:
    """Monta origem e destino da ligação a partir do sentido (recebe, envia, fluxo, integração).

    Com ativo do inventário, quem envia é a origem. Com sistema externo, o ativo novo é
    sempre a origem e o sentido fica em `sentido_externo`, sem conferir aqui: quem recusa o
    sentido que falta é `conferir_ligacao`, com a frase de `PUT /dependencias`.

    Args:
        ativo_id: o ativo que está sendo registrado.
        sentido: `recebe` ou `envia`, do ponto de vista do ativo novo.
        destino_id: o outro ativo, quando ele está no inventário.
        destino_externo: o nome do outro sistema, quando ele não está no inventário.
    Returns:
        Origem e destino como a ligação é gravada; o externo leva o sentido à parte.
    Raises:
        RegraViolada: ligação com ativo do inventário sem `recebe` nem `envia`.
    """
    if destino_id is None:
        return Pontas(origem_id=ativo_id, destino_externo=destino_externo, sentido_externo=sentido)
    if sentido not in SENTIDOS:
        raise RegraViolada(LIGACAO_SEM_SENTIDO)
    if sentido == "recebe":
        return Pontas(origem_id=destino_id, destino_id=ativo_id, destino_externo=destino_externo)
    return Pontas(origem_id=ativo_id, destino_id=destino_id, destino_externo=destino_externo)
