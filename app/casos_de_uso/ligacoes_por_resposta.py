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
    _travar_o_provedor(sessao, mapa.provedor_codigo)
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
        _travar_o_provedor(sessao, mapa.provedor_codigo)
        # Com outro ativo casando o mesmo código, a resposta não diz qual é o provedor.
        escolhido = _provedor(sessao, mapa.provedor_codigo)
        if escolhido is None or escolhido.id != provedor.id:
            continue
        quem_respondeu = sessao.scalars(
            select(Resposta.ativo_id).where(
                Resposta.pergunta_id == mapa.pergunta_id,
                # `valor` é JSONB: o texto da resposta é uma string JSON.
                Resposta.valor == func.to_jsonb(cast(mapa.valor, Text)),
                Resposta.ativo_id != provedor.id,
                # A sugestão da varredura só liga depois de confirmada (§15.2).
                Resposta.origem != "varredura",
            )
        )
        for ativo_id in quem_respondeu:
            _ligar(sessao, provedor, ativo_id, mapa, autor)


def travar_antes_de_responder(sessao: Session, pergunta_id: str, valor: str | None) -> None:
    """A trava do provedor que a resposta vai apontar, tomada antes da trava do ativo.

    A ordem é sempre provedor, depois ativo: o registro do provedor segura a trava dele e
    precisa da linha do ativo para criar a ligação. A trava se repete em `recalcular` sem
    custo: na mesma transação, ela já é desta sessão.
    """
    # O valor é gravado sem os espaços das pontas; a busca precisa achar o mesmo provedor.
    texto = (valor or "").strip()
    mapa = sessao.get(ProvedorPorResposta, (pergunta_id, texto)) if texto else None
    if mapa is not None:
        _travar_o_provedor(sessao, mapa.provedor_codigo)


def _travar_o_provedor(sessao: Session, provedor_codigo: str) -> None:
    """Registrar o provedor e responder apontando para ele esperam um pelo outro.

    Sem isto, dois provedores equivalentes registrados juntos não se enxergavam e os dois
    ligavam as respostas antigas; e uma resposta salva junto com o registro do provedor
    não via o provedor, nem o registro via a resposta, e a ligação não nascia. A trava
    vale até o fim da transação: quem chega depois já enxerga o que o outro confirmou.
    """
    chave = f"provedor:{codigo_compacto(provedor_codigo)}"
    sessao.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(chave, 0))))


def _provedor(sessao: Session, provedor_codigo: str) -> Ativo | None:
    """O provedor em uso, e só se for um: dois candidatos ("A-B" e "AB") não ligam a nenhum.

    Escolher um em silêncio poderia pôr no Impacto o sistema errado. Desativado não é
    provedor de ninguém. Um segundo ativo de mesmo nome ganha sufixo (`-2`) e não casa.
    """
    candidatos = sessao.scalars(
        select(Ativo)
        .where(
            func.regexp_replace(Ativo.codigo, "[^a-z0-9]", "", "g")
            == codigo_compacto(provedor_codigo),
            Ativo.situacao != "desativado",
        )
        .limit(2)
    ).all()
    return candidatos[0] if len(candidatos) == 1 else None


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
        select(Dependencia).where(
            Dependencia.destino_id == ativo_id,
            ((Dependencia.origem_id == provedor.id) & (Dependencia.tipo == "infra"))
            | (Dependencia.fonte == fonte),
        )
    )
    if ja_existe is not None:
        if ja_existe.a_confirmar and ja_existe.origem_id == provedor.id:
            # A sugestão da varredura era esta mesma ligação: a resposta confirmada a assume.
            ja_existe.a_confirmar = False
            ja_existe.fonte = fonte
            ja_existe.declarada_no_ativo = ativo_id
            ja_existe.observacao = ja_existe.observacao or mapa.observacao
            ja_existe.varredura_em = ja_existe.varredura_evidencia = None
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
