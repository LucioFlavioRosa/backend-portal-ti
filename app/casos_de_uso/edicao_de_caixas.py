"""O que toda caixa editável na página repete: versão, ordem, carimbo e remoção da vazia.

Serve às caixas da Organização (torre, N2, líder) e às do Mapa de funções (divisão e
subdivisão): todas têm `versao`, `atualizado_em` e, as que se ordenam, `ordem`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.dominio.erros import Conflito, NaoEncontrado
from app.dominio.organizacao import o_que_impede_remover
from app.esquemas.organizacao import Movimento

ALGUEM_ALTEROU = (
    "Alguém alterou este cadastro enquanto você editava. "
    "Recarregue a página e confira antes de salvar."
)


def para_editar(sessao: Session, tabela, id, versao: int):  # noqa: ANN001, ANN202
    """Trava a caixa e confere a versão lida (editar, versão otimista, concorrência).

    A trava de linha fecha a corrida entre conferir a versão e gravar.

    Raises:
        NaoEncontrado: a caixa não existe.
        Conflito: a versão lida está desatualizada.
    """
    registro = sessao.get(tabela, id, with_for_update=True)
    if registro is None:
        raise NaoEncontrado("Registro não encontrado.")
    if registro.versao != versao:
        raise Conflito(ALGUEM_ALTEROU)
    return registro


def proxima_ordem(sessao: Session, maior) -> int:  # noqa: ANN001
    """Diz a posição depois da última da fila (ordem, fim da lista, posição nova).

    Args:
        maior: a consulta do `max(ordem)` da fila; fila vazia dá 1.
    """
    return (sessao.scalar(maior) or 0) + 1


def contar(sessao: Session, consulta) -> int:  # noqa: ANN001
    """Executa uma contagem; nulo vira zero (quantos, total)."""
    return sessao.scalar(consulta) or 0


def remover_vazia(  # noqa: PLR0913
    sessao: Session,
    registro,  # noqa: ANN001
    quem: str,
    *,
    chegou: str = "um sistema",
    contagem_na_resposta: bool = False,
    rotulos: Mapping[str, tuple[str, str]] | None = None,
    **ligados: int,
) -> None:
    """Apaga a caixa sem nada ligado; com algo ligado, recusa dizendo quanto (excluir, apagar).

    Args:
        quem: o sujeito da frase, "Esta torre", "Esta subdivisão".
        chegou: o que se ligou na corrida entre contar e apagar, "um sistema", "um ativo".
        contagem_na_resposta: põe a contagem de cada coisa no corpo do 409 (`{"ativos": 2}`).
        rotulos: singular e plural de cada chave de `ligados`; sem ele, os da Organização.
        ligados: a contagem de cada coisa ligada.
    Raises:
        Conflito: algo ligado.
    """
    impedimento = o_que_impede_remover(quem, rotulos, **ligados)
    if impedimento:
        dados = {chave: n for chave, n in ligados.items() if n} if contagem_na_resposta else None
        raise Conflito(impedimento, dados=dados)
    try:
        with sessao.begin_nested():
            sessao.delete(registro)
            sessao.flush()
    except IntegrityError as erro:
        # Alguém ligou algo entre a contagem e a remoção.
        raise Conflito(f"{quem} acabou de receber {chegou}. Recarregue a página.") from erro


def trocar_com_a_vizinha(  # noqa: PLR0913
    sessao: Session,
    tabela,
    filtro,
    ordem,
    id: str,
    movimento: Movimento,  # noqa: ANN001
) -> None:
    """Troca a caixa de lugar com a vizinha e renumera a fila de 1 a n (ordenar, mover).

    Renumerar desfaz o empate e o buraco que cadastro e remoção deixam. As irmãs se
    travam em ordem de id: duas pessoas movendo a mesma fila esperam uma pela outra.

    Args:
        filtro: a condição que separa a fila (as irmãs) da caixa.
        ordem: as colunas que dão a ordem de hoje.
    Raises:
        NaoEncontrado: a caixa saiu da fila antes da troca.
    """
    # `populate_existing`: a caixa já lida nesta sessão volta com a ordem e a versão gravadas
    # por quem tinha a trava antes.
    travadas = sessao.scalars(
        select(tabela)
        .where(filtro)
        .order_by(tabela.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    fila = sorted(travadas, key=lambda x: tuple(getattr(x, c.key) for c in ordem))
    i = next((n for n, x in enumerate(fila) if x.id == id), None)
    if i is None:
        raise NaoEncontrado("Esta caixa acabou de ser removida. Recarregue a página.")
    j = i - 1 if movimento.direcao == "anterior" else i + 1
    if not 0 <= j < len(fila):
        return
    fila[i], fila[j] = fila[j], fila[i]
    trocadas = {fila[i].id, fila[j].id}
    for posicao, x in enumerate(fila, start=1):
        # As duas trocadas mudam de lugar mesmo quando o número de uma não muda (fila
        # que começava em 0); as outras, só quando o número muda.
        if x.ordem != posicao or x.id in trocadas:
            x.ordem = posicao
            carimbar(x)
    sessao.flush()


def carimbar(registro) -> None:  # noqa: ANN001
    """Soma 1 na versão da caixa e marca a hora da edição (versão, carimbo)."""
    registro.versao += 1
    registro.atualizado_em = datetime.now(UTC)
