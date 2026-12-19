"""Erros de domínio, e o que cada um pode dizer a quem.

O domínio não conhece HTTP: a camada `api` traduz para status em `app/api/erros.py`.

O corte da mensagem é pelo que ela descreve:

    o pedido      específica para todos: a pessoa já sabe o que enviou
    o sistema     específica para quem é da casa, genérica para quem é de fora
    a existência  genérica sempre, sem eco do identificador
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


class ErroDeDominio(Exception):
    """Raiz dos erros previstos. A mensagem completa vai sempre para o log."""

    def publica(self, *, externo: bool) -> str:  # noqa: ARG002
        return str(self)


@dataclass(frozen=True)
class Falta:
    """Um dado obrigatório que falta no pedido (falta, pendência do envio, campo a responder).

    Args:
        campo: o nome do campo na API, que a tela liga ao passo e ao rótulo.
        detalhe: a frase para a pessoa, que diz o que fazer.
    """

    campo: str
    detalhe: str


class RegraViolada(ErroDeDominio):
    """O pedido quebra uma regra. Vira 422.

    Args:
        campo: o campo da API que tem o problema, para a tela destacar; nulo quando a regra
            é do pedido inteiro.
        faltas: todas as faltas, na ordem da tela, quando a recusa é por dado que falta.
        dados: campos que vão junto do `detalhe` na resposta, para a tela perguntar (ex.:
            `natureza_a_escolher`).
    """

    def __init__(
        self,
        mensagem: str,
        *,
        campo: str | None = None,
        faltas: Iterable[Falta] = (),
        dados: dict[str, object] | None = None,
    ) -> None:
        super().__init__(mensagem)
        self.campo = campo
        self.faltas = tuple(faltas)
        self.dados = dados or {}

    @classmethod
    def das_faltas(cls, faltas: Iterable[Falta]) -> RegraViolada:
        """Recusa o pedido pelas faltas, com a primeira no detalhe (todas as faltas, 422).

        Args:
            faltas: ao menos uma, na ordem da tela.
        """
        faltas = tuple(faltas)
        primeira = faltas[0]
        return cls(primeira.detalhe, campo=primeira.campo, faltas=faltas)


class NaoEncontrado(ErroDeDominio):
    """Não existe ou está fora do alcance. Vira 404, com a mesma frase nos dois casos."""

    PUBLICA = "Registro não encontrado."

    def publica(self, *, externo: bool) -> str:
        return self.PUBLICA


class Conflito(ErroDeDominio):
    """O estado de agora recusa o pedido, que não tem defeito. Vira 409 (conflito, colisão).

    Args:
        dados: campos que vão junto do `detalhe` na resposta, para a tela agir (ex.:
            `ativo_existente`). Só o que quem pede já pode ver.
    """

    def __init__(self, mensagem: str, *, dados: dict[str, object] | None = None) -> None:
        super().__init__(mensagem)
        self.dados = dados or {}


class Indisponivel(ErroDeDominio):
    """Um serviço de fora não está configurado ou não respondeu. Vira 503."""


class NaoAutorizado(ErroDeDominio):
    """A operação foi recusada. Vira 403.

    `sobre_o_pedido=True` marca frase sobre o estado de quem pede, como "seu acesso
    ainda não foi liberado": específica para todos. O padrão descreve o modelo de
    permissão e fica genérico para quem é de fora.
    """

    PUBLICA = "Você não tem permissão para esta operação."

    def __init__(
        self, mensagem: str, *, sobre_o_pedido: bool = False, campo: str | None = None
    ) -> None:
        super().__init__(mensagem)
        self.sobre_o_pedido = sobre_o_pedido
        #: O campo da API que pediu o que a pessoa não pode, para a tela destacar.
        self.campo = campo
        #: A recusa de permissão é uma só: não lista faltas.
        self.faltas: tuple[Falta, ...] = ()

    def publica(self, *, externo: bool) -> str:
        if self.sobre_o_pedido or not externo:
            return str(self)
        return self.PUBLICA


class SessaoAusente(NaoAutorizado):
    """Não há sessão válida. Vira 401: o front manda a pessoa entrar."""

    def __init__(self) -> None:
        super().__init__("Sessão ausente ou expirada. Entre novamente.", sobre_o_pedido=True)
