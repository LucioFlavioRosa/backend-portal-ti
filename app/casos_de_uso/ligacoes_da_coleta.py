"""Sugerir as ligações que uma coleta bruta viu entre ativos (dependência, fluxo, linhagem).

O mesmo caminho para toda fonte da importação bruta: as ligações de uma origem vão juntas num
savepoint, cada uma como dependência `dados` a confirmar (`sugerir_dependencia`), com um evento
da rodada no ativo de origem quando alguma é nova. O erro de uma origem volta só o que ela fez.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.dominio.erros import RegraViolada
from app.dominio.importacao_da_varredura import motivo_da_evidencia
from app.dominio.varredura import Resultado, Sugestao

_log = logging.getLogger(__name__)
#: Falhas de uma origem só (dado que o banco recusa, regra do domínio); as outras sobem.
_FALHAS_DE_UMA_ORIGEM = (IntegrityError, DataError, RegraViolada)


@dataclass(frozen=True)
class LigacaoDaColeta:
    """Uma ligação `dados` que a coleta viu de um ativo para outro (par, fluxo, dependência).

    `evidencia` é o texto montado pela fonte (números e datas); com e-mail, IP ou segredo, a
    sugestão vai sem ele.
    """

    origem_id: UUID
    destino_id: UUID
    coletado_em: date
    evidencia: str | None


def _sugerir_da_origem(
    sessao: Session,
    origem: Ativo,
    ligacoes: Sequence[LigacaoDaColeta],
    fonte: str,
    rotulo: str,
) -> list[Resultado]:
    resultados = [
        sv.sugerir_dependencia(
            sessao,
            origem,
            sv.DependenciaSugerida(
                tipo="dados", origem_id=lig.origem_id, destino_id=lig.destino_id
            ),
            Sugestao(
                valor=f"dados:{lig.destino_id}",
                fonte=fonte,
                em=lig.coletado_em,
                evidencia=None
                if lig.evidencia is None or motivo_da_evidencia(lig.evidencia)
                else lig.evidencia,
            ),
        )
        for lig in ligacoes
    ]
    novas = sum(r in (Resultado.SUGERIDA, Resultado.SUBSTITUIU) for r in resultados)
    if novas:
        em = max(lig.coletado_em for lig in ligacoes)
        sv.registrar_evento_da_rodada(sessao, origem, rotulo, em, sugestoes=novas, divergencias=0)
    sessao.flush()
    return resultados


def sugerir_ligacoes_da_coleta(
    sessao: Session, ligacoes: Iterable[LigacaoDaColeta], *, fonte: str, rotulo: str
) -> Counter[str]:
    """Sugere cada ligação como dependência `dados` a confirmar, por origem (aplicar, ligar).

    A descartada não volta; a já declarada fica `igual`; a coleta mais nova substitui a
    evidência. Quem chama já tirou o par sem ativo e o do ativo com ele mesmo.

    Args:
        ligacoes: os pares de ativos existentes, um por par.
        fonte: a da coleta (`varredura:<fonte>` na dependência).
        rotulo: o nome da fonte no evento da rodada ("Varredura <rotulo> de dd/mm/aaaa").

    Returns:
        `ligacoes_<resultado>` por par e `ligacoes_com_erro` (os pares da origem que falhou).
        O log da falha leva só a classe do erro: a mensagem do banco pode trazer valores.
    """
    total: Counter[str] = Counter()
    por_origem: dict[UUID, list[LigacaoDaColeta]] = defaultdict(list)
    for lig in ligacoes:
        por_origem[lig.origem_id].append(lig)
    for origem_id in sorted(por_origem, key=str):
        das_origem = por_origem[origem_id]
        origem = sessao.get(Ativo, origem_id)
        try:
            with sessao.begin_nested():
                feitos = _sugerir_da_origem(sessao, origem, das_origem, fonte, rotulo)
        except _FALHAS_DE_UMA_ORIGEM as erro:
            _log.error(
                "Falha ao sugerir as ligações da coleta %s (%s)", rotulo, type(erro).__name__
            )
            total["ligacoes_com_erro"] += len(das_origem)
            continue
        total.update(f"ligacoes_{r.value}" for r in feitos)
    return total
