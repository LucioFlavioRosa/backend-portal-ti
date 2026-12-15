"""Inventário de Agentes de IA (IA-6): governança dos itens pela ficha.

Responsável, pedido de revisão e marcação para desativação. A governança fica em
`ia_agente_governanca`, pela chave do item, e sobrevive a novas importações (CA-24); o
histórico em `ia_agente_evento` só cresce. Responsável e desativação levam a versão da
governança (IA-V6); o pedido de revisão é só registro.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.banco.tabelas_inventario_ia import IA_AGENTE_EVENTO, IA_AGENTE_GOVERNANCA
from app.casos_de_uso import itens_inventario_ia as itens
from app.dominio import governanca_do_inventario_ia as regra
from app.dominio.erros import Conflito
from app.dominio.identidade import UsuarioAtual
from app.esquemas.itens_inventario_ia import (
    DesativacaoDoItemEntrada,
    ItemFicha,
    ResponsavelEntrada,
    RevisaoEntrada,
)

GOVERNANCA_DESATUALIZADA = (
    "Alguém mudou a governança deste item enquanto você editava. "
    "Recarregue a página e confira antes de salvar."
)
SEM_RESPONSAVEL = "Este item não tem responsável. Atribua um responsável antes de pedir a revisão."

_G = IA_AGENTE_GOVERNANCA


def definir_responsavel(
    sessao: Session, chave: str, dados: ResponsavelEntrada, autor: UsuarioAtual
) -> ItemFicha:
    """Atribui ou troca o responsável do item (responsável, dono, owner, atribuição).

    Returns:
        A ficha atualizada, com a nova `versao`.
    Raises:
        NaoEncontrado: item que não está na ficha (404).
        Conflito: versão da governança desatualizada (409).
    """
    itens.ficha(sessao, chave)
    atual = _travar(sessao, chave, dados.versao)
    email, observacao = dados.email, dados.observacao
    _gravar(sessao, chave, atual, autor, responsavel_email=email, responsavel_observacao=observacao)
    _registrar(sessao, chave, "responsavel_definido", autor, email=email, observacao=observacao)
    return itens.ficha(sessao, chave)


def pedir_revisao(
    sessao: Session, chave: str, dados: RevisaoEntrada, autor: UsuarioAtual
) -> ItemFicha:
    """Registra um pedido de revisão ao responsável (revisão, pedido, solicitação, cobrança).

    Returns:
        A ficha atualizada, com o evento no histórico.
    Raises:
        NaoEncontrado: item que não está na ficha (404).
        Conflito: item sem responsável (409, CA-21).
    """
    if not itens.ficha(sessao, chave).tem_dono:
        raise Conflito(SEM_RESPONSAVEL)
    _registrar(sessao, chave, "revisao_solicitada", autor, observacao=dados.observacao)
    return itens.ficha(sessao, chave)


def marcar_desativacao(
    sessao: Session, chave: str, dados: DesativacaoDoItemEntrada, autor: UsuarioAtual
) -> ItemFicha:
    """Marca o item para desativação ou desfaz a marcação (desativação, desligar, aposentar).

    Repetir o valor que já está gravado não grava nem cria evento.

    Returns:
        A ficha atualizada; a `versao` só sobe se o valor mudou.
    Raises:
        NaoEncontrado: item que não está na ficha (404).
        Conflito: versão da governança desatualizada (409).
    """
    itens.ficha(sessao, chave)
    atual = _travar(sessao, chave, dados.versao)
    tipo = regra.evento_da_desativacao(bool(atual and atual["marcado_desativacao"]), dados.marcado)
    if tipo is not None:
        _gravar(sessao, chave, atual, autor, marcado_desativacao=dados.marcado)
        _registrar(sessao, chave, tipo, autor, observacao=dados.observacao)
    return itens.ficha(sessao, chave)


def _travar(sessao: Session, chave: str, versao: int) -> Any:  # noqa: ANN401 - linha do Core
    """Trava a governança do item até o commit e confere a versão (sem registro, a versão é 0)."""
    sessao.execute(
        text("select pg_advisory_xact_lock(hashtext('ia_agente_governanca'), hashtext(:chave))"),
        {"chave": chave},
    )
    atual = sessao.execute(select(_G).where(_G.c.chave_item == chave)).mappings().one_or_none()
    if (atual["versao"] if atual else 0) != versao:
        raise Conflito(GOVERNANCA_DESATUALIZADA)
    return atual


#: Coluna que a ação muda -> as colunas de quem mudou e de quando.
_AUTORIA = {
    "responsavel_email": ("responsavel_definido_por", "responsavel_definido_em"),
    "marcado_desativacao": ("marcado_por", "marcado_em"),
}


def _gravar(
    sessao: Session, chave: str, atual: Any, autor: UsuarioAtual, **valores: object
) -> None:  # noqa: ANN401
    """Grava a governança do item com quem e quando; a versão sobe a cada gravação.

    Fora a trava, a própria gravação confere a versão: se outra entrou antes, é 409.
    """
    agora = datetime.now(UTC)
    for coluna, (por, em) in _AUTORIA.items():
        if coluna in valores:
            valores |= {por: autor.id, em: agora}
    if atual is None:
        comando = (
            pg_insert(_G)
            .values(chave_item=chave, **valores)
            .on_conflict_do_nothing(index_elements=[_G.c.chave_item])
        )
    else:
        comando = (
            update(_G)
            .where(_G.c.chave_item == chave, _G.c.versao == atual["versao"])
            .values(**valores, versao=_G.c.versao + 1, atualizado_em=agora)
        )
    if sessao.execute(comando).rowcount != 1:
        raise Conflito(GOVERNANCA_DESATUALIZADA)


def _registrar(
    sessao: Session,
    chave: str,
    tipo: str,
    autor: UsuarioAtual,
    *,
    email: str | None = None,
    observacao: str | None = None,
) -> None:
    """Acrescenta o evento ao histórico do item, com o texto do domínio."""
    descricao = regra.descricao_do_evento(tipo, email=email, observacao=observacao)
    sessao.execute(
        insert(IA_AGENTE_EVENTO).values(
            chave_item=chave, tipo=tipo, descricao=descricao, autor=autor.id
        )
    )
