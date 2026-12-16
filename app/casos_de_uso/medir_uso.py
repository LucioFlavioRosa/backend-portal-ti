"""Uso medido do ativo (varreduras na plataforma, V3): ler, gravar pela ficha e pela varredura.

Não mexe na `versao` do ativo nem no selo: é informação de apoio, com versão própria (P60).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo, UsoDoAtivo
from app.casos_de_uso.consultar_uso import medicao_de
from app.casos_de_uso.ler_ficha import alvo_do_autor, buscar_ativo, montar_ficha
from app.dominio.erros import Conflito
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import exigir_edicao_da_ficha
from app.dominio.relogio import Relogio, RelogioDoSistema
from app.dominio.uso import Medicao, conferir, vale_a_nova
from app.dominio.varredura import Resultado
from app.esquemas.ativos import Ficha
from app.esquemas.uso import UsoEdicao

_SISTEMA = RelogioDoSistema()
USO_DESATUALIZADO = (
    "Alguém gravou o uso enquanto você editava. Recarregue a página e confira antes de salvar."
)


def _gravar(sessao: Session, a: Ativo, atual: UsoDoAtivo | None, m: Medicao, autor: UUID | None):
    if atual is None:
        sessao.add(
            UsoDoAtivo(
                ativo_id=a.id,
                pessoas_que_usam=m.pessoas_que_usam,
                acessos_30d=m.acessos_30d,
                sem_uso_90d=m.sem_uso_90d,
                medido_em=m.medido_em,
                origem=m.origem,
                fonte=m.fonte,
                versao=1,
                atualizado_por=autor,
            )
        )
    else:
        atual.pessoas_que_usam, atual.acessos_30d = m.pessoas_que_usam, m.acessos_30d
        atual.sem_uso_90d, atual.medido_em = m.sem_uso_90d, m.medido_em
        atual.origem, atual.fonte = m.origem, m.fonte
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
