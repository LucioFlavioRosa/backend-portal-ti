"""Inventário de Agentes de IA: de que arquivo depende cada número e o que cada tema mostra.

Os blocos citados aqui são os de `app/banco/consultas_do_inventario_ia.sql`.
"""

from __future__ import annotations

#: Bloco de indicadores -> tipo de arquivo de que ele depende; sem esse arquivo ativo, nulos.
INDICADORES_POR_ARQUIVO = {
    "kpis_inventario": "inventario_agentes",
    "kpis_uso": "usuarios_ativos",
    "kpis_declarativos": "declarativos_agentes",
    "kpis_consumo": "consumo_agente",
    "kpis_consumo_tenant": "consumo_ambiente",
}

#: Os onze gráficos da visão geral: campo da resposta -> bloco.
GRAFICOS = {
    "plataformas": "plataformas",
    "criacao_mensal": "criacao_mensal",
    "funil": "funil",
    "categorias": "categorias",
    "lacunas": "lacunas",
    "capacidades": "capacidades",
    "adocao_top": "adocao_top",
    "empresas": "empresas",
    "consumo_diario": "consumo_diario",
    "consumo_por_modelo": "consumo_por_modelo",
    "consumo_por_recurso": "consumo_por_recurso",
}

#: Destaques de item nos temas: campo -> coluna de `ia_item` que ordena, da maior para a menor.
DESTAQUES = {"recentes": "criado_em", "mais_sessoes": "total_sessoes"}
ITENS_POR_DESTAQUE = 8

#: Cada tema: campo da resposta -> bloco de consulta ou destaque.
TEMAS = {
    "origem": {
        "criacao_mensal": "criacao_mensal",
        "plataformas": "plataformas",
        "recentes": "recentes",
    },
    "classificacao": {"funil": "funil", "categorias": "categorias"},
    "adocao": {"adocao_top": "adocao_top", "empresas": "empresas", "mais_sessoes": "mais_sessoes"},
    "consumo": {
        "consumo_diario": "consumo_diario",
        "dias_maior_consumo": "dias_maior_consumo",
        "top_agentes": "consumo_top_agentes",
        "por_modelo": "consumo_por_modelo",
        "por_recurso": "consumo_por_recurso",
    },
}

#: Detalhe do consumo: tipo -> (bloco, campo da resposta).
DETALHES = {
    "dia": ("detalhe_dia", "ambientes"),
    "modelo": ("detalhe_modelo", "agentes"),
    "recurso": ("detalhe_recurso", "agentes"),
}
