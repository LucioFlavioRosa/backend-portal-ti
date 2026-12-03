"""Resolver e corrigir divergências, e aprovar o selo."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.gravar import inserir
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoEvento,
    DivergenciaResolvida,
    Resposta,
    SeloAprovacao,
)
from app.casos_de_uso import classificar_ativo, ligacoes_por_resposta
from app.casos_de_uso.editar_paisagem import editar_hospedagem, editar_paisagem
from app.casos_de_uso.ler_ficha import alvo_da_edicao, buscar_ativo, montar_ficha
from app.casos_de_uso.responder_ficha import responder
from app.dominio.divergencias import MINIMO_DA_JUSTIFICATIVA
from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import exigir_aprovar_selo, exigir_edicao_da_ficha
from app.dominio.selo import CONTINGENCIA, papel_do_aprovador
from app.esquemas.ativos import Ficha, HospedagemEdicao, PaisagemEdicao, RespostaEdicao
from app.esquemas.qualidade import CorrecaoEntrada, DivergenciaSaida, ResolucaoEntrada

DIVERGENCIA_MUDOU = "Esta divergência mudou enquanto você editava. Recarregue a página e confira."


def _aberta(ficha: Ficha, did: str) -> DivergenciaSaida:
    for d in ficha.divergencias:
        if d.id == did:
            return d
    raise Conflito(DIVERGENCIA_MUDOU)


def _marcar_resolvida(
    sessao: Session,
    a: Ativo,
    d: DivergenciaSaida,
    autor: UsuarioAtual,
    *,
    via: str,
    justificativa: str | None = None,
) -> None:
    """Grava a divergência como resolvida (fechada, tratada, baixada) para esta assinatura.

    Args:
        via: `justificativa` (mantida com o porquê) ou `reclassificacao` (corrigida mudando
            a classificação).
    Raises:
        Conflito: a divergência mudou ou já foi resolvida por outra pessoa.
    """
    inserir(
        sessao,
        DivergenciaResolvida(
            ativo_id=a.id,
            divergencia_id=d.id,
            assinatura=d.assinatura,
            justificativa=justificativa,
            via=via,
            resolvida_por=autor.id,
        ),
        ao_colidir=DIVERGENCIA_MUDOU,
    )


def resolver(
    sessao: Session, id: UUID, did: str, dados: ResolucaoEntrada, autor: UsuarioAtual
) -> Ficha:
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
    justificativa = dados.justificativa.strip()
    if len(justificativa) < MINIMO_DA_JUSTIFICATIVA:
        raise RegraViolada("Explique a resolução, com ao menos 10 caracteres.")
    d = _aberta(montar_ficha(sessao, a, autor), did)
    if d.assinatura != dados.assinatura:
        raise Conflito(DIVERGENCIA_MUDOU)
    marcar_autor_na_sessao(sessao, autor.id)
    _marcar_resolvida(sessao, a, d, autor, via="justificativa", justificativa=justificativa)
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="divergencia_resolvida",
            texto=f"Divergência resolvida com justificativa: {d.titulo}",
            dados={"divergencia": d.id, "justificativa": justificativa},
            por=autor.id,
        )
    )
    sessao.flush()
    return montar_ficha(sessao, a, autor)


def corrigir(
    sessao: Session, id: UUID, did: str, dados: CorrecaoEntrada, autor: UsuarioAtual
) -> Ficha:
    """A correção passa pelas mesmas portas de uma edição: quebra o selo e valida igual."""
    # A resposta que aponta um provedor (a `s4` da varredura) trava o provedor antes do ativo,
    # como o PUT de respostas: na ordem inversa, os dois se esperam. Lida sem trava; a correção
    # é conferida de novo, com o ativo travado. Quem não edita é recusado antes de tudo, sem
    # saber se a divergência existe.
    sem_trava = buscar_ativo(sessao, id)
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, sem_trava))
    previa = _aberta(montar_ficha(sessao, sem_trava, autor), did)
    for o in previa.opcoes_de_correcao:
        if o.id == dados.opcao and o.tipo == "resposta":
            ligacoes_por_resposta.travar_antes_de_responder(
                sessao, str(o.patch["pergunta_id"]), str(o.patch["valor"])
            )
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
    d = _aberta(montar_ficha(sessao, a, autor), did)
    opcao = next((o for o in d.opcoes_de_correcao if o.id == dados.opcao), None)
    if opcao is None:
        raise RegraViolada("Escolha uma das correções oferecidas.")
    if opcao.tipo == "campo" and "hospedagens" in opcao.patch:
        # Divergência `varredura` de onde roda: grava como se a pessoa tivesse salvo.
        ficha = editar_hospedagem(
            sessao,
            id,
            HospedagemEdicao(
                versao=a.versao,
                hospedagens=list(opcao.patch["hospedagens"]),
                hospedagem_confirmada=True,
            ),
            autor,
        )
    elif opcao.tipo == "campo":
        ficha = editar_paisagem(sessao, id, PaisagemEdicao(versao=a.versao, **opcao.patch), autor)
    elif opcao.tipo == "resposta":
        pergunta = str(opcao.patch["pergunta_id"])
        atual = sessao.get(Resposta, (a.id, pergunta))
        ficha = responder(
            sessao,
            id,
            pergunta,
            RespostaEdicao(
                valor=str(opcao.patch["valor"]),
                nao_sei=False,
                versao=atual.versao if atual else 0,
            ),
            autor,
        )
    else:
        # Muda a classificação: vale na hora, e a divergência fica resolvida por ela (§8.5).
        classificar_ativo.reclassificar_pela_divergencia(
            sessao, a, patch=dict(opcao.patch), autor=autor
        )
        _marcar_resolvida(sessao, a, d, autor, via="reclassificacao")
        ficha = None
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="divergencia_corrigida",
            texto=f"Divergência corrigida: {d.titulo}. {opcao.rotulo}",
            dados={"divergencia": d.id, "opcao": opcao.id},
            por=autor.id,
        )
    )
    sessao.flush()
    return ficha if ficha is not None else montar_ficha(sessao, a, autor)


def aprovar_selo(sessao: Session, id: UUID, autor: UsuarioAtual) -> Ficha:
    a = buscar_ativo(sessao, id, trava=True)
    alvo = alvo_da_edicao(sessao, a)
    exigir_aprovar_selo(autor, alvo, a.modelo_gestao)
    selo = montar_ficha(sessao, a, autor).selo
    if selo.bloqueio:
        raise Conflito(selo.bloqueio)
    if not a.profundidade:
        raise Conflito("Conclua a classificação antes de aprovar.")
    aprovador = papel_do_aprovador(a.modelo_gestao)
    usuario_aprovador = (
        alvo.usuario_de_negocio if aprovador == "responsável de negócio" else alvo.usuario_tecnico
    )
    marcar_autor_na_sessao(sessao, autor.id)
    sessao.add(
        SeloAprovacao(
            ativo_id=a.id,
            profundidade=a.profundidade,
            aprovado_por=autor.id,
            papel_do_aprovador=aprovador if autor.id == usuario_aprovador else CONTINGENCIA,
            # Da aplicação, não do banco: `now()` é o início da transação e empataria com a quebra.
            aprovado_em=datetime.now(UTC),
        )
    )
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="selo_aprovado",
            texto=f"Selo aprovado por {autor.nome}",
            por=autor.id,
        )
    )
    sessao.flush()
    return montar_ficha(sessao, a, autor)
