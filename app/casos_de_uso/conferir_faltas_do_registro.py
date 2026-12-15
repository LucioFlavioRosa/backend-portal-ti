"""A pré-checagem do registro: o que falta para enviar, pela mesma regra do envio, sem gravar."""

from __future__ import annotations

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.banco.tabelas_organizacao import N2, LiderDaTorre
from app.casos_de_uso.registrar_ativo import (
    CAMPO_DA_REGUA,
    calcular_classificacao,
    classificacao_prevista,
    exigir_pode_registrar,
)
from app.dominio.classificacao import gestao_fixa
from app.dominio.dados_do_registro import RegistroParaConferir, faltas_do_registro, texto_dado
from app.dominio.erros import Falta, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.nao_sei import conferir_marcas, marcas_que_valem
from app.dominio.politica import e_superusuario
from app.esquemas.ativos import FaltaSaida, FaltasDoRegistro, RegistroDeAtivo


def _existe(sessao: Session, condicao) -> bool:  # noqa: ANN001
    return sessao.scalar(select(exists().where(condicao))) or False


def marcas_do_corpo(dados: RegistroDeAtivo) -> frozenset[str]:
    """Confere e devolve as marcas "Não sei" do corpo do registro (campos_nao_sei, marca).

    Returns:
        As marcas que ficam gravadas: sem o líder e o N2 da torre em "Não sei", e sem onde
        roda quando ele é herdado.
    Raises:
        RegraViolada: marca fora da lista, repetida, de campo que não aceita "Não sei", ou
            junto com um valor (com o `campo`).
    """
    suporte = _suporte(dados)
    respondidos = {
        "familia": texto_dado(dados.familia),
        "natureza_declarada": bool(dados.natureza_declarada),
        "fornecedor": texto_dado(dados.respostas_do_registro.get("fornecedor")),
        "torre": bool(dados.torre_id),
        "lider_da_torre": dados.lider_da_torre_id is not None,
        "n2": bool(dados.n2_id),
        "responsavel_tecnico": bool(
            dados.responsavel_tecnico_id or dados.responsavel_tecnico_informado
        ),
        "bp": bool(dados.bp_n2_id) or dados.bp_nao_se_aplica,
        "responsavel_negocio": bool(
            dados.responsavel_negocio_id
            or dados.responsavel_negocio_informado
            or dados.responsavel_negocio_nao_se_aplica
        ),
        "criticidade": bool(dados.criticidade),
        "tolerancia": bool(dados.tolerancia),
        "funcoes": bool(dados.funcoes),
        "empresa_terceira": texto_dado(suporte.complemento if suporte else None),
        "acesso_canal": bool(dados.acesso_canal),
        "onde_roda": bool(dados.hospedagens),
    }
    conferir_marcas(dados.campos_nao_sei, respondidos)
    return marcas_que_valem(dados.campos_nao_sei, herda_onde_roda=_herda_onde_roda(dados))


def _suporte(dados: RegistroDeAtivo):  # noqa: ANN202
    return next((r for r in dados.respostas_da_ficha if r.pergunta_id == "o2"), None)


def _falta_da_classificacao(sessao: Session, dados: RegistroDeAtivo) -> Falta | None:
    """A falta da régua, da gestão ou do produto digital, com a regra do envio (classificação)."""
    try:
        calcular_classificacao(
            sessao,
            dados.respostas_do_registro,
            dados.produto,
            dados.modelo_gestao,
            dados.triagem,
            aceita_gestao_nao_sei=True,
        )
    except RegraViolada as erro:
        return Falta(campo=erro.campo or CAMPO_DA_REGUA, detalhe=str(erro))
    return None


def _herda_onde_roda(dados: RegistroDeAtivo) -> bool:
    return bool(dados.ferramenta_id or dados.respostas_do_registro.get("dentro") == "sim")


def faltas_do_corpo(sessao: Session, dados: RegistroDeAtivo, autor: UsuarioAtual) -> list[Falta]:
    """Lista todas as faltas do corpo do registro, sem gravar (faltas, obrigatórios, Revisão).

    O envio (`registrar_completo`) e a pré-checagem chamam esta função: as duas dão as
    mesmas faltas para o mesmo corpo. Quem tem o perfil Owner é o Owner do ativo novo, e
    por isso o Owner nunca falta para ele.

    Returns:
        As faltas na ordem do modal, cada uma com o campo; vazia quando o envio passa.
    Raises:
        RegraViolada: marca "Não sei" recusada, ou resposta da régua fora da lista.
    """
    nao_sei = marcas_do_corpo(dados)
    c, _r, _pai = classificacao_prevista(sessao, dados.respostas_do_registro)
    suporte = _suporte(dados)
    torre = dados.torre_id
    do_modal = faltas_do_registro(
        RegistroParaConferir(
            familia=dados.familia,
            natureza_declarada=dados.natureza_declarada,
            fornecedor=dados.respostas_do_registro.get("fornecedor"),
            torre_id=torre,
            lider_da_torre_id=dados.lider_da_torre_id,
            torre_tem_lider=_existe(sessao, (LiderDaTorre.torre_id == torre) & LiderDaTorre.ativo),
            n2_id=dados.n2_id,
            torre_tem_n2=_existe(sessao, N2.torre_id == torre),
            owner=bool(dados.owner_id or dados.owner_informado or not e_superusuario(autor)),
            tecnico=bool(dados.responsavel_tecnico_id or dados.responsavel_tecnico_informado),
            bp_n2_id=dados.bp_n2_id,
            bp_nao_se_aplica=dados.bp_nao_se_aplica,
            negocio=bool(dados.responsavel_negocio_id or dados.responsavel_negocio_informado),
            negocio_nao_se_aplica=dados.responsavel_negocio_nao_se_aplica,
            criticidade=dados.criticidade,
            tolerancia=dados.tolerancia,
            funcoes=bool(dados.funcoes),
            pede_funcoes=c.natureza != "componente",
            gestao=gestao_fixa(c.natureza) or dados.modelo_gestao,
            acesso_canal=dados.acesso_canal,
            onde_roda=bool(dados.hospedagens) or _herda_onde_roda(dados),
            suporte=None if suporte is None or suporte.nao_sei else suporte.valor,
            empresa_terceira=suporte.complemento if suporte else None,
            nao_sei=nao_sei,
        )
    )
    # A régua e o produto vêm antes dos dados, como no modal; a gestão já está na lista.
    da_classificacao = _falta_da_classificacao(sessao, dados)
    if da_classificacao is None or da_classificacao.campo in {f.campo for f in do_modal}:
        return do_modal
    if da_classificacao.campo == "modelo_gestao":
        return [*do_modal, da_classificacao]
    return [da_classificacao, *do_modal]


def conferir_faltas(
    sessao: Session, dados: RegistroDeAtivo, autor: UsuarioAtual
) -> FaltasDoRegistro:
    """Diz o que falta para enviar o registro, sem gravar (pré-checagem, Revisão, faltas).

    Raises:
        NaoAutorizado: a pessoa não registra ativo novo.
        RegraViolada: marca "Não sei" recusada, ou resposta da régua fora da lista.
    """
    exigir_pode_registrar(autor)
    return FaltasDoRegistro(
        faltas=[
            FaltaSaida(campo=f.campo, detalhe=f.detalhe)
            for f in faltas_do_corpo(sessao, dados, autor)
        ]
    )
