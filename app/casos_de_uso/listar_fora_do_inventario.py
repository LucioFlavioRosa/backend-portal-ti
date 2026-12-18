"""Os sistemas fora do inventário citados nas ligações declaradas (tela "Ligações sem cadastro")."""

from __future__ import annotations

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, Dependencia
from app.banco.tabelas_organizacao import Torre
from app.casos_de_uso.juntar_nomes_fora_do_inventario import vinculos_vigentes
from app.dominio.fora_do_inventario import (
    Citacao,
    SistemaCitado,
    agrupar_citacoes,
    ordem_do_nome,
)
from app.dominio.nome_do_ativo import nome_normalizado
from app.esquemas.fora_do_inventario import (
    AtivoQueCita,
    NomeJuntado,
    SistemaForaDoInventarioSaida,
)


def sistemas_citados(sessao: Session, principal_de: dict[str, str]) -> list[SistemaCitado]:
    """Agrupa os sistemas fora do inventário citados nas ligações (não registrados, externos).

    Só as ligações declaradas por pessoas: a sugestão da varredura fica de fora. O nome que
    bate com um ativo, pela regra do nome duplicado do registro, sai.

    Args:
        principal_de: as junções vigentes, do nome juntado para o principal.
    Returns:
        Os sistemas, mais citados primeiro.
    """
    citacoes = [
        Citacao(*linha)
        for linha in sessao.execute(
            select(Dependencia.origem_id, Dependencia.destino_externo, Dependencia.sentido_externo)
            .where(Dependencia.destino_externo.is_not(None), ~Dependencia.a_confirmar)
        )
    ]
    chaves = {nome_normalizado(c.nome) for c in citacoes} | set(principal_de.values())
    registrados = set(
        sessao.scalars(select(Ativo.nome_normalizado).where(Ativo.nome_normalizado.in_(chaves)))
    )
    return agrupar_citacoes(citacoes, registrados=registrados, principal_de=principal_de)


def listar(sessao: Session) -> list[SistemaForaDoInventarioSaida]:
    """Lista os sistemas não registrados que os ativos citam (ligação externa, citado, órfão).

    Returns:
        Um item por sistema, mais citados primeiro; os ativos de cada um em ordem de nome, e
        os nomes juntados com o id da junção.
    """
    vigentes = vinculos_vigentes(sessao)
    sistemas = sistemas_citados(sessao, {n: v.principal for n, v in vigentes.items()})

    ids = {a for s in sistemas for a in s.sentidos_por_ativo}
    ativos = {
        linha.id: linha
        for linha in sessao.execute(
            select(Ativo.id, Ativo.nome, Torre.nome.label("torre"))
            # CA-415: a torre desativada some de toda tela.
            .outerjoin(Torre, and_(Torre.id == Ativo.torre_id, Torre.ativo))
            .where(Ativo.id.in_(ids))
        )
    }
    return [
        SistemaForaDoInventarioSaida(
            chave=s.chave,
            nome=s.nome,
            n_ativos=s.n_ativos,
            ativos=sorted(
                (
                    AtivoQueCita(
                        id=i, nome=ativos[i].nome, torre=ativos[i].torre, sentidos=list(sentidos)
                    )
                    for i, sentidos in s.sentidos_por_ativo.items()
                ),
                key=lambda a: ordem_do_nome(a.nome),
            ),
            juntados=[
                NomeJuntado(id=vigentes[chave].id, chave=chave, nome=nome)
                for chave, nome in s.juntados.items()
            ],
        )
        for s in sistemas
    ]
