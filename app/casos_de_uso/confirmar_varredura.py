"""Confirmar e descartar o que veio da varredura (varreduras na plataforma, V2).

Confirmar é de uma pessoa com edição no ativo: a resposta vira `declarada` com o mesmo valor, a
hospedagem fica confirmada, a tecnologia vira `pessoa` e a dependência sai de `a_confirmar`. Gera
derivados e ligações. Confirmar o mesmo valor não quebra o selo: nada confirmado mudou de valor.
Descartar guarda o que foi descartado, para a rodada seguinte não trazer de novo.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoEvento,
    AtivoHospedagem,
    AtivoTecnologia,
    Dependencia,
    Resposta,
    SugestaoDescartada,
    Tecnologia,
)
from app.casos_de_uso import ligacoes_por_resposta
from app.casos_de_uso.consultar_varredura import itens_pendentes
from app.casos_de_uso.ler_ficha import alvo_da_edicao, buscar_ativo, montar_ficha
from app.casos_de_uso.responder_ficha import esvaziar, limpar_varredura, reaplicar_derivados
from app.casos_de_uso.sugestoes_da_varredura import (
    ALVO_DEPENDENCIA,
    ALVO_HOSPEDAGEM,
    ALVO_TECNOLOGIA,
    FONTE_DA_FICHA_POR_TIPO,
    DependenciaSugerida,
    alvo_da_resposta,
)
from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import exigir_edicao_da_ficha
from app.dominio.varredura import ORIGEM, normalizar, texto_do_confirmado
from app.esquemas.ativos import Ficha
from app.esquemas.varredura import ItemDaVarredura

DESATUALIZADA = (
    "A ficha mudou enquanto você revisava as sugestões. Recarregue a página e confira de novo."
)
SEM_SUGESTAO = "Este item não tem sugestão da varredura para confirmar."
DESCARTADA = "Sugestão da varredura descartada"


def _para_editar(sessao: Session, id: UUID, versao: int, autor: UsuarioAtual) -> Ativo:
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, buscar_ativo(sessao, id)))
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
    if a.versao != versao:
        raise Conflito(DESATUALIZADA)
    marcar_autor_na_sessao(sessao, autor.id)
    return a


def _evento(sessao: Session, a: Ativo, texto: str, autor: UsuarioAtual, **dados: object) -> None:
    sessao.add(AtivoEvento(ativo_id=a.id, tipo="varredura", texto=texto, dados=dados, por=autor.id))


def _dependencia(sessao: Session, a: Ativo, ref: str) -> Dependencia:
    try:
        d = sessao.get(Dependencia, UUID(ref))
    except ValueError:
        d = None
    if d is None or not d.a_confirmar or a.id not in (d.origem_id, d.destino_id):
        raise RegraViolada(SEM_SUGESTAO)
    return d


def _tecnologia(sessao: Session, a: Ativo, ref: str) -> AtivoTecnologia:
    try:
        ligada = sessao.get(AtivoTecnologia, (a.id, UUID(ref)))
    except ValueError:
        ligada = None
    if ligada is None or ligada.origem != ORIGEM:
        raise RegraViolada(SEM_SUGESTAO)
    return ligada


def _confirmar_um(
    sessao: Session, a: Ativo, item: ItemDaVarredura, autor: UsuarioAtual
) -> str | None:
    """Devolve a pergunta confirmada, para as ligações por resposta."""
    agora = datetime.now(UTC)
    if item.alvo == "resposta":
        r = sessao.get(Resposta, (a.id, item.ref))
        if r is None or r.origem != ORIGEM:
            raise RegraViolada(SEM_SUGESTAO)
        _evento(
            sessao,
            a,
            texto_do_confirmado(r.varredura_fonte, r.varredura_em),
            autor,
            alvo=alvo_da_resposta(item.ref),
        )
        r.origem, r.respondida_por, r.respondida_em = "declarada", autor.id, agora
        limpar_varredura(r)
        r.versao += 1
        return item.ref
    if item.alvo == "hospedagem":
        if not a.hospedagem_varredura_fonte or a.hospedagem_confirmada:
            raise RegraViolada(SEM_SUGESTAO)
        _evento(
            sessao,
            a,
            texto_do_confirmado(a.hospedagem_varredura_fonte, a.hospedagem_varredura_em),
            autor,
            alvo=ALVO_HOSPEDAGEM,
        )
        a.hospedagem_confirmada = True
        a.hospedagem_varredura_fonte = a.hospedagem_varredura_em = None
        return None
    if item.alvo == "tecnologia":
        ligada = _tecnologia(sessao, a, item.ref)
        _evento(
            sessao,
            a,
            texto_do_confirmado(ligada.varredura_fonte, ligada.varredura_em),
            autor,
            alvo=ALVO_TECNOLOGIA,
        )
        ligada.origem, ligada.ligada_por, ligada.ligada_em = "pessoa", autor.id, agora
        ligada.varredura_fonte = ligada.varredura_em = None
        return None
    if item.alvo == "dependencia":
        d = _dependencia(sessao, a, item.ref)
        fonte = d.fonte.removeprefix("varredura:")
        _evento(sessao, a, texto_do_confirmado(fonte, d.varredura_em), autor, alvo=ALVO_DEPENDENCIA)
        d.a_confirmar = False
        d.fonte = FONTE_DA_FICHA_POR_TIPO[d.tipo]
        d.declarada_no_ativo = a.id
        d.varredura_em = d.varredura_evidencia = None
        return None
    raise RegraViolada("Escolha resposta, hospedagem, tecnologia ou dependência.")


def confirmar(
    sessao: Session,
    id: UUID,
    versao: int,
    itens: list[ItemDaVarredura] | None,
    autor: UsuarioAtual,
    *,
    todos: bool = False,
) -> Ficha:
    a = _para_editar(sessao, id, versao, autor)
    escolhidos = itens_pendentes(sessao, a) if todos else list(itens or [])
    if not escolhidos:
        raise RegraViolada("Não há sugestão da varredura para confirmar.")
    perguntas = [p for p in (_confirmar_um(sessao, a, i, autor) for i in escolhidos) if p]
    a.versao += 1
    sessao.flush()
    for pid in perguntas:
        r = sessao.get(Resposta, (a.id, pid))
        ligacoes_por_resposta.recalcular(sessao, a, pid, r.valor, autor)
    reaplicar_derivados(sessao, a)
    sessao.flush()
    return montar_ficha(sessao, a, autor)


def _descartar_um(sessao: Session, a: Ativo, item: ItemDaVarredura, autor: UsuarioAtual) -> None:
    if item.alvo == "resposta":
        r = sessao.get(Resposta, (a.id, item.ref))
        if r is None or r.origem != ORIGEM:
            raise RegraViolada(SEM_SUGESTAO)
        alvo, valor, fonte = alvo_da_resposta(item.ref), r.valor, r.varredura_fonte
        # A resposta não se apaga: fica vazia, com a versão andando.
        esvaziar(r, autor.id)
    elif item.alvo == "hospedagem":
        if not a.hospedagem_varredura_fonte or a.hospedagem_confirmada:
            raise RegraViolada(SEM_SUGESTAO)
        linhas = list(
            sessao.scalars(select(AtivoHospedagem).where(AtivoHospedagem.ativo_id == a.id))
        )
        alvo, fonte = ALVO_HOSPEDAGEM, a.hospedagem_varredura_fonte
        valor = "|".join(sorted(h.hospedagem for h in linhas))
        for h in linhas:
            sessao.delete(h)
        sessao.flush()
        # Volta ao que era antes da sugestão: onde roda a confirmar (P55).
        sessao.add(AtivoHospedagem(ativo_id=a.id, hospedagem="confirmar"))
        a.hospedagem_varredura_fonte = a.hospedagem_varredura_em = None
    elif item.alvo == "tecnologia":
        ligada = _tecnologia(sessao, a, item.ref)
        t = sessao.get(Tecnologia, ligada.tecnologia_id)
        alvo, valor, fonte = ALVO_TECNOLOGIA, t.chave_normalizada, ligada.varredura_fonte
        sessao.delete(ligada)
    elif item.alvo == "dependencia":
        d = _dependencia(sessao, a, item.ref)
        alvo, fonte = ALVO_DEPENDENCIA, d.fonte.removeprefix("varredura:")
        valor = DependenciaSugerida(
            tipo=d.tipo,
            origem_id=d.origem_id,
            destino_id=d.destino_id,
            destino_externo=d.destino_externo,
            sentido_externo=d.sentido_externo,
        ).chave()
        sessao.delete(d)
    else:
        raise RegraViolada("Escolha resposta, hospedagem, tecnologia ou dependência.")
    if sessao.get(SugestaoDescartada, (a.id, alvo, normalizar(valor))) is None:
        sessao.add(
            SugestaoDescartada(
                ativo_id=a.id,
                alvo=alvo,
                valor_normalizado=normalizar(valor),
                fonte=fonte or "",
                descartada_por=autor.id,
            )
        )
    _evento(sessao, a, DESCARTADA, autor, alvo=alvo)


def descartar(
    sessao: Session, id: UUID, versao: int, itens: list[ItemDaVarredura], autor: UsuarioAtual
) -> Ficha:
    a = _para_editar(sessao, id, versao, autor)
    if not itens:
        raise RegraViolada("Escolha o que descartar.")
    for item in itens:
        _descartar_um(sessao, a, item, autor)
    a.versao += 1
    sessao.flush()
    reaplicar_derivados(sessao, a)
    sessao.flush()
    return montar_ficha(sessao, a, autor)
