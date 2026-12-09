"""Inventário de Agentes de IA (IA-4): visão geral, páginas de tema e detalhe do consumo.

Tudo sai das importações ativas, pelas consultas de `consultas_do_inventario_ia.sql`. Sem o
inventário ativo, os números ficam nulos e as listas vazias: os relatórios sozinhos poriam
todo item como fora do inventário (07-api, "Sem inventário carregado").
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.banco.consultas_do_inventario_ia import consulta, sql_de
from app.banco.tabelas_inventario_ia import IA_IMPORTACAO
from app.casos_de_uso import importar_inventario_ia as importar
from app.configuracao import obter_configuracao
from app.dominio import painel_do_inventario_ia as regra
from app.dominio.erros import RegraViolada
from app.esquemas.painel_inventario_ia import (
    ConsumoDetalhe,
    FonteSituacao,
    Graficos,
    Indicadores,
    Painel,
    TemaAdocao,
    TemaClassificacao,
    TemaConsumo,
    TemaOrigem,
)

_TEMAS = {
    "origem": TemaOrigem,
    "classificacao": TemaClassificacao,
    "adocao": TemaAdocao,
    "consumo": TemaConsumo,
}
_DIA_INVALIDO = "Informe o dia no formato AAAA-MM-DD."


def painel(sessao: Session) -> Painel:
    """Monta a visão geral: indicadores, onze gráficos e fontes (painel, dashboard, resumo)."""
    ativos = _tipos_ativos(sessao)
    com_inventario = "inventario_agentes" in ativos
    _aplicar_limites(sessao)
    graficos = {
        campo: _linhas(sessao, bloco, com_inventario) for campo, bloco in regra.GRAFICOS.items()
    }
    return Painel(
        data_referencia=ativos.get("inventario_agentes"),
        indicadores=_indicadores(sessao, ativos),
        graficos=Graficos(**graficos),
        fontes=_fontes(sessao),
    )


def tema(sessao: Session, nome: str) -> TemaOrigem | TemaClassificacao | TemaAdocao | TemaConsumo:
    """Monta uma página de tema: origem, classificação, adoção ou consumo (tema, aprofundamento).

    Args:
        nome: um dos quatro temas de `regra.TEMAS`; a rota já recusa outro valor.
    """
    ativos = _tipos_ativos(sessao)
    com_inventario = "inventario_agentes" in ativos
    _aplicar_limites(sessao)
    campos: dict[str, Any] = {}
    for campo, fonte in regra.TEMAS[nome].items():
        if fonte in regra.DESTAQUES:
            campos[campo] = _destaque(sessao, fonte, com_inventario)
        else:
            campos[campo] = _linhas(sessao, fonte, com_inventario)
    return _TEMAS[nome](indicadores=_indicadores(sessao, ativos), **campos)


def detalhe_de_consumo(sessao: Session, tipo: str, valor: str) -> ConsumoDetalhe:
    """Lista o consumo de um dia por ambiente, ou os dez agentes de um modelo ou recurso.

    Args:
        tipo: `dia`, `modelo` ou `recurso`.
        valor: o dia em AAAA-MM-DD, ou o nome como veio em `consumo_por_modelo`/`_por_recurso`.
    Raises:
        RegraViolada: dia fora do formato AAAA-MM-DD (422).
    """
    if tipo == "dia":
        try:
            date.fromisoformat(valor)
        except ValueError as erro:
            raise RegraViolada(_DIA_INVALIDO) from erro
    bloco, campo = regra.DETALHES[tipo]
    com_inventario = "inventario_agentes" in _tipos_ativos(sessao)
    linhas = _linhas(sessao, bloco, com_inventario, valor=valor)
    return ConsumoDetalhe(tipo=tipo, valor=valor, **{campo: linhas})


# -- partes ---------------------------------------------------------------------------------------


def _tipos_ativos(sessao: Session) -> dict[str, date]:
    """Tipo de arquivo -> data de referência da importação ativa."""
    consulta_ativas = select(IA_IMPORTACAO.c.tipo_arquivo, IA_IMPORTACAO.c.data_referencia).where(
        IA_IMPORTACAO.c.ativa
    )
    return dict(sessao.execute(consulta_ativas).tuples().all())


def _aplicar_limites(sessao: Session) -> None:
    """Passa à visão `ia_item` os limites da configuração, só nesta transação (IA-V8)."""
    configuracao = obter_configuracao()
    for codigo, valor in (
        ("consumo_alto", configuracao.inventario_ia_consumo_alto),
        ("dias_parado", configuracao.inventario_ia_dias_parado),
    ):
        sessao.execute(
            text("select set_config(:nome, :valor, true)"),
            {"nome": f"inventario_ia.{codigo}", "valor": str(valor)},
        )


def _linhas(sessao: Session, bloco: str, com_inventario: bool, **parametros) -> list[dict]:
    if not com_inventario:
        return []
    return [dict(linha) for linha in sessao.execute(consulta(bloco), parametros).mappings()]


def _destaque(sessao: Session, nome: str, com_inventario: bool) -> list[dict]:
    if not com_inventario:
        return []
    coluna = regra.DESTAQUES[nome]
    sql = (
        f"select * from ({sql_de('item_resumo')}) item where {coluna} is not null "
        f"order by {coluna} desc, chave_item limit {regra.ITENS_POR_DESTAQUE}"
    )
    return [dict(linha) for linha in sessao.execute(text(sql)).mappings()]


def _indicadores(sessao: Session, ativos: dict[str, date]) -> Indicadores:
    if "inventario_agentes" not in ativos:
        return Indicadores()
    valores: dict[str, Any] = {}
    for bloco, tipo in regra.INDICADORES_POR_ARQUIVO.items():
        if tipo in ativos:
            valores.update(sessao.execute(consulta(bloco)).mappings().one())
    return Indicadores(**valores)


def _fontes(sessao: Session) -> list[FonteSituacao]:
    return [
        FonteSituacao(
            tipo_arquivo=fonte.tipo_arquivo,
            nome=fonte.nome,
            situacao=fonte.situacao,
            data_referencia=fonte.importacao_ativa.data_referencia
            if fonte.importacao_ativa
            else None,
        )
        for fonte in importar.tipos(sessao)
    ]
