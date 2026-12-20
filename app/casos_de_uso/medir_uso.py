"""Uso medido do ativo (varreduras na plataforma, V3): ler, gravar pela ficha e pela varredura.

Não mexe na `versao` do ativo nem no selo: é informação de apoio, com versão própria (P60).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import Ativo, UsoDoAtivo, UsoPorFonte
from app.casos_de_uso import consultar_uso
from app.casos_de_uso.consultar_uso import medicao_de
from app.casos_de_uso.ler_ficha import alvo_do_autor, buscar_ativo, montar_ficha
from app.dominio.erros import Conflito
from app.dominio.identidade import UsuarioAtual
from app.dominio.politica import exigir_edicao_da_ficha
from app.dominio.relogio import Relogio, RelogioDoSistema
from app.dominio.uso import (
    Medicao,
    UsoDaFonte,
    conferir,
    conferir_da_fonte,
    grava_a_coleta,
    medicao_combinada,
    vale_a_coleta,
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


def registrar_uso_da_fonte(
    sessao: Session,
    ativo_id: UUID,
    u: UsoDaFonte,
    *,
    importacao_id: UUID | None = None,
    relogio: Relogio = _SISTEMA,
) -> Resultado:
    """Grava o uso em 90 dias que uma fonte mediu no ativo e recombina o uso (por fonte).

    Só para a linha casada por identificador. A coleta mais nova da fonte substitui a gravada;
    a mais velha não muda nada; a de janela de 30 dias sem atividade não grava. Depois, a
    combinação das fontes regrava o uso do ativo com origem `varredura`, sem tocar a medição
    declarada mais nova que ela.

    Returns:
        Sugerida (primeira coleta da fonte), substituiu ou igual.
    Raises:
        RegraViolada: fonte fora da lista, contagem negativa ou coleta no futuro.
    """
    conferir_da_fonte(u, relogio.hoje())
    if not grava_a_coleta(u):
        return Resultado.IGUAL
    linha = sessao.get(UsoPorFonte, (ativo_id, u.fonte), with_for_update=True)
    atual = consultar_uso.uso_da_fonte(linha)
    if not vale_a_coleta(atual, u):
        return Resultado.IGUAL
    if linha is None:
        sessao.add(
            UsoPorFonte(
                ativo_id=ativo_id,
                fonte=u.fonte,
                com_atividade_90d=u.com_atividade_90d,
                acessos=u.acessos,
                coletado_em=u.coletado_em,
                importacao_id=importacao_id,
            )
        )
    else:
        linha.com_atividade_90d, linha.acessos = u.com_atividade_90d, u.acessos
        linha.coletado_em, linha.importacao_id = u.coletado_em, importacao_id
        linha.atualizado_em = datetime.now(UTC)
    sessao.flush()
    _recombinar(sessao, ativo_id)
    return Resultado.SUGERIDA if linha is None else Resultado.SUBSTITUIU


def _veio_das_fontes(anterior: Medicao | None, por_fonte: list[UsoDaFonte]) -> bool:
    """Diz se a medição gravada é a que a combinação das fontes escreveu (derivada, recombinada).

    A combinação grava sem pessoas e sem acessos, com a fonte e a data de uma coleta do uso por
    fonte. A do CSV do conciliador, com contagens, não passa por aqui.
    """
    if anterior is None or (anterior.pessoas_que_usam, anterior.acessos_30d) != (None, None):
        return False
    return any((u.fonte, u.coletado_em) == (anterior.fonte, anterior.medido_em) for u in por_fonte)


def _recombinar(sessao: Session, ativo_id: UUID) -> None:
    por_fonte = consultar_uso.por_fonte(sessao, ativo_id)
    nova = medicao_combinada(por_fonte, consultar_uso.fontes_que_cobrem(sessao, ativo_id))
    if nova is None:
        return
    atual = sessao.get(UsoDoAtivo, ativo_id, with_for_update=True)
    anterior = medicao_de(atual)
    das_fontes = _veio_das_fontes(anterior, por_fonte)
    if anterior == nova or not vale_a_combinada(anterior, nova, atual_veio_das_fontes=das_fontes):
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
