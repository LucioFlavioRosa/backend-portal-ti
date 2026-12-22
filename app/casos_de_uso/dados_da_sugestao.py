"""Os dados da varredura guardados para uma sugestão de identificador (envio único, guarda, prazo).

Na simulação, o achado cuja ponta só casa se uma sugestão for confirmada vai para a guarda
(`GuardaPendente`, no envio em partes); o recurso ou aplicativo nessa espera fica como índice,
pelo nome, até aplicar. Ao aplicar, fica só o que tem sugestão pendente, por
`VALIDADE_DOS_DADOS_GUARDADOS`, mais o que cada ativo já recebeu da mesma importação nos grupos
de fotografia com achado guardado (linhas-base, `base`). Ao descartar a sugestão, ou quando ela
some, a poda apaga o que ficou sem sugestão; a limpeza periódica apaga o que venceu. Confirmar
faz o dado entrar (`entrar_dados_guardados`).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select, text, tuple_
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import (
    AtivoIdentificador,
    DadoDaSugestao,
    ResultadoDaImportacao,
    SugestaoDeIdentificador,
)
from app.dominio.arquivo_da_varredura import VALIDADE_DOS_DADOS_GUARDADOS
from app.dominio.casamento_da_varredura import SEPARADOR_DA_CHAVE, ler_chave_em_texto
from app.dominio.leitores import azure, databricks, entra, illumio

#: O papel da linha guardada: o achado que espera a sugestão, ou a fotografia do ativo sugerido.
PENDENTE, BASE = "pendente", "base"
#: O recurso ou aplicativo que só casa por sugestão, pelo nome: só na simulação, para a
#: ligação, o uso e o login que o citam ficarem pendentes. Nunca entra no ativo.
INDICE = "indice"
#: Os grupos que o aplicador grava por ativo, substituindo a coleta anterior inteira: a
#: confirmação refaz a fotografia com a base e o que entrou, para não deixá-la parcial.
FOTOGRAFIA = frozenset({
    databricks.GRUPO_DETALHES, entra.GRUPO_LOGIN, azure.GRUPO_USO, illumio.GRUPO_USO
})
#: Os grupos que entram no ativo ao confirmar. Os recursos da Azure (detalhes e onde roda)
#: ficam de fora por decisão do PO, e os aplicativos do Entra ID não gravam nada.
GRUPOS_QUE_ENTRAM = FOTOGRAFIA | {
    databricks.GRUPO_LIGACOES, azure.GRUPO_LIGACAO, illumio.GRUPO_LIGACAO
}


def assinatura_do_dado(papel: str, *chave: object) -> str:
    """O resumo da linha guardada (assinatura, hash, unicidade) que soma o mesmo achado."""
    texto = json.dumps([papel, *chave], default=str, ensure_ascii=False)
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


#: A chave da sugestão `s` em SQL, como `chave_em_texto` a escreve (o valor já é o normalizado).
_CHAVE_DA_SUGESTAO = f"s.tipo || '{SEPARADOR_DA_CHAVE}' || s.valor_normalizado"

#: O lado pendente sem nenhuma sugestão de identificador pendente (de qualquer ativo).
_LADO_SEM_SUGESTAO = (
    """
  (cardinality(d.{lado}) > 0 and not exists (
     select 1 from sugestao_de_identificador s
     where """
    + _CHAVE_DA_SUGESTAO
    + """ = any(d.{lado})))
"""
)
_SEM_SUGESTAO = (
    _LADO_SEM_SUGESTAO.format(lado="chaves_da_ponta")
    + " or "
    + _LADO_SEM_SUGESTAO.format(lado="chaves_da_outra")
)

#: As chaves distintas da guarda de uma importação ainda não aplicada.
_CHAVES_DA_GUARDA = text(
    """
    select distinct k from dado_da_sugestao d,
      unnest(d.chaves_da_ponta || d.chaves_da_outra) as k
    where d.importacao_id = :iid and d.guardado_ate is null
    """
)
#: Na simulação e ao aplicar, sai da guarda o achado com um lado pendente sem nenhuma chave viva.
#: O índice sem chave viva fica enquanto outro do mesmo nome está vivo: é ele que diz que o nome
#: é de recursos distintos, e sem ele a ponta cairia só no vivo.
_FORA_DAS_VIVAS = text(
    """
    delete from dado_da_sugestao d
    where d.importacao_id = :iid and d.guardado_ate is null and (
      (cardinality(d.chaves_da_ponta) > 0
       and not d.chaves_da_ponta && cast(:vivas as text[]))
      or (cardinality(d.chaves_da_outra) > 0
          and not d.chaves_da_outra && cast(:vivas as text[])))
      and not (d.papel = 'indice' and exists (
        select 1 from dado_da_sugestao o
        where o.importacao_id = d.importacao_id and o.papel = 'indice' and o.id <> d.id
          and o.grupo = d.grupo and o.chave = d.chave
          and o.chaves_da_ponta && cast(:vivas as text[])))
    """
)
#: Chaves consultadas por vez nas tabelas de identificador e de sugestão.
_CHAVES_POR_CONSULTA = 5000


def _que_existem(
    sessao: Session,
    tabela: type[AtivoIdentificador] | type[SugestaoDeIdentificador],
    nos: list[tuple[str, str]],
) -> set[str]:
    """As chaves que estão na tabela, pelo índice de (tipo, valor normalizado), em lotes."""
    achadas: set[str] = set()
    for i in range(0, len(nos), _CHAVES_POR_CONSULTA):
        consulta = (
            select(tabela.tipo, tabela.valor_normalizado)
            .where(
                tuple_(tabela.tipo, tabela.valor_normalizado).in_(
                    nos[i : i + _CHAVES_POR_CONSULTA]
                )
            )
            .distinct()
        )
        achadas |= {f"{t}{SEPARADOR_DA_CHAVE}{v}" for t, v in sessao.execute(consulta)}
    return achadas


def podar_a_guarda(
    sessao: Session, iid: UUID, candidatas: Iterable[str] = ()
) -> tuple[int, set[str]]:
    """Apaga da guarda da simulação o achado que não pode virar sugestão (poda, teto, candidatas).

    Uma chave está viva se é candidata, se já tem sugestão de identificador pendente (a coleta
    nova pode atualizá-la) ou se já é identificador confirmado de algum ativo (confirmado depois
    de a linha ser guardada: entra ao aplicar). Fica a linha em que cada lado pendente tem uma
    chave viva. As chaves distintas da guarda são resolvidas de uma vez, pelo índice.

    Args:
        iid: a importação ainda não aplicada.
        candidatas: as chaves (`tipo:valor normalizado`) que a importação pode sugerir.
    Returns:
        Quantas linhas saíram, e as chaves guardadas que já são identificador confirmado.
    """
    nos = sorted(
        (c.tipo, c.valor)
        for c in map(ler_chave_em_texto, sessao.scalars(_CHAVES_DA_GUARDA, {"iid": iid}))
    )
    confirmadas = _que_existem(sessao, AtivoIdentificador, nos)
    vivas = set(candidatas) | confirmadas | _que_existem(sessao, SugestaoDeIdentificador, nos)
    feito = sessao.execute(_FORA_DAS_VIVAS, {"iid": iid, "vivas": sorted(vivas)})
    return feito.rowcount, confirmadas


#: A coleta mais nova da mesma fonte substitui o guardado que espera a mesma sugestão: a chave
#: em comum precisa estar sugerida (o catálogo de dois schemas sugeridos não basta).
_MAIS_NOVA_SUBSTITUI = text(
    f"""
    delete from dado_da_sugestao v using dado_da_sugestao n
    where n.importacao_id = :iid and n.guardado_ate is null
      and v.importacao_id <> :iid and v.papel = 'pendente' and v.guardado_ate is not null
      and v.fonte = n.fonte and v.coletado_em <= n.coletado_em
      and exists (
        select 1 from sugestao_de_identificador s
        where {_CHAVE_DA_SUGESTAO} = any(v.chaves_da_ponta || v.chaves_da_outra)
          and {_CHAVE_DA_SUGESTAO} = any(n.chaves_da_ponta || n.chaves_da_outra))
    """
)

def guardar_ao_aplicar(sessao: Session, iid: UUID, agora: datetime) -> list[str]:
    """Fecha a guarda da importação aplicada (prazo de 30 dias, linhas-base, confirmadas).

    Roda depois dos aplicadores, que já gravaram as sugestões, e antes de a área se apagar. O
    índice sai: as linhas que dependem dele já levam os identificadores do recurso ou do
    aplicativo. Fica o achado com sugestão pendente e o que um identificador confirmado depois
    da simulação já casa; a coleta mais nova da mesma fonte apaga o guardado antes com as mesmas
    chaves; nos grupos de fotografia com achado guardado, as linhas casadas de todos os ativos
    ficam como `base`. Quem chama faz entrar o guardado das chaves confirmadas e depois poda
    (`podar_dados_guardados`).

    Args:
        iid: a importação que está sendo aplicada.
        agora: o começo do prazo.
    Returns:
        As chaves guardadas (`tipo:valor normalizado`) que já são identificador confirmado.
    """
    sessao.execute(
        delete(DadoDaSugestao).where(
            DadoDaSugestao.importacao_id == iid, DadoDaSugestao.papel == INDICE
        )
    )
    _, confirmadas = podar_a_guarda(sessao, iid)
    sessao.execute(_MAIS_NOVA_SUBSTITUI, {"iid": iid})
    grupos = sessao.scalars(
        select(DadoDaSugestao.grupo)
        .where(
            DadoDaSugestao.importacao_id == iid,
            DadoDaSugestao.guardado_ate.is_(None),
            DadoDaSugestao.grupo.in_(FOTOGRAFIA),
        )
        .distinct()
    ).all()
    ate = agora + VALIDADE_DOS_DADOS_GUARDADOS
    sessao.execute(
        DadoDaSugestao.__table__.update()
        .where(DadoDaSugestao.importacao_id == iid, DadoDaSugestao.guardado_ate.is_(None))
        .values(guardado_ate=ate)
    )
    if grupos:
        _guardar_bases(sessao, iid, grupos, ate)
    return sorted(confirmadas)


def _guardar_bases(sessao: Session, iid: UUID, grupos: Iterable[str], ate: datetime) -> None:
    """Copia da área o que cada ativo recebeu da importação nos grupos dados (linha-base).

    Todos os ativos, não só os sugeridos: a linha guardada pode cair, ao confirmar, no ativo da
    outra ponta ou num ativo sugerido depois, e a fotografia dele precisa estar inteira.
    """
    t = ResultadoDaImportacao
    linhas = sessao.execute(
        select(t.ativo_id, t.grupo, t.chave, t.outro_ativo_id, t.fonte, t.coletado_em,
               t.contagens)
        .where(t.importacao_id == iid, t.grupo.in_(list(grupos)), t.ativo_id.is_not(None))
    ).all()
    sessao.add_all(base_da_linha(iid, *x, guardado_ate=ate) for x in linhas)
    sessao.flush()


def base_da_linha(
    iid: UUID,
    ativo_id: UUID,
    grupo: str,
    chave: str,
    outro_ativo_id: UUID | None,
    fonte: str,
    coletado_em: object,
    contagens: dict,
    *,
    guardado_ate: datetime,
) -> DadoDaSugestao:
    """A linha `base` da fotografia de um ativo (guardar, copiar, refazer a coleta inteira)."""
    return DadoDaSugestao(
        importacao_id=iid,
        papel=BASE,
        ativo_id=ativo_id,
        outro_ativo_id=outro_ativo_id,
        chaves_da_ponta=[],
        chaves_da_outra=[],
        grupo=grupo,
        chave=chave,
        fonte=fonte,
        coletado_em=coletado_em,
        contagens=dict(contagens),
        assinatura=assinatura_do_dado(BASE, ativo_id, grupo, chave, outro_ativo_id, fonte),
        guardado_ate=guardado_ate,
    )


_PODAR_PENDENTES = text(
    f"""
    delete from dado_da_sugestao d
    where d.papel = 'pendente' and d.guardado_ate is not null and ({_SEM_SUGESTAO})
    """
)
_PODAR_BASES = text(
    """
    delete from dado_da_sugestao b
    where b.papel = 'base' and not exists (
      select 1 from dado_da_sugestao p
      where p.importacao_id = b.importacao_id and p.papel = 'pendente')
    """
)


def podar_dados_guardados(sessao: Session) -> None:
    """Apaga o guardado que ficou sem sugestão pendente (poda, descarte, limpeza).

    A linha pendente sai quando um lado dela não tem mais nenhuma sugestão (descartada,
    confirmada em outro lugar ou substituída); a base sai quando a importação dela não tem mais
    nenhuma pendente. A guarda de importação ainda não aplicada não é tocada.
    """
    sessao.execute(_PODAR_PENDENTES)
    sessao.execute(_PODAR_BASES)


_CONTAR = text(
    """
    select k, count(distinct d.id) from dado_da_sugestao d,
      unnest(d.chaves_da_ponta || d.chaves_da_outra) as k
    where d.papel = 'pendente' and d.guardado_ate > now() and k = any(:chaves)
    group by k
    """
)


def contar_dados_guardados(sessao: Session, chaves: Iterable[str]) -> dict[str, int]:
    """Quantas linhas guardadas esperam cada chave sugerida (contar, dados guardados, ficha).

    Args:
        chaves: as sugestões, como `tipo:valor normalizado`.
    Returns:
        chave → linhas pendentes no prazo; a chave sem nada guardado não aparece.
    """
    chaves = sorted(set(chaves))
    if not chaves:
        return {}
    return {k: int(n) for k, n in sessao.execute(_CONTAR, {"chaves": chaves})}


def vencer_dados_guardados(sessao: Session, agora: datetime, simulacoes: Iterable[UUID]) -> None:
    """Apaga o guardado vencido (30 dias, prazo, limpeza) e a guarda das simulações vencidas.

    Args:
        simulacoes: as importações não aplicadas que perderam a guarda (venceram ou falharam).
    """
    simulacoes = list(simulacoes)
    if simulacoes:
        sessao.execute(
            delete(DadoDaSugestao).where(
                DadoDaSugestao.importacao_id.in_(simulacoes),
                DadoDaSugestao.guardado_ate.is_(None),
            )
        )
    sessao.execute(delete(DadoDaSugestao).where(DadoDaSugestao.guardado_ate < agora))
    sessao.execute(_PODAR_BASES)
