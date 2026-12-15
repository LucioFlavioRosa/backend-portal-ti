"""O perfil que vem dos grupos do Entra ID (`PERFIS-E-PERMISSOES.md` §8).

Com `PERFIS_PELO_ENTRA` ligado, quem manda no perfil é o Entra: cada perfil tem um grupo, e
a tela de Acessos só mostra. A exceção é o convidado de domínio que não é parceiro da Aegea,
que segue o fluxo manual: o superusuário concede o perfil, com prazo, pelo portal.

Interno é só quem tem e-mail de domínio da casa (`DOMINIOS_DA_AEGEA`) e nenhuma marca de
convidado no token; o resto é convidado. A dúvida nunca vira "interno".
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
FRASE_DA_CONTA_NAO_CLASSIFICADA = (
    "A pessoa precisa entrar uma vez para o portal saber se é convidada."
)
FRASE_DO_EXTERNO_PELO_TOKEN = (
    "Quem é pessoa externa vem do login do Entra: a tela não liga nem desliga essa marca."
)
FRASE_DO_EXTERNO_SUPERUSUARIO = (
    "Pessoa externa não recebe o perfil Superusuário pela tela. Escolha Owner ou Comum."
)


class OrigemDoPerfil(StrEnum):
    """De onde vem o perfil de uma conta (grupo do Entra, tela do portal, sistema, legado)."""

    GRUPO = "grupo"
    PORTAL = "portal"
    #: Sem autor de concessão e sem seguir o grupo: a carga, o primeiro superusuário, a conta
    #: ainda não classificada ou o convidado que só perdeu o que o grupo deu.
    SISTEMA = "sistema"


def _normalizado(valor: str | None) -> str | None:
    limpo = (valor or "").strip().lower()
    return limpo or None


def _dominios(valores: Iterable[str]) -> frozenset[str]:
    return frozenset(filter(None, map(_normalizado, valores)))


@dataclass(frozen=True, slots=True)
class GruposDosPerfis:
    """A configuração do perfil pelo grupo: o grupo de cada perfil, os parceiros e a casa.

    Ids e domínios ficam em minúsculas: o Entra não diferencia caixa nos GUIDs. Um grupo
    nulo ou vazio não casa com ninguém. Sem domínios parceiros, nenhum convidado segue o
    grupo; sem domínios da casa, ninguém é interno.
    """

    superusuario: str | None
    owner: str | None
    comum: str | None
    dominios_de_parceiros: frozenset[str] = frozenset()
    dominios_da_aegea: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        for campo in ("superusuario", "owner", "comum"):
            object.__setattr__(self, campo, _normalizado(getattr(self, campo)))
        for campo in ("dominios_de_parceiros", "dominios_da_aegea"):
            object.__setattr__(self, campo, _dominios(getattr(self, campo)))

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


@dataclass(frozen=True, slots=True)
class PerfilDoGrupo:
    """O que o grupo diz do perfil de uma conta já classificada.

    `segue_o_grupo` falso é o convidado de domínio que não é parceiro: o grupo não lhe dá
    perfil, e o banco mantém o acesso externo dado à mão, com prazo, e tira o resto.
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
    return bool(dominio) and dominio in _dominios(dominios_de_parceiros)


def e_convidado(email: str, *, marca_de_convidado: bool, modo: GruposDosPerfis) -> bool:
    """Classifica a conta como convidada ou interna (convidado B2B, externo, domínio da casa).

    Interna só com e-mail de domínio de `DOMINIOS_DA_AEGEA` e sem marca de convidado no
    token (`acct=1` ou `#EXT#`). Sem as declarações opcionais, o domínio ainda decide.

    Args:
        marca_de_convidado: a marca do token; na releitura, a que o login gravou.
    Returns:
        True se a conta é convidada.
    """
    return marca_de_convidado or dominio_do_email(email) not in modo.dominios_da_aegea


def segue_o_grupo(convidado: bool | None, email: str, modo: GruposDosPerfis) -> bool | None:
    """Diz se o perfil da conta vem do grupo (interno, parceiro, convidado, não classificado).

    Args:
        convidado: a marca gravada; nula é conta que ainda não entrou depois do modo ligado.
    Returns:
        True para o interno e o convidado parceiro; False para o convidado de outro domínio;
        None para a conta não classificada, que não recebe nem perde nada pelo grupo.
    """
    if convidado is None:
        return None
    if not e_convidado(email, marca_de_convidado=convidado, modo=modo):
        return True
    return e_de_parceiro(email, modo.dominios_de_parceiros)


def perfil_pelo_grupo(
    grupos: Iterable[str], *, convidado: bool | None, email: str, modo: GruposDosPerfis
) -> PerfilDoGrupo | None:
    """Decide o perfil pelos grupos do Entra (maior perfil, superusuário, Owner, comum, sem grupo).

    A mesma regra serve ao login e à releitura. O maior perfil vence: Superusuário > Owner >
    Comum; sem nenhum dos grupos, sem perfil.

    Args:
        grupos: os ids de grupo da conta (claim `groups` ou Graph), em qualquer caixa.
        convidado: a marca de convidado; nula, a conta ainda não foi classificada.
        email: o e-mail da conta; o domínio decide a casa e o parceiro.
    Returns:
        A decisão, ou None para a conta não classificada (nada muda).
    """
    segue = segue_o_grupo(convidado, email, modo)
    if segue is None:
        return None
    if not segue:
        return PerfilDoGrupo(segue_o_grupo=False)
    da_pessoa = {g.strip().lower() for g in grupos}
    for perfil, grupo in modo.em_ordem():
        if grupo and grupo in da_pessoa:
            return PerfilDoGrupo(segue_o_grupo=True, perfil=perfil)
    return PerfilDoGrupo(segue_o_grupo=True)


def pode_editar_perfil(
    *, modo: GruposDosPerfis | None, convidado: bool | None, email: str
) -> bool:
    """Diz se a tela de Acessos muda o perfil da conta (editar, conceder, fluxo manual).

    Com o modo desligado, sempre. Ligado, só o convidado classificado de domínio que não é
    parceiro: a mesma regra que o `PUT /acessos/{id}` aplica.
    """
    if modo is None:
        return True
    return segue_o_grupo(convidado, email, modo) is False


def origem_do_perfil(
    *,
    modo: GruposDosPerfis | None,
    convidado: bool | None,
    email: str,
    concedido_por: object | None,
) -> OrigemDoPerfil:
    """Diz de onde vem o perfil da conta (grupo do Entra, tela, sistema, legado).

    Args:
        modo: o perfil pelo grupo; nulo com o modo desligado, e aí tudo vem do portal.
        concedido_por: o autor da concessão; nulo quando quem deu foi o grupo ou o sistema.
    """
    if modo is None or concedido_por is not None:
        return OrigemDoPerfil.PORTAL
    if segue_o_grupo(convidado, email, modo):
        return OrigemDoPerfil.GRUPO
    return OrigemDoPerfil.SISTEMA


def exigir_concessao_manual(
    *,
    conta_convidada: bool | None,
    email: str,
    papel_pedido: str | None,
    externo_pedido: bool,
    papel_administra: bool,
    modo: GruposDosPerfis,
) -> None:
    """Barra a concessão pela tela com o perfil pelo grupo ligado (fluxo manual, externo, 409).

    Só o convidado de domínio que não é parceiro recebe ou perde perfil pela tela; recebe
    como acesso externo, com prazo, e nunca o de Superusuário.

    Args:
        conta_convidada: a marca de convidado gravada pelo login; nula antes do primeiro.
        papel_pedido: o perfil pedido; nulo revoga o acesso dado pela tela.
        externo_pedido: o que a tela mandou em `externo`; ao conceder, tem de ser verdadeiro.
        papel_administra: o perfil pedido administra acessos (Superusuário).
    Raises:
        Conflito: a conta não foi classificada, ou segue o grupo e muda no Entra.
        RegraViolada: a tela tentou dar perfil sem a marca de externo, ou Superusuário.
    """
    if conta_convidada is None:
        raise Conflito(FRASE_DA_CONTA_NAO_CLASSIFICADA)
    if not pode_editar_perfil(modo=modo, convidado=conta_convidada, email=email):
        raise Conflito(FRASE_DO_PERFIL_PELO_ENTRA)
    if papel_pedido is None:
        return
    if not externo_pedido:
        raise RegraViolada(FRASE_DO_EXTERNO_PELO_TOKEN)
    if papel_administra:
        raise RegraViolada(FRASE_DO_EXTERNO_SUPERUSUARIO)
