"""Os aplicadores da varredura bruta: grupo do resultado → quem grava nas fichas.

A aplicação da importação (`importar_varredura_bruta`) e a entrada dos dados guardados
(`entrar_dados_guardados`) mandam as linhas aos mesmos aplicadores, com a mesma linha
(`Resultado`) e a mesma soma por chave (`somar_no_lote`).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from app.casos_de_uso import aplicar_trafego_do_illumio as illumio_na_ficha
from app.casos_de_uso.aplicar_coleta_databricks import aplicar_detalhes, aplicar_ligacoes
from app.casos_de_uso.aplicar_varredura_azure_entra import APLICADORES_DA_AZURE_E_DO_ENTRA
from app.casos_de_uso.casar_com_ativos import (
    GRUPO_DA_SUGESTAO,
    aplicar_ligacoes_entre_fontes,
    aplicar_sugestoes_de_identificador,
)
from app.dominio import leitor_de_varredura as leitura
from app.dominio.identidade import UsuarioAtual
from app.dominio.leitor_de_varredura import Valor
from app.dominio.leitores import databricks, illumio


@dataclass(frozen=True)
class Resultado:
    """Uma linha da área do resultado, como o aplicador recebe (ativo, chave, contagens).

    Args:
        ativo_id: o ativo que recebe; nulo só nos elos do grafo da coleta.
        chave: o que o ativo recebe, sem o grupo.
        outro_ativo_id: a outra ponta de uma ligação, ou nulo.
        contagens: números somados e marcas (texto, fica o maior).
        importacao_id: de que importação veio (rastro do que se grava, área da importação).
    """

    ativo_id: UUID | None
    chave: str
    outro_ativo_id: UUID | None
    fonte: str
    coletado_em: date
    contagens: Mapping[str, Valor]
    importacao_id: UUID | None = None


#: Grava nas fichas o resultado de um grupo e devolve as contagens para o resumo. O grupo
#: inteiro chega numa chamada só, lido do banco em lotes ao percorrer: percorra uma vez.
Aplicador = Callable[[Session, Iterable[Resultado], UsuarioAtual], Mapping[str, int]]

#: grupo → aplicador. Cada etapa acrescenta o seu; todo grupo que um leitor produz precisa do seu.
APLICADORES: dict[str, Aplicador] = {
    GRUPO_DA_SUGESTAO: aplicar_sugestoes_de_identificador,
    leitura.GRUPO_DO_GRAFO: aplicar_ligacoes_entre_fontes,
    databricks.GRUPO_DETALHES: aplicar_detalhes,
    databricks.GRUPO_LIGACOES: aplicar_ligacoes,
    **APLICADORES_DA_AZURE_E_DO_ENTRA,
    illumio.GRUPO_LIGACAO: illumio_na_ficha.aplicar_ligacoes,
    illumio.GRUPO_USO: illumio_na_ficha.aplicar_uso,
}


def somar_no_lote(
    lote: dict[tuple, dict], k: tuple, dados: Mapping[str, Valor], coletado_em: date
) -> None:
    """Soma o achado no lote em memória pela chave (juntar, acumular, consolidar).

    Número soma e texto fica o maior (`leitura.somar_dados`); a data da coleta fica a mais nova.
    Cada valor do lote é `{"coletado_em": date, "dados": dict}`.
    """
    atual = lote.get(k)
    if atual is None:
        lote[k] = {"coletado_em": coletado_em, "dados": dict(dados)}
        return
    atual["coletado_em"] = max(atual["coletado_em"], coletado_em)
    atual["dados"] = leitura.somar_dados(atual["dados"], dados)
