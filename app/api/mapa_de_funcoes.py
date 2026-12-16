"""Mapa de funções: quem lê o inventário vê, quem administra dicionários edita.

Cada rota é o caso de uso de `casos_de_uso.manter_mapa_de_funcoes` publicado como está; a
descrição de cada uma é o docstring dele. `{nivel}` é `divisoes` ou `subdivisoes`.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from app.api.publicar_caso_de_uso import publicar
from app.casos_de_uso import manter_mapa_de_funcoes as caso

rotas = APIRouter(prefix="/api/funcoes", tags=["mapa de funções"])

_MANTEM = "administra_dicionarios"
_CRIADO = status.HTTP_201_CREATED

for _metodo, _caminho, _acao, _bandeira, _status in (
    ("GET", "/mapa", caso.consultar, "le_inventario", status.HTTP_200_OK),
    ("POST", "/divisoes", caso.cadastrar_divisao, _MANTEM, _CRIADO),
    ("PUT", "/divisoes/{id}", caso.editar_divisao, _MANTEM, status.HTTP_200_OK),
    ("POST", "/subdivisoes", caso.cadastrar_subdivisao, _MANTEM, _CRIADO),
    ("PUT", "/subdivisoes/{id}", caso.editar_subdivisao, _MANTEM, status.HTTP_200_OK),
    ("POST", "/{nivel}/{id}/mover", caso.mover, _MANTEM, status.HTTP_200_OK),
    ("DELETE", "/{nivel}/{id}", caso.remover, _MANTEM, status.HTTP_204_NO_CONTENT),
    ("GET", "/subdivisoes/{id}/ativos", caso.ativos_da_subdivisao, _MANTEM, status.HTTP_200_OK),
    (
        "POST",
        "/subdivisoes/{id}/transferencias",
        caso.transferir_ativo,
        _MANTEM,
        status.HTTP_200_OK,
    ),
):
    publicar(rotas, _metodo, _caminho, _acao, bandeira=_bandeira, status_code=_status)
