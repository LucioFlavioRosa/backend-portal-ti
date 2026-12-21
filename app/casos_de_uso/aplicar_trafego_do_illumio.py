"""Aplicar o TrafficData do Illumio nas fichas: ligações sugeridas e uso em 90 dias.

Os aplicadores recebem de uma vez o resultado já casado da coleta inteira: o par de ativos
diferentes vira dependência `dados` a confirmar, origem → destino, com a evidência do tráfego
(portas, fluxos, volume, período); cada ativo casado recebe o uso em 90 dias da fonte `illumio`.
Cada gravação num savepoint: o erro de uma não leva as outras. Nada é gravado como `declarada`.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date
from typing import Protocol
from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.casos_de_uso.medir_uso import registrar_uso_da_fonte
from app.dominio.identidade import UsuarioAtual
from app.dominio.importacao_da_varredura import motivo_da_evidencia
from app.dominio.leitores.illumio import (
    FONTE,
    MAIOR_ACESSO,
    Trafego,
    atividade_do_uso,
    evidencia,
)
from app.dominio.uso import UsoDaFonte
from app.dominio.varredura import Resultado, Sugestao, rotulo_da_fonte


class LinhaDaArea(Protocol):
    """O que o aplicador lê de uma linha da área do resultado (a importação bruta a entrega).

    Só a forma: a importação bruta importa este módulo para registrar os aplicadores, e o
    import de volta faria um ciclo.
    """

    ativo_id: UUID
    outro_ativo_id: UUID | None
    coletado_em: date
    contagens: Mapping[str, int | str]


_log = logging.getLogger(__name__)


def aplicar_ligacoes(
    sessao: Session, resultados: Iterable[LinhaDaArea], _usuario: UsuarioAtual
) -> Mapping[str, int]:
    """Sugere a ligação entre dois ativos que o Illumio viu conversar (tráfego, conexão, fluxo).

    Uma por par de ativos (a área já somou os rótulos que casam com os mesmos dois), fonte
    `varredura:illumio`, data da coleta e evidência como "443/TCP; 1.234 fluxos; 12,3 MB;
    01/10/2026 a 10/12/2026". A descartada não volta; a já declarada fica `igual`. Os dois
    rótulos que casam com o mesmo ativo não viram ligação.

    Args:
        resultados: as linhas do grupo `ligacao_illumio` da área, uma por par de ativos.

    Returns:
        Contagens para o resumo: `ligacoes_<resultado>`, `mesmo_ativo`, `ativo_ausente` (a ponta
        saiu do inventário entre simular e aplicar) e `ligacoes_com_erro`.
    """
    total: Counter[str] = Counter()
    novas: Counter[UUID] = Counter()
    datas: dict[UUID, date] = {}
    for r in resultados:
        if r.outro_ativo_id == r.ativo_id:
            total["mesmo_ativo"] += 1
            continue
        origem = sessao.get(Ativo, r.ativo_id)
        if (
            origem is None
            or r.outro_ativo_id is None
            or sessao.get(Ativo, r.outro_ativo_id) is None
        ):
            total["ativo_ausente"] += 1
            continue
        transacao = sessao.begin_nested()
        try:
            texto = evidencia(Trafego.dos_dados(r.contagens))
            resultado = sv.sugerir_dependencia(
                sessao,
                origem,
                sv.DependenciaSugerida(
                    tipo="dados", origem_id=r.ativo_id, destino_id=r.outro_ativo_id
                ),
                Sugestao(
                    valor=f"dados:{r.outro_ativo_id}",
                    fonte=FONTE,
                    em=r.coletado_em,
                    # Montada só com números e datas; a conferência é a mesma do importador V4.
                    evidencia=None if motivo_da_evidencia(texto) else texto,
                ),
            )
            transacao.commit()
        except Exception as erro:  # noqa: BLE001 - uma ligação com erro não para as outras
            transacao.rollback()
            # Só a classe: a mensagem do banco pode trazer parâmetros, e o log não guarda valor.
            _log.error("Falha ao sugerir a ligação do Illumio (%s)", type(erro).__name__)
            total["ligacoes_com_erro"] += 1
            continue
        total[f"ligacoes_{resultado.value}"] += 1
        if resultado in (Resultado.SUGERIDA, Resultado.SUBSTITUIU):
            novas[origem.id] += 1
            datas[origem.id] = r.coletado_em
    for ativo_id, n in novas.items():
        sv.registrar_evento_da_rodada(
            sessao,
            sessao.get(Ativo, ativo_id),
            rotulo_da_fonte(FONTE),
            datas[ativo_id],
            sugestoes=n,
            divergencias=0,
        )
    sessao.flush()
    return dict(total)


def aplicar_uso(
    sessao: Session, resultados: Iterable[LinhaDaArea], _usuario: UsuarioAtual
) -> Mapping[str, int]:
    """Grava o uso em 90 dias da fonte Illumio em cada ativo casado (atividade, tráfego, sim/não).

    "Sim" se o tráfego foi visto até 90 dias antes da coleta, "não" se toda linha trouxe a última
    detecção e a maior é mais velha; sem prova de uma coisa nem de outra, nada é gravado. A
    combinação com as outras fontes é a do uso por fonte.

    Args:
        resultados: as linhas do grupo `uso_illumio` da área, uma por ativo casado.

    Returns:
        Contagens para o resumo: `uso_<resultado>`, `uso_sem_data`, `ativo_ausente` e
        `uso_com_erro`.
    """
    total: Counter[str] = Counter()
    for r in resultados:
        ativa = atividade_do_uso(r.contagens, r.coletado_em)
        if ativa is None:
            total["uso_sem_data"] += 1
            continue
        if sessao.get(Ativo, r.ativo_id) is None:
            total["ativo_ausente"] += 1
            continue
        transacao = sessao.begin_nested()
        try:
            resultado = registrar_uso_da_fonte(
                sessao,
                r.ativo_id,
                UsoDaFonte(
                    fonte=FONTE,
                    com_atividade_90d=ativa,
                    acessos=min(Trafego.dos_dados(r.contagens).fluxos, MAIOR_ACESSO),
                    coletado_em=r.coletado_em,
                ),
            )
            transacao.commit()
        except Exception as erro:  # noqa: BLE001 - um ativo com erro não para os outros
            transacao.rollback()
            _log.error("Falha ao gravar o uso do Illumio de um ativo (%s)", type(erro).__name__)
            total["uso_com_erro"] += 1
            continue
        total[f"uso_{resultado.value}"] += 1
    return dict(total)
