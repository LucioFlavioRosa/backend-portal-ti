"""§7.2: a ligação que nasce de uma resposta, e some quando a resposta muda."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import Text, cast, delete, func, select
from sqlalchemy.orm import Session

from app.banco.gravar import inserir
from app.banco.tabelas_ativos import Ativo, Dependencia, ProvedorPorResposta, Resposta
from app.dominio.dependencias import codigo_compacto
from app.dominio.identidade import UsuarioAtual


def recalcular(
    sessao: Session, a: Ativo, pergunta_id: str, valor: str | None, autor: UsuarioAtual
) -> None:
    """Sem o provedor registrado, a resposta vale e a ligação não existe (spec §4).

    Ela nasce depois, quando o provedor for registrado (`ligar_respostas_anteriores`).
    """
    fonte = f"resposta:{pergunta_id}"
    sessao.execute(
        delete(Dependencia).where(Dependencia.destino_id == a.id, Dependencia.fonte == fonte)
    )
    mapa = sessao.get(ProvedorPorResposta, (pergunta_id, valor)) if valor else None
    if mapa is None:
        return
    provedor = _provedor(sessao, mapa.provedor_codigo)
    if provedor is None or provedor.id == a.id:
        return
    _ligar(sessao, provedor, a.id, mapa, autor)


def ligar_respostas_anteriores(sessao: Session, provedor: Ativo, autor: UsuarioAtual) -> None:
    """T8: quem respondeu antes de o provedor existir ganha a ligação quando ele é registrado."""
    compacto = codigo_compacto(provedor.codigo)
    for mapa in sessao.scalars(select(ProvedorPorResposta)):
        if codigo_compacto(mapa.provedor_codigo) != compacto:
            continue
        quem_respondeu = sessao.scalars(
            select(Resposta.ativo_id).where(
                Resposta.pergunta_id == mapa.pergunta_id,
                # `valor` é JSONB: o texto da resposta é uma string JSON.
                Resposta.valor == func.to_jsonb(cast(mapa.valor, Text)),
                Resposta.ativo_id != provedor.id,
            )
        )
        for ativo_id in quem_respondeu:
            _ligar(sessao, provedor, ativo_id, mapa, autor)


def _provedor(sessao: Session, provedor_codigo: str) -> Ativo | None:
    """O primeiro registrado ganha: um segundo com o mesmo nome recebe sufixo (`-2`) e não casa."""
    return sessao.scalar(
        select(Ativo)
        .where(
            func.regexp_replace(Ativo.codigo, "[^a-z0-9]", "", "g")
            == codigo_compacto(provedor_codigo)
        )
        .order_by(Ativo.criado_em)
        .limit(1)
    )


def _ligar(
    sessao: Session,
    provedor: Ativo,
    ativo_id: UUID,
    mapa: ProvedorPorResposta,
    autor: UsuarioAtual,
) -> None:
    fonte = f"resposta:{mapa.pergunta_id}"
    # Alguém já declarou a mesma ligação à mão: ela fica, e não some quando a resposta mudar.
    # E uma resposta liga a um provedor só.
    ja_existe = sessao.scalar(
        select(Dependencia.id).where(
            Dependencia.destino_id == ativo_id,
            ((Dependencia.origem_id == provedor.id) & (Dependencia.tipo == "infra"))
            | (Dependencia.fonte == fonte),
        )
    )
    if ja_existe:
        return
    inserir(
        sessao,
        Dependencia(
            origem_id=provedor.id,
            destino_id=ativo_id,
            tipo="infra",
            situacao="ativa",
            observacao=mapa.observacao,
            fonte=fonte,
            declarada_no_ativo=ativo_id,
            criado_por=autor.id,
        ),
        ao_colidir=(
            "Alguém declarou esta mesma dependência enquanto você respondia. "
            "Recarregue a página e confira antes de salvar."
        ),
    )
