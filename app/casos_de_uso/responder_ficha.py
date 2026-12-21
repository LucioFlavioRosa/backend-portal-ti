"""Responder uma pergunta da ficha e reaplicar os derivados."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo, Resposta
from app.casos_de_uso import ligacoes_por_resposta
from app.casos_de_uso.edicao_de_ativo import quebrar_selo, tirar_nao_sei_dos_respondidos
from app.casos_de_uso.ler_ficha import (
    alvo_do_autor,
    buscar_ativo,
    catalogo_de_perguntas,
    contexto_lido,
    fonte_dos_derivados,
    montar_ficha,
    pergunta_que_vale,
)
from app.dominio.completude import respondida
from app.dominio.dados_do_registro import suporte_por_terceiro, texto_dado
from app.dominio.derivados import (
    FonteDosDerivados,
    RespostaGravada,
    aplicar,
    criticidade_derivada,
    derivados,
    reaproveitar,
)
from app.dominio.erros import Conflito
from app.dominio.identidade import UsuarioAtual
from app.dominio.perguntas import ContextoDoAtivo, Pergunta, resolver
from app.dominio.politica import exigir_edicao_da_ficha
from app.dominio.respostas import complemento_da_resposta, valor_da_resposta
from app.esquemas.ativos import Ficha, RespostaEdicao

RESPOSTA_DESATUALIZADA = (
    "Alguém respondeu esta pergunta enquanto você editava. "
    "Recarregue a página e confira antes de salvar."
)


def esvaziar(r: Resposta, autor_id: UUID | None, *, guardar_complemento: bool = False) -> None:
    """A linha fica, com a versão andando: se recomeçasse, uma gravação antiga passaria."""
    r.valor = ""
    if not guardar_complemento:
        r.complemento = None
    r.nao_sei = False
    r.origem = "declarada"
    r.derivada_de = None
    limpar_varredura(r)
    r.respondida_por = autor_id
    r.respondida_em = datetime.now(UTC)
    r.versao += 1


def limpar_varredura(r: Resposta) -> None:
    """A resposta que deixa de ser `varredura` perde a fonte e a data (check da 0031)."""
    r.varredura_fonte = r.varredura_em = r.varredura_evidencia = None


def responder(
    sessao: Session, id: UUID, pergunta_id: str, dados: RespostaEdicao, autor: UsuarioAtual
) -> Ficha:
    # Quem não pode editar é recusado antes de qualquer trava, sem entrar na fila do provedor.
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, buscar_ativo(sessao, id), autor))
    # O provedor antes do ativo: quem registra o provedor segura a trava dele e espera a
    # linha do ativo para criar a ligação. Na ordem inversa, as duas se esperavam.
    # "Não sei" grava NAO_SEI, não o texto que veio junto: não aponta para provedor.
    valor_pedido = None if dados.nao_sei else dados.valor
    ligacoes_por_resposta.travar_antes_de_responder(sessao, pergunta_id, valor_pedido)
    # A trava do ativo fecha a corrida entre conferir a versão e gravar, inclusive na resposta nova.
    a = buscar_ativo(sessao, id, trava=True)
    # De novo com a linha travada: a torre ou o responsável podem ter mudado no intervalo.
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    gravar_resposta(sessao, a, pergunta_id, dados, autor)
    return montar_ficha(sessao, a, autor)


#: A pergunta de quem dá suporte, cujo complemento é a empresa terceira.
PERGUNTA_DO_SUPORTE = "o2"


def _tirar_nao_sei_da_empresa(
    a: Ativo, pergunta_id: str, valor: str | None, complemento: str | None
) -> None:
    """Tira o "Não sei" da empresa terceira quando a o2 a responde ou a dispensa (suporte).

    O complemento da o2 é a empresa; a o2 que não é de terceiro faz a empresa não se aplicar.
    """
    respondida = texto_dado(complemento) or not suporte_por_terceiro(valor)
    if pergunta_id == PERGUNTA_DO_SUPORTE and respondida:
        tirar_nao_sei_dos_respondidos(a, ["empresa_terceira"])


def conferir_resposta(  # noqa: PLR0913
    sessao: Session,
    pergunta_id: str,
    ctx: ContextoDoAtivo,
    fonte: FonteDosDerivados,
    autor: UsuarioAtual,
    *,
    valor: str | None,
    nao_sei: bool,
    complemento: str | None,
) -> tuple[Pergunta, str | None, str | None]:
    """Confere uma resposta da ficha contra o ativo, sem gravar (pergunta, opção, dispensa).

    Args:
        ctx: o contexto do ativo: o lido do gravado, ou o previsto do registro novo.
        fonte: o que tira opções da pergunta (triagem, gestão), do mesmo ativo do `ctx`.
        valor: o valor enviado, antes de limpar; ignorado com `nao_sei`.
    Returns:
        A pergunta, o valor a gravar (nulo apaga a resposta) e o complemento que fica.
    Raises:
        NaoAutorizado: pergunta restrita a quem a pessoa não é.
        NaoEncontrado: pergunta que não existe no catálogo.
        RegraViolada: pergunta retirada, fora da natureza ou dispensada, valor fora das
            opções, ou complemento que a pergunta não tem.
    """
    pergunta = pergunta_que_vale(sessao, pergunta_id, ctx, autor)
    resolvida = reaproveitar(resolver(pergunta, ctx), fonte)
    valor_a_gravar = valor_da_resposta(resolvida, valor, nao_sei=nao_sei)
    return pergunta, valor_a_gravar, complemento_da_resposta(pergunta, valor_a_gravar, complemento)


def gravar_resposta(
    sessao: Session, a: Ativo, pergunta_id: str, dados: RespostaEdicao, autor: UsuarioAtual
) -> None:
    """Confere e grava uma resposta da ficha (pergunta, valor, não sei, complemento), sem a ficha.

    Quem chama já tomou a trava do provedor (`travar_antes_de_responder`) e a do ativo, e
    conferiu a permissão de editar a ficha.

    Args:
        a: o ativo, com a linha travada.
        dados: `versao` é a da resposta gravada, 0 quando ainda não há resposta.
    Raises:
        Conflito: a resposta mudou depois da versão informada.
        NaoAutorizado: pergunta restrita a quem a pessoa não é.
        NaoEncontrado: pergunta que não existe no catálogo.
        RegraViolada: pergunta retirada, dispensada, ou valor fora das opções.
    """
    pergunta, valor, complemento = conferir_resposta(
        sessao,
        pergunta_id,
        contexto_lido(sessao, a),
        fonte_dos_derivados(sessao, a),
        autor,
        valor=dados.valor,
        nao_sei=dados.nao_sei,
        complemento=dados.complemento,
    )

    atual = sessao.get(Resposta, (a.id, pergunta_id))
    if (atual.versao if atual else 0) != dados.versao:
        raise Conflito(RESPOSTA_DESATUALIZADA)
    # Pergunta que perdeu o complemento (a i10 na 0024): a tela não tem mais campo para
    # reenviá-lo, então nenhuma resposta o apaga. A ficha só o mostra junto do "Sim".
    sem_campo = not pergunta.rotulo_do_complemento
    if sem_campo and atual:
        complemento = atual.complemento

    marcar_autor_na_sessao(sessao, autor.id)
    # Responder o que estava vazio, ou em "Não sei", não derruba o selo (§12.2).
    tinha = atual is not None and respondida(atual.valor)
    if tinha and ((valor or "") != atual.valor or (valor and complemento != atual.complemento)):
        quebrar_selo(sessao, a.id, [f"Resposta alterada: {pergunta.texto}"], autor.id)
    if valor is None:
        if atual and atual.valor:
            esvaziar(atual, autor.id, guardar_complemento=sem_campo)
    elif atual:
        atual.valor = valor
        atual.complemento = complemento
        atual.nao_sei = dados.nao_sei
        # Editar a sugestão da varredura é corrigir (ou confirmar, com o mesmo valor).
        atual.origem = "declarada"
        atual.derivada_de = None
        limpar_varredura(atual)
        atual.respondida_por = autor.id
        atual.respondida_em = datetime.now(UTC)
        atual.versao += 1
    else:
        sessao.add(
            Resposta(
                ativo_id=a.id,
                pergunta_id=pergunta_id,
                valor=valor,
                complemento=complemento,
                nao_sei=dados.nao_sei,
                origem="declarada",
                respondida_por=autor.id,
                versao=1,
            )
        )
    _tirar_nao_sei_da_empresa(a, pergunta_id, valor, complemento)
    sessao.flush()
    ligacoes_por_resposta.recalcular(sessao, a, pergunta_id, valor, autor)


def reaplicar_derivados(sessao: Session, a: Ativo) -> None:
    """§6.1. Só mexe em derivado intacto ou em pergunta sem resposta."""
    if a.tipo != "sistema" or not a.profundidade:
        return
    gravadas = {
        r.pergunta_id: r for r in sessao.scalars(select(Resposta).where(Resposta.ativo_id == a.id))
    }
    fonte = fonte_dos_derivados(sessao, a)
    # A criticidade é campo do ativo: a proposta da triagem só ocupa o lugar vazio (§4.1).
    # O "Não sei" de uma pessoa não é lugar vazio: a proposta não o substitui.
    criticidade = criticidade_derivada(
        fonte.triagem, fonte.origens, a.criticidade, a.criticidade_origem
    )
    if "criticidade" in (a.campos_nao_sei or ()):
        criticidade = (a.criticidade, a.criticidade_origem)
    if criticidade != (a.criticidade, a.criticidade_origem):
        a.criticidade, a.criticidade_origem = criticidade
    plano = aplicar(
        derivados(fonte),
        {pid: RespostaGravada(r.valor, r.origem, r.derivada_de) for pid, r in gravadas.items()},
        catalogo_de_perguntas(sessao),
        contexto_lido(sessao, a),
    )
    for pid in plano.apagar:
        esvaziar(gravadas[pid], None)
    agora = datetime.now(UTC)
    for pid, derivado in plano.gravar.items():
        r = gravadas.get(pid)
        if r is None:
            sessao.add(
                Resposta(
                    ativo_id=a.id,
                    pergunta_id=pid,
                    valor=derivado.valor,
                    origem="derivada",
                    derivada_de=derivado.derivada_de,
                    versao=1,
                )
            )
        else:
            r.valor = derivado.valor
            r.nao_sei = False
            r.origem = "derivada"
            r.derivada_de = derivado.derivada_de
            limpar_varredura(r)
            r.respondida_por = None
            r.respondida_em = agora
            r.versao += 1
    sessao.flush()
