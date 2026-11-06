"""§7.2: a ligação que nasce de uma resposta, e some quando a resposta muda."""

from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.banco.gravar import inserir
from app.banco.tabelas_ativos import Ativo, Dependencia, ProvedorPorResposta
from app.dominio.identidade import UsuarioAtual


def recalcular(
    sessao: Session, a: Ativo, pergunta_id: str, valor: str | None, autor: UsuarioAtual
) -> None:
    """Sem o provedor registrado, a resposta vale e a ligação não existe (spec §4)."""
    fonte = f"resposta:{pergunta_id}"
    sessao.execute(
        delete(Dependencia).where(Dependencia.destino_id == a.id, Dependencia.fonte == fonte)
    )
    mapa = sessao.get(ProvedorPorResposta, (pergunta_id, valor)) if valor else None
    if mapa is None:
        return
    provedor = sessao.scalar(select(Ativo).where(Ativo.codigo == mapa.provedor_codigo))
    if provedor is None or provedor.id == a.id:
        return
    # Alguém já declarou a mesma ligação à mão: ela fica, e não some quando a resposta mudar.
    ja_existe = sessao.scalar(
        select(Dependencia.id).where(
            Dependencia.origem_id == provedor.id,
            Dependencia.destino_id == a.id,
            Dependencia.tipo == "infra",
        )
    )
    if ja_existe:
        return
    inserir(
        sessao,
        Dependencia(
            origem_id=provedor.id,
            destino_id=a.id,
            tipo="infra",
            situacao="ativa",
            observacao=mapa.observacao,
            fonte=fonte,
            declarada_no_ativo=a.id,
            criado_por=autor.id,
        ),
        ao_colidir=(
            "Alguém declarou esta mesma dependência enquanto você respondia. "
            "Recarregue a página e confira antes de salvar."
        ),
    )
