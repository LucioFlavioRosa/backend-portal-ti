"""Sair encerra, no servidor, todas as sessões que a pessoa tinha aberto até agora.

O cookie é assinado e não há lista de sessões: o que se grava é o instante, e todo cookie
emitido antes dele é recusado (`UsuarioAtual.sessao_encerrada`). Sair num navegador também
encerra a sessão nos outros; é o que se quer quando um cookie pode ter sido copiado.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Usuario
from app.seguranca.cache_de_autorizacao import esquecer_em_todos


def encerrar(sessao: Session, usuario_id: UUID) -> None:
    registro = sessao.get(Usuario, usuario_id)
    if registro is None:
        return
    # O relógio da aplicação, que é o que carimba o cookie: o do banco pode estar à frente
    # e recusar o login feito logo depois de sair.
    registro.sessoes_validas_desde = datetime.now(UTC)
    sessao.flush()
    # Nesta instância vale no ato; nas outras réplicas, no fim da janela do cache.
    esquecer_em_todos(usuario_id)
