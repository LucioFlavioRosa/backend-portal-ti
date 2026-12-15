"""A torre dos BPs: ler a marca de agora, e dizer o que a troca dela afeta."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import N2, Torre
from app.dominio.erros import NaoEncontrado
from app.dominio.torre_dos_bps import TorreDosBps
from app.esquemas.organizacao import TorreMarcada, TrocaDaTorreDosBps


def ler_torre_dos_bps(sessao: Session) -> TorreDosBps:
    """Lê qual torre está marcada como dos BPs e os itens dela (BP, marca, N2).

    Returns:
        A marca de agora; sem torre marcada, nenhuma torre e nenhum item.
    """
    linhas = sessao.execute(
        select(Torre.id, N2.id)
        .outerjoin(N2, N2.torre_id == Torre.id)
        .where(Torre.business_partners)
    ).all()
    if not linhas:
        return TorreDosBps()
    return TorreDosBps(
        torre_id=linhas[0][0], itens=frozenset(item for _, item in linhas if item is not None)
    )


def previa_da_troca(sessao: Session, torre_id: str) -> TrocaDaTorreDosBps:
    """Diz o que muda ao marcar a torre como dos BPs, antes de a marca trocar (prévia, impacto).

    Os afetados são os ativos de outras torres cujo BP de negócio aponta para item da torre que
    tem a marca hoje: ao perdê-la, esses ativos ficam com o BP de negócio sem resposta. Os
    ativos desativados não contam: ninguém os completa. Na torre que já tem a marca, é a
    prévia de tirá-la.

    Args:
        torre_id: a torre que a pessoa vai marcar (ou desmarcar).
    Raises:
        NaoEncontrado: a torre não existe.
    """
    if sessao.get(Torre, torre_id) is None:
        raise NaoEncontrado("Torre não encontrada.")
    atual = sessao.scalar(select(Torre).where(Torre.business_partners))
    if atual is None:
        return TrocaDaTorreDosBps(ativos_afetados=0, torre_atual=None)
    itens_da_atual = select(N2.id).where(N2.torre_id == atual.id)
    afetados = sessao.scalar(
        select(func.count(Ativo.id)).where(
            Ativo.bp_n2_id.in_(itens_da_atual),
            Ativo.torre_id.is_distinct_from(atual.id),
            Ativo.torre_id.is_distinct_from(torre_id),
            Ativo.situacao != "desativado",
        )
    )
    return TrocaDaTorreDosBps(
        ativos_afetados=afetados or 0,
        torre_atual=TorreMarcada(id=atual.id, nome=atual.nome),
    )
