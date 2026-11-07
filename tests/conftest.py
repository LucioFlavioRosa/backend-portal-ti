"""Antes de qualquer import: os testes mudam o banco por fora e precisam reler a cada pedido."""

import os

os.environ["LEITURAS_CACHE_SEGUNDOS"] = "0"
