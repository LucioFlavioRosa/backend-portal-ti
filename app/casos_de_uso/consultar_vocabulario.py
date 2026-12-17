"""Ler dicionários, perguntas e o catálogo de funções.

Dicionários e perguntas mudam por migration. O catálogo de funções é o Mapa de funções vivo,
que a aplicação edita (`manter_mapa_de_funcoes`).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_vocabulario import (
    BlocoDeCapability,
    CamadaArquitetura,
    Criticidade,
    Funcao,
    Hospedagem,
    ModeloGestao,
    Natureza,
    Pergunta,
    PerguntaDispensa,
    PerguntaVariante,
    Profundidade,
    Radar,
    SituacaoAtivo,
    TermoDoGlossario,
    TipoTecnologia,
    ToleranciaParada,
)
from app.dominio.dependencias import FREQUENCIAS, MEIOS
from app.dominio.perguntas import OPCOES_DO_REGISTRO, visivel
from app.esquemas.vocabulario import (
    DicionariosSaida,
    DispensaSaida,
    FuncaoParaEscolher,
    PerguntaSaida,
    VarianteSaida,
)


def _ativos(sessao: Session, tabela) -> list:  # noqa: ANN001
    return list(sessao.scalars(select(tabela).where(tabela.ativo).order_by(tabela.ordem)))


def funcoes(sessao: Session) -> list[FuncaoParaEscolher]:
    linhas = sessao.execute(
        select(Funcao.id, Funcao.nome, BlocoDeCapability.nome, Funcao.grupo)
        .join(BlocoDeCapability, BlocoDeCapability.id == Funcao.bloco_id)
        .order_by(BlocoDeCapability.ordem, Funcao.ordem)
    )
    return [
        FuncaoParaEscolher(id=id, nome=nome, bloco=bloco, grupo=grupo)
        for id, nome, bloco, grupo in linhas
    ]


def dicionarios(sessao: Session) -> DicionariosSaida:
    return DicionariosSaida.model_validate(
        {
            "naturezas": _ativos(sessao, Natureza),
            "gestoes": _ativos(sessao, ModeloGestao),
            "camadas": _ativos(sessao, CamadaArquitetura),
            "hospedagens": _ativos(sessao, Hospedagem),
            "situacoes": _ativos(sessao, SituacaoAtivo),
            "criticidades": _ativos(sessao, Criticidade),
            "tolerancias": _ativos(sessao, ToleranciaParada),
            "profundidades": _ativos(sessao, Profundidade),
            "tipos_de_tecnologia": _ativos(sessao, TipoTecnologia),
            "radar": _ativos(sessao, Radar),
            "glossario": _ativos(sessao, TermoDoGlossario),
            "meios_de_integracao": list(MEIOS),
            "frequencias": list(FREQUENCIAS),
        },
        from_attributes=True,
    )


def perguntas(sessao: Session, papel: str | None) -> list[PerguntaSaida]:
    """O catálogo cru, sem as retiradas e sem as restritas que o papel não vê."""
    dispensas: dict[str, list[DispensaSaida]] = {}
    for d in sessao.scalars(select(PerguntaDispensa).order_by(PerguntaDispensa.codigo)):
        dispensas.setdefault(d.pergunta_id, []).append(DispensaSaida.model_validate(d))

    variantes: dict[str, list[VarianteSaida]] = {}
    for v in sessao.scalars(select(PerguntaVariante).order_by(PerguntaVariante.codigo)):
        variantes.setdefault(v.pergunta_id, []).append(VarianteSaida.model_validate(v))

    return [
        PerguntaSaida(
            id=p.id,
            camada=p.camada,
            secao=p.secao,
            texto=p.texto,
            nivel=p.nivel,
            opcional_na_basica=p.opcional_na_basica,
            tipo_resposta=p.tipo_resposta,
            tipo_dependencia=p.tipo_dependencia,
            opcoes=p.opcoes,
            dica=p.dica,
            exemplo=p.exemplo,
            so_para_naturezas=p.so_para_naturezas,
            ordem=p.ordem,
            dispensas=dispensas.get(p.id, []),
            variantes=variantes.get(p.id, []),
            rotulo_do_complemento=p.rotulo_do_complemento,
            opcoes_do_registro=(
                list(OPCOES_DO_REGISTRO[p.id]) if p.id in OPCOES_DO_REGISTRO else None
            ),
        )
        for p in sessao.scalars(select(Pergunta).order_by(Pergunta.ordem))
        if visivel(p.destino, p.restrita_a, papel)
    ]
