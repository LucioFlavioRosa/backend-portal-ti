"""A torre dos BPs: a torre marcada cujos itens são lidos como BPs e que recebe ativos."""

from __future__ import annotations

from dataclasses import dataclass

BP_FORA_DA_TORRE_DOS_BPS = (
    "Escolha o BP de negócio entre os BPs da torre dos BPs. "
    "Se a torre dos BPs ainda não foi marcada, peça a um superusuário."
)
BP_DE_NEGOCIO_NAO_SE_APLICA_AQUI = (
    "O ativo da torre dos BPs não tem BP de negócio: o BP dele é o item escolhido na torre."
)
FALTA_A_TORRE_DOS_BPS = (
    "Marque primeiro a torre dos BPs: escolha a torre e marque-a como torre dos BPs."
)
BP_DA_TORRE = "Escolha um BP da torre deste ativo."
N2_DA_TORRE = "Escolha um N2 da torre deste ativo."


@dataclass(frozen=True)
class TorreDosBps:
    """A marca de agora: qual torre é a dos BPs e quais são os itens dela (BP, marca, N2).

    Sem torre marcada, `torre_id` é nulo e `itens` fica vazio.
    """

    torre_id: str | None = None
    #: Os ids dos itens da torre marcada (`n2.id`), lidos como BPs.
    itens: frozenset[str] = frozenset()

    def e_a_torre(self, torre_id: str | None) -> bool:
        """Diz se a torre é a dos BPs (marcada, recebe o BP no lugar do N2)."""
        return torre_id is not None and torre_id == self.torre_id

    def bp_que_vale(self, torre_do_ativo: str | None, bp_n2_id: str | None) -> str | None:
        """Dá o BP de negócio do ativo que ainda vale, ou nulo (sem resposta, vigente).

        O ativo da torre dos BPs não tem BP de negócio: o BP dele é o `n2_id`. O valor gravado
        que aponta para item de torre que deixou de ser a dos BPs não vale, mas não se apaga:
        volta a valer se a torre for marcada de novo.

        Args:
            torre_do_ativo: a torre em que o ativo está.
            bp_n2_id: o BP de negócio gravado no ativo.
        """
        if bp_n2_id is None or self.e_a_torre(torre_do_ativo):
            return None
        return bp_n2_id if bp_n2_id in self.itens else None

    def frase_do_item(self, torre_id: str | None) -> str:
        """Diz como a recusa chama o item da torre do ativo: BP na torre dos BPs, N2 nas outras."""
        return BP_DA_TORRE if self.e_a_torre(torre_id) else N2_DA_TORRE
