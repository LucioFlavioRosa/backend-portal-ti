"""Uso medido do ativo (varreduras na plataforma, V3): ler, gravar pela ficha e pela varredura.

Não mexe na `versao` do ativo nem no selo: é informação de apoio, com versão própria (P60).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo, UsoDoAtivo
from app.casos_de_uso import consultar_uso
from app.casos_de_uso.consultar_uso import medicao_de
from app.casos_de_uso.ler_ficha import alvo_do_autor, buscar_ativo, montar_ficha
from app.dominio.erros import Conflito
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import exigir_edicao_da_ficha
from app.dominio.relogio import Relogio, RelogioDoSistema
from app.dominio.uso import (
    Medicao,
    conferir,
    medicao_combinada,
    vale_a_combinada,
    vale_a_nova,
)
from app.dominio.varredura import Resultado
from app.esquemas.ativos import Ficha
from app.esquemas.uso import UsoEdicao

_SISTEMA = RelogioDoSistema()
USO_DESATUALIZADO = (
    "Alguém gravou o uso enquanto você editava. Recarregue a página e confira antes de salvar."
)


def _gravar(sessao: Session, a: Ativo, atual: UsoDoAtivo | None, m: Medicao, autor: UUID | None):
    # As colunas de `uso_do_ativo` têm os nomes dos campos da medição.
    if atual is None:
        sessao.add(UsoDoAtivo(ativo_id=a.id, versao=1, atualizado_por=autor, **asdict(m)))
    else:
        for coluna, valor in asdict(m).items():
            setattr(atual, coluna, valor)
        atual.atualizado_por, atual.atualizado_em = autor, datetime.now(UTC)
        atual.versao += 1
    sessao.flush()


def gravar(
    sessao: Session,
    id: UUID,
    dados: UsoEdicao,
    autor: UsuarioAtual,
    relogio: Relogio = _SISTEMA,
) -> Ficha:
    """Pela ficha: grava `declarada`, com a data informada ou a de hoje."""
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, buscar_ativo(sessao, id), autor))
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_do_autor(sessao, a, autor))
    atual = sessao.get(UsoDoAtivo, a.id)
    if (atual.versao if atual else 0) != dados.versao:
        raise Conflito(USO_DESATUALIZADO)
    hoje = relogio.hoje()
    m = Medicao(
        pessoas_que_usam=dados.pessoas_que_usam,
        acessos_30d=dados.acessos_30d,
        sem_uso_90d=dados.sem_uso_90d,
        medido_em=dados.medido_em or hoje,
        origem="declarada",
    )
    conferir(m, hoje)
    marcar_autor_na_sessao(sessao, autor.id)
    _gravar(sessao, a, atual, m, autor.id)
    return montar_ficha(sessao, a, autor)


def recombinar(sessao: Session, ativo_id: UUID) -> None:
    """Regrava o uso do ativo pela combinação das fontes (recalcular, cobertura mudou).

    Roda depois de gravar uma coleta no uso por fonte e quando os identificadores do ativo mudam
    (as fontes que o cobrem). Sem informação, a medição gravada fica como está. Quem chama já
    travou o ativo.
    """
    por_fonte = consultar_uso.por_fonte(sessao, ativo_id)
    nova = medicao_combinada(por_fonte, consultar_uso.fontes_que_cobrem(sessao, ativo_id))
    if nova is None:
        return
    atual = sessao.get(UsoDoAtivo, ativo_id, populate_existing=True)
    anterior = medicao_de(atual)
    if anterior == nova or not vale_a_combinada(anterior, nova):
        return
    _gravar(sessao, sessao.get(Ativo, ativo_id), atual, nova, None)


def registrar_da_varredura(
    sessao: Session, a: Ativo, m: Medicao, relogio: Relogio = _SISTEMA
) -> Resultado:
    """V4: a varredura só substitui o que é mais velho que ela; a mesma de novo é `igual`."""
    conferir(m, relogio.hoje())
    atual = sessao.get(UsoDoAtivo, a.id)
    anterior = medicao_de(atual)
    if anterior == m or not vale_a_nova(anterior, m):
        return Resultado.IGUAL
    _gravar(sessao, a, atual, m, None)
    return Resultado.SUGERIDA if atual is None else Resultado.SUBSTITUIU
