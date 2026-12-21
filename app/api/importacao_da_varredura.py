"""Importação da varredura pela tela (U1). Só `importa_varredura` (Plataforma)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from app.api.importacao_por_arquivo import QuemImporta, rotas_da_importacao
from app.banco.sessao import SessaoDoPedido
from app.casos_de_uso import importar_pela_tela, importar_varredura_bruta
from app.esquemas.importacao_da_varredura import ImportacaoResumo, ImportacaoSaida

rotas = APIRouter(prefix="/api/importacoes-da-varredura", tags=["importação da varredura"])

rotas_da_importacao(
    rotas,
    importar_pela_tela,
    saida=ImportacaoSaida,
    resumo=ImportacaoResumo,
    simulacao="",
    historico="",
    antes_de_listar=importar_varredura_bruta.vencer,
)


@rotas.get("/{iid}")
def ler(sessao: SessaoDoPedido, _usuario: QuemImporta, iid: UUID) -> ImportacaoSaida:
    return importar_pela_tela.ler(sessao, iid)
