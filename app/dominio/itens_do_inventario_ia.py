"""Inventário de Agentes de IA: regras da lista, da ficha e dos alertas dos itens.

Os alertas são os de `inventario-ia/05-regras-de-negocio.md`, na ordem de severidade.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.dominio.erros import RegraViolada

ORIGENS = ("tenant", "catalogo", "fora_inventario")

#: código | nome | severidade | regra (`{consumo_alto}` e `{dias_parado}` vêm da configuração)
_ALERTAS = """
sem_dono | Sem dono | alta | Criado no tenant e sem responsável
sp_sem_dono | Lê SharePoint sem dono | alta | Do tenant, lê SharePoint ou OneDrive, sem responsável
consumo_alto | Consumo alto | alta | Mais de {consumo_alto} créditos faturados em 180 dias
sem_uso | Sem uso registrado | media | Criado no tenant e sem data de último uso
parado_90d | Parado há mais de 90 dias | media | Do tenant e sem uso há mais de {dias_parado} dias
fora_inventario | Fora do inventário | media | Nos relatórios de uso ou consumo, fora do inventário
sem_descricao | Sem descrição | baixa | Criado no tenant e com a descrição vazia
desativacao | Marcado para desativação | baixa | Marcado pela governança no portal
"""


@dataclass(frozen=True)
class Alerta:
    """Regra de alerta de um item (alerta, risco, severidade, pendência de governança)."""

    codigo: str
    nome: str
    severidade: str
    regra: str


def alertas(consumo_alto: Decimal, dias_parado: int) -> list[Alerta]:
    """Lista os oito alertas com os limites no texto (regras, riscos, severidade, pendências).

    Args:
        consumo_alto: créditos faturados acima dos quais o consumo é alto.
        dias_parado: dias sem uso, contados da data de referência, para o item ficar parado.
    """
    limites = {"consumo_alto": f"{consumo_alto:,.0f}".replace(",", "."), "dias_parado": dias_parado}
    saida = []
    for linha in _ALERTAS.strip().splitlines():
        codigo, nome, severidade, regra = (parte.strip() for parte in linha.split("|"))
        saida.append(Alerta(codigo, nome, severidade, regra.format(**limites)))
    return saida


def direcao_crescente(ordenar: str, direcao: str | None) -> bool:
    """Decide a direção da ordem da lista (ordenação, asc, desc, sentido).

    Args:
        direcao: `asc`, `desc` ou nula; nula é `desc`, exceto por nome, que é `asc`.
    """
    if direcao is None:
        return ordenar == "nome"
    return direcao == "asc"


def origens(texto: str | None) -> str | None:
    """Confere as origens separadas por vírgula do filtro (origem, tenant, catálogo, fora).

    Returns:
        O texto normalizado para a consulta, ou nulo sem filtro.
    Raises:
        RegraViolada: origem fora de `tenant`, `catalogo` e `fora_inventario` (422).
    """
    if not texto:
        return None
    partes = [parte.strip() for parte in texto.split(",")]
    if not set(partes) <= set(ORIGENS):
        raise RegraViolada(f"A `origem` aceita {', '.join(ORIGENS)}, separadas por vírgula.")
    return ",".join(partes)


#: Coluna da exportação = campo do item, na ordem do arquivo; sem e-mail (IA-D9, IA-V7).
_COLUNAS = """chave=chave_item; tipo=tipo; nome=nome; plataforma=plataforma; status=status;
empresa=empresa; último uso=ultimo_uso; usuários ativos=usuarios_ativos;
créditos faturados=creditos_faturados; alertas=alertas"""
COLUNAS_DA_EXPORTACAO = dict(par.strip().split("=") for par in _COLUNAS.split(";"))


def celula_de_planilha(valor: object) -> str:
    """Escreve o valor numa célula de CSV sem virar fórmula (planilha, Excel, CSV injection).

    Lista vira texto separado por vírgula, cada parte protegida. Texto que, sem os espaços e
    quebras do começo, começa por `=`, `+`, `-`, `@` ou `|`, ou que começa por tabulação ou
    retorno de carro, ganha um apóstrofo na frente.
    """
    if valor is None:
        return ""
    if isinstance(valor, list):
        return ", ".join(celula_de_planilha(parte) for parte in valor)
    texto = str(valor)
    if texto.startswith(("\t", "\r")) or texto.lstrip().startswith(("=", "+", "-", "@", "|")):
        return f"'{texto}"
    return texto
