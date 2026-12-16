"""Confirmar e descartar o que veio da varredura (varreduras na plataforma, V2).

Confirmar é de uma pessoa com edição no ativo: a resposta vira `declarada` com o mesmo valor, a
hospedagem fica confirmada, a tecnologia vira `pessoa` e a dependência sai de `a_confirmar`. Gera
derivados e ligações. Confirmar o mesmo valor não quebra o selo: nada confirmado mudou de valor.
Descartar guarda o que foi descartado, para a rodada seguinte não trazer de novo.
A pergunta restrita só aparece, e só se confirma, para quem a vê.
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
    Tecnologia,
)
from app.casos_de_uso import ligacoes_por_resposta
from app.casos_de_uso.consultar_varredura import itens_pendentes
from app.casos_de_uso.ler_ficha import (
    alvo_do_autor,
    buscar_ativo,
    catalogo_de_perguntas,
    montar_ficha,
    papel_de,
)
from app.casos_de_uso.responder_ficha import esvaziar, limpar_varredura, reaplicar_derivados
from app.casos_de_uso.sugestoes_da_varredura import (
    ALVO_DEPENDENCIA,
    ALVO_HOSPEDAGEM,
    ALVO_TECNOLOGIA,
    FONTE_DA_FICHA_POR_TIPO,
    DependenciaSugerida,
    alvo_da_resposta,
    registrar_descarte,
)
from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.perguntas import pode_ver
from app.dominio.politica import exigir_edicao_da_ficha
from app.dominio.varredura import ORIGEM, texto_do_confirmado
from app.esquemas.ativos import Ficha
from app.esquemas.varredura import ItemDaVarredura

DESATUALIZADA = (
    "A ficha mudou enquanto você revisava as sugestões. Recarregue a página e confira de novo."
)
SEM_SUGESTAO = "Este item não tem sugestão da varredura para confirmar."
DESCARTADA = "Sugestão da varredura descartada"


def perguntas_visiveis(sessao: Session, autor: UsuarioAtual) -> frozenset[str]:
    """As que esta pessoa vê: a restrita só para `restrita_a`; a retirada, para ninguém."""
    papel = papel_de(autor)
    return frozenset(p.id for p in catalogo_de_perguntas(sessao) if pode_ver(p, papel))


def _travar_provedores(sessao: Session, id: UUID, itens: list[ItemDaVarredura] | None) -> None:
    """Provedor antes do ativo, como no PUT de respostas: na ordem inversa, os dois se esperam.

    Lê sem trava; a versão do ativo, conferida depois com ele travado, pega o que mudou.
    """
    consulta = select(Resposta.pergunta_id, Resposta.valor).where(
        Resposta.ativo_id == id, Resposta.origem == ORIGEM
    )
    if itens is not None:
        consulta = consulta.where(
            Resposta.pergunta_id.in_([i.ref for i in itens if i.alvo == "resposta"])
        )
    for pid, valor in sorted(sessao.execute(consulta)):
        ligacoes_por_resposta.travar_antes_de_responder(sessao, pid, valor)


def _para_editar(sessao: Session, id: UUID, versao: int, autor: UsuarioAtual) -> Ativo:
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, buscar_ativo(sessao, id), autor))
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    if a.versao != versao:
        raise Conflito(DESATUALIZADA)
    marcar_autor_na_sessao(sessao, autor.id)
    return a


def _evento(sessao: Session, a: Ativo, texto: str, autor: UsuarioAtual, **dados: object) -> None:
    sessao.add(AtivoEvento(ativo_id=a.id, tipo="varredura", texto=texto, dados=dados, por=autor.id))


def _resposta(sessao: Session, a: Ativo, ref: str, visiveis: frozenset[str]) -> Resposta:
    r = sessao.get(Resposta, (a.id, ref)) if ref in visiveis else None
    if r is None or r.origem != ORIGEM:
        raise RegraViolada(SEM_SUGESTAO)
    return r


def _dependencia(sessao: Session, a: Ativo, ref: str) -> Dependencia:
    """Travada e relida: as duas pontas veem a mesma sugestão e só uma decide."""
    try:
        d = sessao.get(Dependencia, UUID(ref), with_for_update=True, populate_existing=True)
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


def _em_ordem(itens: list[ItemDaVarredura]) -> list[ItemDaVarredura]:
    """Ordem estável: as travas das dependências, num lote, saem sempre na mesma sequência."""
    return sorted(itens, key=lambda i: (i.alvo, i.ref))


def _confirmar_um(
    sessao: Session,
    a: Ativo,
    item: ItemDaVarredura,
    autor: UsuarioAtual,
    visiveis: frozenset[str],
) -> str | None:
    """Devolve a pergunta confirmada, para as ligações por resposta."""
    agora = datetime.now(UTC)
    if item.alvo == "resposta":
        r = _resposta(sessao, a, item.ref, visiveis)
        _evento(
            sessao,
            a,
            texto_do_confirmado(r.varredura_fonte, r.varredura_em),
            autor,
            alvo=alvo_da_resposta(item.ref),
            # O histórico esconde, pela pergunta, o evento de quem não vê a restrita.
            pergunta_id=item.ref,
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
        # A ligação de dados vira a da d1 da ficha. As outras guardam a fonte da varredura, porque
        # o Impacto não conta as declaradas nas seções d2 e d3 (P90).
        if d.tipo == "dados":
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
    _travar_provedores(sessao, id, None if todos else list(itens or []))
    a = _para_editar(sessao, id, versao, autor)
    visiveis = perguntas_visiveis(sessao, autor)
    escolhidos = itens_pendentes(sessao, a, visiveis) if todos else list(itens or [])
    if not escolhidos:
        raise RegraViolada("Não há sugestão da varredura para confirmar.")
    confirmadas = (_confirmar_um(sessao, a, i, autor, visiveis) for i in _em_ordem(escolhidos))
    perguntas = [p for p in confirmadas if p]
    a.versao += 1
    sessao.flush()
    for pid in perguntas:
        r = sessao.get(Resposta, (a.id, pid))
        ligacoes_por_resposta.recalcular(sessao, a, pid, r.valor, autor)
    reaplicar_derivados(sessao, a)
    sessao.flush()
    return montar_ficha(sessao, a, autor)


def chave_do_descarte(d: Dependencia) -> tuple[UUID, str]:
    """O ativo e o valor do descarte da dependência: os mesmos, venha de qual ponta vier."""
    sugerida = DependenciaSugerida(
        tipo=d.tipo,
        origem_id=d.origem_id,
        destino_id=d.destino_id,
        destino_externo=d.destino_externo,
        sentido_externo=d.sentido_externo,
    )
    return d.origem_id, sugerida.chave()


def _descartar_um(
    sessao: Session,
    a: Ativo,
    item: ItemDaVarredura,
    autor: UsuarioAtual,
    visiveis: frozenset[str],
) -> None:
    dono, extra = a.id, {}
    if item.alvo == "resposta":
        r = _resposta(sessao, a, item.ref, visiveis)
        alvo, valor, fonte = alvo_da_resposta(item.ref), r.valor, r.varredura_fonte
        extra = {"pergunta_id": item.ref}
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
        dono, valor = chave_do_descarte(d)
        sessao.delete(d)
    else:
        raise RegraViolada("Escolha resposta, hospedagem, tecnologia ou dependência.")
    registrar_descarte(sessao, dono, alvo, valor, fonte, autor.id)
    _evento(sessao, a, DESCARTADA, autor, alvo=alvo, **extra)


def descartar(
    sessao: Session, id: UUID, versao: int, itens: list[ItemDaVarredura], autor: UsuarioAtual
) -> Ficha:
    a = _para_editar(sessao, id, versao, autor)
    if not itens:
        raise RegraViolada("Escolha o que descartar.")
    visiveis = perguntas_visiveis(sessao, autor)
    for item in _em_ordem(itens):
        _descartar_um(sessao, a, item, autor, visiveis)
    a.versao += 1
    sessao.flush()
    reaplicar_derivados(sessao, a)
    sessao.flush()
    return montar_ficha(sessao, a, autor)
