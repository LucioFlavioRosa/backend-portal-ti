"""Os sistemas fora do inventário citados nas ligações declaradas (tela "Ligações sem cadastro")."""

from __future__ import annotations

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, Dependencia
from app.banco.tabelas_organizacao import Torre
from app.dominio.fora_do_inventario import Citacao, agrupar_citacoes, ordem_do_nome
from app.dominio.nome_do_ativo import nome_normalizado
from app.esquemas.fora_do_inventario import AtivoQueCita, SistemaForaDoInventarioSaida


def listar(sessao: Session) -> list[SistemaForaDoInventarioSaida]:
    """Lista os sistemas não registrados que os ativos citam (ligação externa, citado, órfão).

    Só as ligações declaradas por pessoas: a sugestão da varredura fica de fora. O nome que
    bate com um ativo, pela regra do nome duplicado do registro, sai da lista.

    Returns:
        Um item por sistema, mais citados primeiro; os ativos de cada um em ordem de nome.
    """
    citacoes = [
        Citacao(*linha)
        for linha in sessao.execute(
            select(Dependencia.origem_id, Dependencia.destino_externo, Dependencia.sentido_externo)
            .where(Dependencia.destino_externo.is_not(None), ~Dependencia.a_confirmar)
        )
    ]
    chaves = {nome_normalizado(c.nome) for c in citacoes}
    registrados = set(
        sessao.scalars(select(Ativo.nome_normalizado).where(Ativo.nome_normalizado.in_(chaves)))
    )
    sistemas = agrupar_citacoes(citacoes, registrados=registrados)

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
        )
        for s in sistemas
    ]
