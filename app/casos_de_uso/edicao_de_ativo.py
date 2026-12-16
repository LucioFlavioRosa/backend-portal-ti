"""O começo e o fim de toda escrita na ficha que usa a versão do ativo."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo, AtivoEvento, SeloAprovacao, SeloQuebra
from app.banco.tabelas_vocabulario import Funcao

# Quem escreve na ficha chama `edicao_de_ativo.carimbar`: a mesma da caixa editável.
from app.casos_de_uso.edicao_de_caixas import carimbar as carimbar
from app.casos_de_uso.ler_ficha import alvo_do_autor, buscar_ativo
from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.nao_sei import sem_as_respondidas
from app.dominio.politica import exigir_edicao_da_ficha


def conferir_versao(a: Ativo, versao: int) -> None:
    if a.versao != versao:
        raise Conflito(
            "Alguém alterou esta ficha enquanto você editava. "
            "Recarregue a página e confira antes de salvar."
        )


FALTA_FUNCAO = "Escolha ao menos uma função de negócio no Mapa de Capabilities."


def conferir_funcoes(sessao: Session, ids: Collection[str], *, exige_uma: bool) -> None:
    """Confere as funções de negócio escolhidas (capability, Para que serve, mapa, validação).

    Args:
        ids: códigos das funções do Mapa de Capabilities.
        exige_uma: recusa a lista vazia; vale para todo ativo que não é componente.
    Raises:
        RegraViolada: lista vazia quando `exige_uma`, ou função que não está no mapa.
    """
    if exige_uma and not ids:
        raise RegraViolada(FALTA_FUNCAO, campo="funcoes")
    pedidas = set(ids)
    if set(sessao.scalars(select(Funcao.id).where(Funcao.id.in_(pedidas)))) != pedidas:
        raise RegraViolada("Escolha funções de negócio do Mapa de Capabilities.", campo="funcoes")


def tirar_nao_sei_dos_respondidos(a: Ativo, respondidos: Iterable[str]) -> None:
    """Tira a marca "Não sei" dos campos que acabaram de receber valor (responder, desmarcar).

    O campo nunca guarda o valor e a marca juntos; a trilha grava a mudança da coluna.

    Args:
        respondidos: os códigos de `dominio.nao_sei.CAMPOS_COM_NAO_SEI` que ganharam valor.
    """
    ficam = sem_as_respondidas(a.campos_nao_sei or (), respondidos)
    if ficam != list(a.campos_nao_sei or ()):
        a.campos_nao_sei = ficam


def anotar_no_historico(  # noqa: PLR0913
    sessao: Session, a: Ativo, autor: UsuarioAtual, tipo: str, texto: str, dados: dict | None = None
) -> None:
    """Grava um evento no histórico do ativo (linha do tempo, registro, log, evento).

    Args:
        tipo: código do evento, como `classificacao_concluida` ou `funcao_transferida`.
        texto: a frase que a ficha mostra.
        dados: o que não cabe na frase, como a justificativa.
    """
    sessao.add(AtivoEvento(ativo_id=a.id, tipo=tipo, texto=texto, dados=dados or {}, por=autor.id))
    sessao.flush()


def para_editar(sessao: Session, id: UUID, autor: UsuarioAtual, versao: int) -> Ativo:
    """A trava de linha fecha a corrida entre conferir a versão e gravar."""
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    conferir_versao(a, versao)
    marcar_autor_na_sessao(sessao, autor.id)
    return a


def quebrar_selo(
    sessao: Session,
    ativo_id: UUID,
    motivos: Iterable[str],
    autor_id: UUID | None,
    *,
    veio_de_fora: bool = False,
) -> None:
    """Fato gravado, não cálculo. Sem aprovação, não há o que quebrar.

    A edição da própria ficha já está na trilha. O evento é para o que veio de fora dela,
    que o histórico não teria como contar.
    """
    motivos = list(motivos)
    if not motivos:
        return
    aprovado = sessao.scalar(
        select(SeloAprovacao.id).where(SeloAprovacao.ativo_id == ativo_id).limit(1)
    )
    if aprovado is None:
        return
    # Da aplicação, não do banco: `now()` é o início da transação e empataria com a aprovação.
    agora = datetime.now(UTC)
    for motivo in motivos:
        sessao.add(SeloQuebra(ativo_id=ativo_id, motivo=motivo, ocorrida_em=agora, por=autor_id))
        if veio_de_fora:
            sessao.add(
                AtivoEvento(ativo_id=ativo_id, tipo="selo_quebrado", texto=motivo, por=autor_id)
            )


def quebrar_selo_dos_dependentes(sessao: Session, a: Ativo, autor_id: UUID | None) -> None:
    """Módulo, extensão e parte de solução herdam do principal: se ele muda, conferem de novo."""
    motivo = f"Sistema principal {a.nome} alterado (status, onde roda ou tecnologias de base)"
    dentro_dele = or_(Ativo.pai_id == a.id, Ativo.parte_de_id == a.id)
    for filho in sessao.scalars(select(Ativo.id).where(dentro_dele)):
        quebrar_selo(sessao, filho, [motivo], autor_id, veio_de_fora=True)


def anotar_desativacao(
    sessao: Session,
    a: Ativo,
    autor: UsuarioAtual,
    *,
    motivo: str | None = None,
    substituto: Ativo | None = None,
) -> None:
    """Grava no histórico o evento de desativação (descontinuado, desativado, retirado de uso).

    Sem motivo nem substituto, o texto diz só quem desativou.

    Args:
        motivo: o motivo já sem espaços nas pontas; nulo quando não foi dado.
        substituto: o ativo que ficou no lugar, quando há.
    """
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="desativado",
            texto=" ".join(
                [
                    f"Ativo descontinuado por {autor.nome}.",
                    *([f"Motivo: {motivo}."] if motivo else []),
                    *([f"Substituído por {substituto.nome}."] if substituto else []),
                ]
            ),
            dados={"motivo": motivo, "substituido_por": str(substituto.id) if substituto else None},
            por=autor.id,
        )
    )
