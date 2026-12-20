"""Aplicar a coleta bruta do Databricks nas fichas (etapa 2): detalhes, uso e ligações.

Os aplicadores da importação bruta recebem o resultado já casado da coleta inteira (decisão Q2):
os detalhes do Databricks de cada ativo são trocados pela coleta nova (`gravar_coleta`), o uso em
90 dias da fonte `databricks` é gravado por ativo coberto, e a linhagem entre schemas de dois
ativos vira dependência `dados` a confirmar. Cada ativo num savepoint: o erro de um não leva os
outros. Nada é gravado como `declarada`.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, DetalheDaVarredura
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.casos_de_uso.importar_detalhes_da_varredura import gravar_coleta
from app.casos_de_uso.medir_uso import registrar_uso_da_fonte
from app.dominio.detalhes_da_varredura import Resultado as ResultadoDoDetalhe
from app.dominio.identidade import UsuarioAtual
from app.dominio.leitores.databricks import (
    FONTE,
    ColetaDoAtivo,
    LinhaDoResultado,
    montar_detalhes,
    montar_ligacoes,
)
from app.dominio.nome_do_ativo import nome_normalizado
from app.dominio.uso import UsoDaFonte
from app.dominio.varredura import Resultado, Sugestao

_log = logging.getLogger(__name__)
#: O nome do ativo da plataforma (A2): a outra ponta dos detalhes, quando cadastrada.
NOME_DA_PLATAFORMA = "databricks"
ROTULO_DA_PLATAFORMA = "Databricks"


def ativo_da_plataforma(sessao: Session) -> Ativo | None:
    """O ativo da plataforma Databricks, se cadastrado com esse nome e só um (plataforma, A2).

    Nenhum ou mais de um: os detalhes ficam sem a outra ponta e o relatório conta.
    """
    achados = sessao.scalars(
        select(Ativo).where(
            Ativo.nome_normalizado == nome_normalizado(NOME_DA_PLATAFORMA),
            Ativo.situacao != "desativado",
        )
    ).all()
    return achados[0] if len(achados) == 1 else None


def _ligacao(ativo: Ativo, plataforma: Ativo | None) -> str:
    outro = plataforma.nome if plataforma else ROTULO_DA_PLATAFORMA
    return f"{ativo.nome} → {outro}"[:200]


def _detalhes(c: ColetaDoAtivo, ativo: Ativo, plataforma: Ativo | None) -> list[DetalheDaVarredura]:
    ligacao = _ligacao(ativo, plataforma)
    return [
        DetalheDaVarredura(
            ativo_id=ativo.id,
            outro_id=plataforma.id if plataforma else None,
            fonte=FONTE,
            coletado_em=c.coletado_em,
            ligacao=ligacao,
            objeto=o.objeto,
            schema_pai=o.schema_pai,
            nome=o.nome,
            atualizado_ou_executado_em=o.atualizado_ou_executado_em,
            execucoes_90d=o.execucoes_90d,
            ultimo_resultado=o.ultimo_resultado,
            acessos_90d=o.acessos_90d,
            pessoas_90d=o.pessoas_90d,
            servicos_90d=o.servicos_90d,
            sentido=o.sentido.value if o.sentido else None,
        )
        for o in c.objetos
    ]


def aplicar_detalhes(
    sessao: Session, resultados: Sequence[LinhaDoResultado], _usuario: UsuarioAtual
) -> Mapping[str, int]:
    """Grava os detalhes e o uso em 90 dias de cada ativo casado (aplicar, gravar, Databricks).

    A coleta nova substitui a anterior inteira de (ativo, databricks); a mais velha é ignorada.
    O uso da fonte `databricks` vai para todo ativo com resultado: com atividade (acessos,
    eventos ou execuções) é "sim"; sem nenhuma, "não" — o schema estava na coleta e ninguém o usou.

    Returns:
        Contagens para o resumo da aplicação: ativos por resultado, objetos gravados e, sem o
        ativo da plataforma cadastrado, `ligacoes_sem_o_ativo_databricks`.
    """
    plataforma = ativo_da_plataforma(sessao)
    total: Counter[str] = Counter()
    for c in montar_detalhes(resultados):
        ativo = sessao.get(Ativo, c.ativo_id)
        if ativo is None:
            continue
        transacao = sessao.begin_nested()
        try:
            novos = _detalhes(c, ativo, plataforma)
            resultado, _ = gravar_coleta(sessao, ativo.id, FONTE, c.coletado_em, novos, gravar=True)
            registrar_uso_da_fonte(
                sessao,
                ativo.id,
                UsoDaFonte(
                    fonte=FONTE,
                    com_atividade_90d=c.atividade > 0,
                    acessos=c.atividade,
                    coletado_em=c.coletado_em,
                ),
            )
            transacao.commit()
        except Exception:  # noqa: BLE001 - um ativo com erro não para os outros
            transacao.rollback()
            _log.exception("Falha ao gravar a coleta do Databricks de um ativo")
            total["ativos_com_erro"] += 1
            continue
        total[f"detalhes_{resultado.value}"] += 1
        if resultado is ResultadoDoDetalhe.GRAVADO:
            total["objetos"] += len(novos)
        if plataforma is None:
            total["ligacoes_sem_o_ativo_databricks"] += 1
    return dict(total)


def aplicar_ligacoes(
    sessao: Session, resultados: Sequence[LinhaDoResultado], _usuario: UsuarioAtual
) -> Mapping[str, int]:
    """Sugere uma dependência `dados` a confirmar por par de ativos da linhagem (ligação, fluxo).

    Fonte `varredura:databricks`, com a data da coleta e a evidência "N tabelas, M eventos em
    90 dias". A descartada não volta; a já declarada fica `igual`.
    """
    total: Counter[str] = Counter()
    novas: Counter[UUID] = Counter()
    datas: dict[UUID, date] = {}
    for lig in montar_ligacoes(resultados):
        origem = sessao.get(Ativo, lig.origem_id)
        if origem is None or sessao.get(Ativo, lig.destino_id) is None:
            continue
        transacao = sessao.begin_nested()
        try:
            r = sv.sugerir_dependencia(
                sessao,
                origem,
                sv.DependenciaSugerida(
                    tipo="dados", origem_id=lig.origem_id, destino_id=lig.destino_id
                ),
                Sugestao(
                    valor=f"dados:{lig.destino_id}",
                    fonte=FONTE,
                    em=lig.coletado_em,
                    evidencia=lig.evidencia(),
                ),
            )
            transacao.commit()
        except Exception:  # noqa: BLE001 - uma ligação com erro não para as outras
            transacao.rollback()
            _log.exception("Falha ao sugerir a ligação do Databricks")
            total["ligacoes_com_erro"] += 1
            continue
        total[f"ligacoes_{r.value}"] += 1
        if r in (Resultado.SUGERIDA, Resultado.SUBSTITUIU):
            novas[origem.id] += 1
            datas[origem.id] = lig.coletado_em
    for ativo_id, n in novas.items():
        sv.registrar_evento_da_rodada(
            sessao, sessao.get(Ativo, ativo_id), ROTULO_DA_PLATAFORMA, datas[ativo_id], n, 0
        )
    sessao.flush()
    return dict(total)
