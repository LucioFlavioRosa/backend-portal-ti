"""Aplicar a coleta bruta do Databricks nas fichas (aplicador, gravar detalhes, uso, ligações).

Os aplicadores da importação bruta recebem o resultado já casado da coleta inteira: os detalhes
do Databricks de cada ativo são trocados pela coleta nova (`gravar_coleta`), o uso em 90 dias da
fonte `databricks` é gravado por ativo coberto, e a linhagem entre schemas de dois ativos vira
dependência `dados` a confirmar. Cada ativo num savepoint: o erro de um não leva os outros. Nada
é gravado como `declarada`.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict
from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, DetalheDaVarredura
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.casos_de_uso.importar_detalhes_da_varredura import gravar_coleta
from app.casos_de_uso.medir_uso import registrar_uso_da_fonte
from app.dominio.detalhes_da_varredura import Resultado as ResultadoDoDetalhe
from app.dominio.erros import RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.leitores.databricks import (
    FONTE,
    ColetaDoAtivo,
    LigacaoEntreAtivos,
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
#: Falhas de um ativo só (dado que o banco recusa, regra do domínio); as outras sobem.
_FALHAS_DE_UM_ATIVO = (IntegrityError, DataError, RegraViolada)


def ativo_da_plataforma(sessao: Session) -> Ativo | None:
    """Acha o ativo da plataforma Databricks (plataforma, outra ponta, ativo Databricks).

    É o único ativo não desativado com esse nome; nenhum ou mais de um, os detalhes ficam sem a
    outra ponta e o resumo conta.
    """
    achados = sessao.scalars(
        select(Ativo).where(
            Ativo.nome_normalizado == nome_normalizado(NOME_DA_PLATAFORMA),
            Ativo.situacao != "desativado",
        )
    ).all()
    return achados[0] if len(achados) == 1 else None


def _isolado[**P, T](
    sessao: Session, o_que: str, faz: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> tuple[bool, T | None]:
    """Roda `faz` num savepoint; a falha de um ativo volta só o que ele fez e é contada.

    O log leva só o tipo do erro: a mensagem do banco pode trazer valores da coleta.
    """
    try:
        with sessao.begin_nested():
            return True, faz(*args, **kwargs)
    except _FALHAS_DE_UM_ATIVO as erro:
        _log.error("Falha ao %s da coleta do Databricks (%s)", o_que, type(erro).__name__)
        return False, None


def _ligacao(ativo: Ativo, plataforma: Ativo | None) -> str:
    outro = plataforma.nome if plataforma else ROTULO_DA_PLATAFORMA
    return f"{ativo.nome} → {outro}"[:200]


def _detalhes(c: ColetaDoAtivo, ativo: Ativo, plataforma: Ativo | None) -> list[DetalheDaVarredura]:
    # Os campos do objeto têm o nome das colunas; o sentido vai como texto.
    comuns = {
        "ativo_id": ativo.id,
        "outro_id": plataforma.id if plataforma else None,
        "fonte": FONTE,
        "coletado_em": c.coletado_em,
        "ligacao": _ligacao(ativo, plataforma),
    }
    return [
        DetalheDaVarredura(
            **comuns, **asdict(o) | {"sentido": o.sentido.value if o.sentido else None}
        )
        for o in c.objetos
    ]


def _gravar_ativo(
    sessao: Session, c: ColetaDoAtivo, ativo: Ativo, plataforma: Ativo | None
) -> tuple[ResultadoDoDetalhe, int]:
    novos = _detalhes(c, ativo, plataforma)
    resultado, _ = gravar_coleta(sessao, ativo.id, FONTE, c.coletado_em, novos, gravar=True)
    # A coleta mais velha não muda nada; o aplicativo sem schema só ganha o "sim".
    if resultado is not ResultadoDoDetalhe.IGNORADO and (c.coberto or c.com_atividade):
        registrar_uso_da_fonte(
            sessao,
            ativo.id,
            UsoDaFonte(
                fonte=FONTE,
                com_atividade_90d=c.com_atividade,
                acessos=c.acessos,
                coletado_em=c.coletado_em,
            ),
        )
    return resultado, len(novos)


def aplicar_detalhes(
    sessao: Session, resultados: Iterable[LinhaDoResultado], _usuario: UsuarioAtual
) -> Mapping[str, int]:
    """Grava os detalhes e o uso em 90 dias de cada ativo casado (aplicar, gravar, Databricks).

    A coleta nova substitui a anterior inteira de (ativo, databricks); a mais velha é ignorada
    e não mexe no uso. O uso da fonte `databricks` vai para o ativo coberto (com schema): com
    acesso, execução ou evento é "sim"; sem nenhum, "não". O ativo só de aplicativo ganha o uso
    só quando há atividade.

    Returns:
        Contagens para o resumo: ativos por resultado (`detalhes_<resultado>`), `objetos`
        gravados, `ativos_com_erro`, `ativos_que_sumiram` e, sem o ativo da plataforma
        cadastrado, `ligacoes_sem_o_ativo_databricks` (uma por ativo).
    """
    plataforma = ativo_da_plataforma(sessao)
    total: Counter[str] = Counter()
    # A montagem passa duas vezes (o que vale para todos, e cada ativo): a área vem em lotes,
    # então fica na memória uma vez — já agregada por ativo e objeto, só com o que casou.
    for c in montar_detalhes(list(resultados)):
        ativo = sessao.get(Ativo, c.ativo_id)
        if ativo is None:
            total["ativos_que_sumiram"] += 1
            continue
        ok, feito = _isolado(
            sessao, "gravar os detalhes", _gravar_ativo, sessao, c, ativo, plataforma
        )
        if not ok or feito is None:
            total["ativos_com_erro"] += 1
            continue
        resultado, objetos = feito
        total[f"detalhes_{resultado.value}"] += 1
        if resultado is ResultadoDoDetalhe.GRAVADO:
            total["objetos"] += objetos
        if plataforma is None:
            total["ligacoes_sem_o_ativo_databricks"] += 1
    return dict(total)


def _coleta_vigente(sessao: Session, ativo_id: UUID) -> date | None:
    return sessao.scalar(
        select(func.max(DetalheDaVarredura.coletado_em)).where(
            DetalheDaVarredura.ativo_id == ativo_id, DetalheDaVarredura.fonte == FONTE
        )
    )


def _sugerir_do_ativo(
    sessao: Session, origem: Ativo, ligacoes: Sequence[LigacaoEntreAtivos]
) -> list[Resultado]:
    """As sugestões de uma origem e o evento da rodada, juntos no mesmo savepoint."""
    resultados = [
        sv.sugerir_dependencia(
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
        for lig in ligacoes
    ]
    novas = sum(r in (Resultado.SUGERIDA, Resultado.SUBSTITUIU) for r in resultados)
    if novas:
        em = max(lig.coletado_em for lig in ligacoes)
        sv.registrar_evento_da_rodada(sessao, origem, ROTULO_DA_PLATAFORMA, em, novas, 0)
    sessao.flush()
    return resultados


def aplicar_ligacoes(
    sessao: Session, resultados: Iterable[LinhaDoResultado], _usuario: UsuarioAtual
) -> Mapping[str, int]:
    """Sugere uma dependência `dados` a confirmar por par de ativos (ligação, fluxo, linhagem).

    Fonte `varredura:databricks`, com a data da coleta e a evidência "N tabelas, M eventos em
    90 dias". A descartada não volta; a já declarada fica `igual`. Coleta mais velha que a dos
    detalhes já gravados da origem não sugere nada.

    Returns:
        Contagens para o resumo: `ligacoes_<resultado>` por par, `ligacoes_coleta_mais_antiga`,
        `ligacoes_com_erro` (pares da origem que falhou) e `ligacoes_sem_ativo`.
    """
    total: Counter[str] = Counter()
    por_origem: dict[UUID, list[LigacaoEntreAtivos]] = defaultdict(list)
    for lig in montar_ligacoes(list(resultados)):
        if sessao.get(Ativo, lig.origem_id) is None or sessao.get(Ativo, lig.destino_id) is None:
            total["ligacoes_sem_ativo"] += 1
            continue
        vigente = _coleta_vigente(sessao, lig.origem_id)
        if vigente is not None and vigente > lig.coletado_em:
            total["ligacoes_coleta_mais_antiga"] += 1
            continue
        por_origem[lig.origem_id].append(lig)
    for origem_id in sorted(por_origem, key=str):
        origem = sessao.get(Ativo, origem_id)
        ligacoes = por_origem[origem_id]
        ok, feitos = _isolado(
            sessao, "sugerir as ligações", _sugerir_do_ativo, sessao, origem, ligacoes
        )
        if not ok or feitos is None:
            total["ligacoes_com_erro"] += len(ligacoes)
            continue
        total.update(f"ligacoes_{r.value}" for r in feitos)
    return dict(total)
