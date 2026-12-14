"""O perfil que vem dos grupos do Entra ID (etapa GRP, `PERFIS-E-PERMISSOES.md` §8).

Com `PERFIS_PELO_ENTRA` ligado, quem manda no perfil é o Entra: cada perfil tem um grupo, e
a tela de Acessos só mostra. A exceção é o externo de domínio que não é parceiro da Aegea,
que segue o fluxo manual: o superusuário concede o perfil, com prazo, pelo portal.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.dominio.erros import Conflito
from app.dominio.identidade import Perfil

#: A recusa do `PUT /acessos/{id}` com o modo ligado (CA-292).
FRASE_DO_PERFIL_PELO_ENTRA = (
    "O perfil vem do grupo do Entra: peça a mudança a quem administra o Entra."
)


@dataclass(frozen=True, slots=True)
class GruposDosPerfis:
    """Os grupos do Entra de cada perfil e os domínios de parceiros (configuração do modo).

    Um grupo nulo ou vazio não casa com ninguém.
    """

    superusuario: str | None
    owner: str | None
    comum: str | None
    #: Em minúsculas. Vazio (D1, até o cliente informar): todo externo segue o fluxo manual.
    dominios_de_parceiros: frozenset[str] = frozenset()

    def em_ordem(self) -> tuple[tuple[Perfil, str | None], ...]:
        """Os perfis do maior para o menor, cada um com o seu grupo."""
        return (
            (Perfil.SUPERUSUARIO, self.superusuario),
            (Perfil.OWNER, self.owner),
            (Perfil.COMUM, self.comum),
        )

    def ids(self) -> tuple[str, ...]:
        """Os ids dos grupos configurados, sem repetir (os que se perguntam à Graph)."""
        vistos: list[str] = []
        for _, grupo in self.em_ordem():
            if grupo and grupo not in vistos:
                vistos.append(grupo)
        return tuple(vistos)


@dataclass(frozen=True, slots=True)
class PerfilDoGrupo:
    """O que o grupo diz do perfil de uma pessoa.

    `decide` falso é o externo de domínio que não é parceiro: vale o que estiver no banco.
    Com `decide` verdadeiro, `perfil` nulo é "sem perfil" (a pessoa não está em nenhum grupo).
    """

    decide: bool
    perfil: Perfil | None = None


NAO_DECIDE = PerfilDoGrupo(decide=False)


def dominio_do_email(email: str) -> str:
    """Devolve o domínio do e-mail em minúsculas, ou vazio (domínio, parceiro, convidado)."""
    _, arroba, dominio = email.strip().rpartition("@")
    return dominio.lower() if arroba else ""


def e_de_parceiro(email: str, dominios_de_parceiros: Iterable[str]) -> bool:
    """Diz se o e-mail é de um domínio parceiro da Aegea (externo parceiro, convidado B2B).

    O domínio tem de ser igual a um da lista: subdomínio não conta.
    """
    dominio = dominio_do_email(email)
    return bool(dominio) and dominio in {d.strip().lower() for d in dominios_de_parceiros}


def perfil_pelo_grupo(
    grupos: Iterable[str],
    *,
    externo: bool,
    email: str,
    grupos_dos_perfis: GruposDosPerfis,
) -> PerfilDoGrupo:
    """Decide o perfil pelos grupos do Entra (maior perfil, superusuário, Owner, comum, sem grupo).

    O maior perfil vence: Superusuário > Owner > Comum. Sem nenhum dos grupos, sem perfil.
    O externo de domínio parceiro segue o grupo, como os de casa.

    Args:
        grupos: os ids de grupo da pessoa (claim `groups` ou Graph); outros grupos não contam.
        externo: convidado B2B no Entra.
        email: o e-mail do login; o domínio decide se o externo é parceiro.
        grupos_dos_perfis: a configuração do modo.
    Returns:
        `NAO_DECIDE` para o externo de outro domínio (fluxo manual); senão, o perfil ou nenhum.
    """
    if externo and not e_de_parceiro(email, grupos_dos_perfis.dominios_de_parceiros):
        return NAO_DECIDE
    da_pessoa = set(grupos)
    for perfil, grupo in grupos_dos_perfis.em_ordem():
        if grupo and grupo in da_pessoa:
            return PerfilDoGrupo(decide=True, perfil=perfil)
    return PerfilDoGrupo(decide=True, perfil=None)


def exigir_concessao_pelo_portal(
    *,
    email_do_alvo: str,
    alvo_externo: bool,
    papel_pedido: str | None,
    externo_pedido: bool,
    dominios_de_parceiros: Iterable[str],
) -> None:
    """Barra a concessão pela tela quando o perfil vem do grupo (modo ligado, 409, Entra manda).

    Com o modo ligado, o portal só concede acesso externo, com prazo, a quem não é de domínio
    parceiro, e só revoga o acesso externo que ele mesmo deu. O resto vem do grupo.

    Args:
        email_do_alvo: o e-mail da conta que recebe a concessão.
        alvo_externo: a conta já tem acesso externo dado pelo portal.
        papel_pedido: o perfil pedido; nulo revoga.
        externo_pedido: o pedido é de acesso externo (com prazo).
        dominios_de_parceiros: os domínios cujo externo segue o grupo.
    Raises:
        Conflito: a mudança tem de ser feita no Entra.
    """
    revoga_o_externo = alvo_externo and papel_pedido is None
    if revoga_o_externo:
        return
    if externo_pedido and not e_de_parceiro(email_do_alvo, dominios_de_parceiros):
        return
    raise Conflito(FRASE_DO_PERFIL_PELO_ENTRA)
