"""Aplica o perfil do grupo do Entra à conta, no login (PERFIS-E-PERMISSOES.md §8).

A escrita é a função `aplicar_perfil_do_grupo` do banco (migration 0055): `painel_app` não
altera `papel_id`. Quando o perfil muda, as sessões abertas da conta são encerradas pelo
mesmo mecanismo do logout, para um cookie antigo não manter o perfil anterior.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Usuario
from app.casos_de_uso import encerrar_sessoes
from app.dominio.identidade import Perfil


def aplicar(sessao: Session, registro: Usuario, perfil: Perfil | None) -> bool:
    """Grava na conta o perfil do grupo (perfil do Entra, grupo, papel pelo login).

    Args:
        registro: a conta que está entrando.
        perfil: o perfil do maior grupo do token; None tira o perfil da conta.
    Returns:
        True se o perfil mudou (e as sessões antigas da conta foram encerradas).
    """
    sessao.flush()
    mudou = sessao.execute(
        text("select aplicar_perfil_do_grupo(:alvo, :papel)"),
        {"alvo": registro.id, "papel": perfil.value if perfil else None},
    ).scalar_one()
    if mudou:
        # A função escreve por SQL, por fora do ORM: relê a linha antes de o login decidir.
        sessao.refresh(registro)
        encerrar_sessoes.encerrar(sessao, registro.id)
    return bool(mudou)
