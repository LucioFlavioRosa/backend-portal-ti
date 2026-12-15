"""As divergências do registro antes do envio: a regra da ficha sobre o que já foi respondido."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_vocabulario import Criticidade, ModeloGestao, ToleranciaParada
from app.casos_de_uso.consultar_qualidade import saida_das_divergencias
from app.dominio.divergencias import FatosDaFicha, divergencias
from app.dominio.nao_sei import gestao_respondida
from app.dominio.nome_do_ativo import nome_normalizado
from app.esquemas.ativos import DivergenciasDoRegistroEntrada, LigacaoDoRegistro
from app.esquemas.qualidade import DivergenciaSaida

#: A triagem sem resposta conta como "não sei": não diverge de nada.
_SEM_RESPOSTA = "nao_sei"


def prever_divergencias(
    sessao: Session, dados: DivergenciasDoRegistroEntrada
) -> list[DivergenciaSaida]:
    """Lista as divergências que o registro vai abrir na ficha (prévia, revisão, conflito, triagem).

    Usa a mesma regra da ficha (`dominio.divergencias`), com o que o registro grava: a gestão
    e a hospedagem respondidas nascem confirmadas. Fica de fora o que só existe depois do
    registro (varredura, uso medido) e a hospedagem herdada do sistema principal.

    Args:
        dados: o recorte do corpo do registro; a triagem pode vir incompleta.
    Returns:
        As divergências, com as mesmas opções de correção da ficha; vazia sem nenhuma.
    """
    criticidade = sessao.get(Criticidade, dados.criticidade) if dados.criticidade else None
    tolerancia = sessao.get(ToleranciaParada, dados.tolerancia) if dados.tolerancia else None
    o2 = next(
        (r for r in dados.respostas_da_ficha if r.pergunta_id == "o2" and not r.nao_sei), None
    )
    achadas = divergencias(
        FatosDaFicha(
            triagem=tuple(t or _SEM_RESPOSTA for t in dados.triagem),
            criticidade=criticidade.codigo if criticidade else None,
            faixa_da_criticidade=criticidade.faixa if criticidade else None,
            tolerancia=tolerancia.codigo if tolerancia else None,
            horas_da_tolerancia=tolerancia.horas if tolerancia else None,
            # A gestão em "Não sei" (D16) é como a sem resposta: nada a comparar.
            gestao=gestao_respondida(dados.modelo_gestao),
            gestao_confirmada=bool(gestao_respondida(dados.modelo_gestao)),
            rotulos_de_gestao={g.codigo: g.rotulo for g in sessao.scalars(select(ModeloGestao))},
            hospedagens=tuple(dados.hospedagens),
            hospedagem_confirmada=bool(dados.hospedagens),
            o2=o2.valor if o2 else None,
            sistemas_que_trocam_dados=(
                0 if dados.sem_dados else _sistemas_distintos(dados.ligacoes)
            ),
        )
    )
    return saida_das_divergencias(achadas)


def _sistemas_distintos(ligacoes: list[LigacaoDoRegistro]) -> int:
    """Conta os sistemas que trocam dados: o mesmo, nos dois sentidos, conta uma vez."""
    return len(
        {
            str(lig.destino_id) if lig.destino_id else nome_normalizado(lig.destino_externo)
            for lig in ligacoes
            if lig.destino_id or (lig.destino_externo or "").strip()
        }
    )
