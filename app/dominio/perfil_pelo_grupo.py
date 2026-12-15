"""O perfil pelo grupo do Entra: qual perfil um token merece (PERFIS-E-PERMISSOES.md §8)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from app.dominio.identidade import Perfil


@dataclass(frozen=True)
class GruposDosPerfis:
    """Os identificadores dos três grupos do Entra, um por perfil (nulo: grupo não configurado)."""

    superusuario: str | None
    owner: str | None
    comum: str | None


def _normal(identificador: str | None) -> str:
    return (identificador or "").strip().lower()


def perfil_do_token(grupos: Iterable[str], grupos_dos_perfis: GruposDosPerfis) -> Perfil | None:
    """Escolhe o perfil do token pelo maior grupo (grupo Entra, claim groups, papel).

    A ordem é Superusuário, Owner, Comum. Quem não está em nenhum dos três grupos não tem
    perfil, e um grupo não configurado não casa com nada.

    Args:
        grupos: a claim `groups` do token, identificadores dos grupos da pessoa.
        grupos_dos_perfis: os grupos configurados para cada perfil.
    Returns:
        O perfil do maior grupo, ou None se a pessoa não está em nenhum dos três.
    """
    da_pessoa = {_normal(g) for g in grupos}
    for perfil, grupo in (
        (Perfil.SUPERUSUARIO, grupos_dos_perfis.superusuario),
        (Perfil.OWNER, grupos_dos_perfis.owner),
        (Perfil.COMUM, grupos_dos_perfis.comum),
    ):
        identificador = _normal(grupo)
        if identificador and identificador in da_pessoa:
            return perfil
    return None
