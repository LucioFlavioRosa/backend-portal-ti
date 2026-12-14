"""O perfil que vem dos grupos do Entra ID (`PERFIS-E-PERMISSOES.md` §8).

Com `PERFIS_PELO_ENTRA` ligado, quem manda no perfil é o Entra: cada perfil tem um grupo, e
a tela de Acessos só mostra. A exceção é o externo de domínio que não é parceiro da Aegea,
que segue o fluxo manual: o superusuário concede o perfil, com prazo, pelo portal.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import Perfil

#: A recusa do `PUT /acessos/{id}` com o modo ligado.
FRASE_DO_PERFIL_PELO_ENTRA = (
    "O perfil vem do grupo do Entra: peça a mudança a quem administra o Entra."
)
FRASE_DO_EXTERNO_PELO_TOKEN = (
    "Quem é pessoa externa vem do login do Entra: a tela não liga nem desliga essa marca."
)
FRASE_DO_EXTERNO_SUPERUSUARIO = (
    "Pessoa externa não recebe o perfil Superusuário pela tela. Escolha Owner ou Comum."
)


class OrigemDoPerfil(StrEnum):
    """De onde vem o perfil de uma conta (grupo do Entra, tela do portal, concessão)."""

    GRUPO = "grupo"
    PORTAL = "portal"


def _normalizado(valor: str | None) -> str | None:
    limpo = (valor or "").strip().lower()
    return limpo or None


@dataclass(frozen=True, slots=True)
class GruposDosPerfis:
    """A configuração do perfil pelo grupo: o grupo de cada perfil e os domínios parceiros.

    Ids e domínios ficam em minúsculas: o Entra não diferencia caixa nos GUIDs. Um grupo
    nulo ou vazio não casa com ninguém. Sem domínios parceiros, nenhum externo segue o grupo.
    """

    superusuario: str | None
    owner: str | None
    comum: str | None
    dominios_de_parceiros: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        for campo in ("superusuario", "owner", "comum"):
            object.__setattr__(self, campo, _normalizado(getattr(self, campo)))
        dominios = frozenset(filter(None, map(_normalizado, self.dominios_de_parceiros)))
        object.__setattr__(self, "dominios_de_parceiros", dominios)

    def em_ordem(self) -> tuple[tuple[Perfil, str | None], ...]:
        """Os perfis do maior para o menor, cada um com o seu grupo."""
        return (
            (Perfil.SUPERUSUARIO, self.superusuario),
            (Perfil.OWNER, self.owner),
            (Perfil.COMUM, self.comum),
        )

    def ids(self) -> tuple[str, ...]:
        """Os ids dos grupos configurados, sem repetir (os que se leem na Graph)."""
        return tuple(dict.fromkeys(g for _, g in self.em_ordem() if g))

    def tem_grupo_repetido(self) -> bool:
        """Diz se dois perfis apontam o mesmo grupo (configuração perigosa, Comum = Superusuário)."""
        configurados = [g for _, g in self.em_ordem() if g]
        return len(configurados) != len(set(configurados))


@dataclass(frozen=True, slots=True)
class PerfilDoGrupo:
    """O que o grupo diz do perfil de uma conta.

    `segue_o_grupo` falso é o externo de domínio que não é parceiro: o grupo não lhe dá
    perfil, e o banco mantém o que foi dado à mão e tira o que veio do grupo.
    Com `perfil` nulo, a conta fica sem perfil.
    """

    segue_o_grupo: bool
    perfil: Perfil | None = None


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
    grupos: Iterable[str], *, externo: bool, email: str, modo: GruposDosPerfis
) -> PerfilDoGrupo:
    """Decide o perfil pelos grupos do Entra (maior perfil, superusuário, Owner, comum, sem grupo).

    A mesma regra serve ao login e à releitura. O maior perfil vence: Superusuário > Owner >
    Comum; sem nenhum dos grupos, sem perfil. O externo de domínio parceiro segue o grupo,
    como os de casa; o de outro domínio não recebe perfil do grupo.

    Args:
        grupos: os ids de grupo da conta (claim `groups` ou Graph), em qualquer caixa.
        externo: convidado B2B, pelo token do Entra.
        email: o e-mail da conta; o domínio decide se o externo é parceiro.
        modo: a configuração do perfil pelo grupo.
    """
    if externo and not e_de_parceiro(email, modo.dominios_de_parceiros):
        return PerfilDoGrupo(segue_o_grupo=False)
    da_pessoa = {g.strip().lower() for g in grupos}
    for perfil, grupo in modo.em_ordem():
        if grupo and grupo in da_pessoa:
            return PerfilDoGrupo(segue_o_grupo=True, perfil=perfil)
    return PerfilDoGrupo(segue_o_grupo=True)


def origem_do_perfil(*, modo_ligado: bool, concedido_por: object | None) -> OrigemDoPerfil:
    """Diz de onde vem o perfil da conta (grupo do Entra ou tela, concessão manual, legado).

    Args:
        concedido_por: o autor da concessão; nulo quando quem deu foi o grupo ou o sistema.
    """
    if modo_ligado and concedido_por is None:
        return OrigemDoPerfil.GRUPO
    return OrigemDoPerfil.PORTAL


def exigir_concessao_manual(
    *,
    conta_convidada: bool,
    email: str,
    papel_pedido: str | None,
    externo_pedido: bool,
    papel_administra: bool,
    modo: GruposDosPerfis,
) -> None:
    """Barra a concessão pela tela com o perfil pelo grupo ligado (fluxo manual, externo, 409).

    Só a conta que o token marcou como convidada, de domínio que não é parceiro, recebe ou
    perde perfil pela tela; recebe como acesso externo, com prazo, e nunca o de Superusuário.

    Args:
        conta_convidada: a marca de convidado gravada pelo login, vinda do token.
        email: o e-mail da conta.
        papel_pedido: o perfil pedido; nulo revoga o acesso dado pela tela.
        externo_pedido: o que a tela mandou em `externo`; ao conceder, tem de ser verdadeiro.
        papel_administra: o perfil pedido administra acessos (Superusuário).
    Raises:
        Conflito: a conta segue o grupo; a mudança se faz no Entra.
        RegraViolada: a tela tentou dar perfil sem a marca de externo, ou Superusuário.
    """
    if not conta_convidada or e_de_parceiro(email, modo.dominios_de_parceiros):
        raise Conflito(FRASE_DO_PERFIL_PELO_ENTRA)
    if papel_pedido is None:
        return
    if not externo_pedido:
        raise RegraViolada(FRASE_DO_EXTERNO_PELO_TOKEN)
    if papel_administra:
        raise RegraViolada(FRASE_DO_EXTERNO_SUPERUSUARIO)
