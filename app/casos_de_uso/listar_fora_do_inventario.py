"""Os sistemas fora do inventário citados nas ligações declaradas (tela "Ligações sem cadastro")."""

from __future__ import annotations

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, Dependencia, MesmoSistema
from app.banco.tabelas_organizacao import Torre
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

#: A ligação declarada com sistema fora do inventário; a sugestão da varredura ("a confirmar")
#: fica de fora.
CITACAO_DECLARADA = and_(Dependencia.destino_externo.is_not(None), ~Dependencia.a_confirmar)


def citacoes_declaradas(sessao: Session) -> list[Citacao]:
    """Lê as ligações declaradas com sistema fora do inventário (citações, externos, menções)."""
    return [
        Citacao(*linha)
        for linha in sessao.execute(
            select(
                Dependencia.origem_id, Dependencia.destino_externo, Dependencia.sentido_externo
            ).where(CITACAO_DECLARADA)
        )
    ]


def juncoes_vigentes(sessao: Session) -> dict[str, MesmoSistema]:
    """Lê as junções vigentes de nomes (mesmo sistema, grupos, vínculos, juntados).

    Returns:
        Do nome normalizado juntado para a linha de `mesmo_sistema` que o liga ao principal.
    """
    return {
        j.nome: j
        for j in sessao.scalars(select(MesmoSistema).where(MesmoSistema.desfeito_em.is_(None)))
    }


def principal_de(vigentes: dict[str, MesmoSistema]) -> dict[str, str]:
    """Diz o principal de cada nome juntado (grupo, mesmo sistema, agrupamento)."""
    return {nome: j.principal for nome, j in vigentes.items()}


def principais_vigentes(sessao: Session) -> dict[str, str]:
    """Lê o principal de cada nome juntado nas junções vigentes (grupo, mesmo sistema)."""
    return principal_de(juncoes_vigentes(sessao))


def sistemas_citados(sessao: Session, principais: dict[str, str]) -> list[SistemaCitado]:
    """Agrupa os sistemas fora do inventário citados (não registrados, externos, órfãos).

    O nome que bate com um ativo, pela regra do nome duplicado do registro, sai.

    Args:
        principais: as junções vigentes, do nome juntado para o principal.
    Returns:
        Os sistemas, mais citados primeiro.
    """
    citacoes = citacoes_declaradas(sessao)
    chaves = {nome_normalizado(c.nome) for c in citacoes} | set(principais.values())
    registrados = nomes_registrados(sessao, chaves)
    return agrupar_citacoes(citacoes, registrados=registrados, principal_de=principais)


def nomes_registrados(sessao: Session, chaves: set[str]) -> set[str]:
    """Diz quais nomes normalizados já são de um ativo (registrado, inventário, duplicado).

    A mesma regra que recusa o nome duplicado no registro, em qualquer situação do ativo.
    """
    return set(
        sessao.scalars(select(Ativo.nome_normalizado).where(Ativo.nome_normalizado.in_(chaves)))
    )


def citados_com_o_nome(sessao: Session, nome: str, teto: int) -> list[SistemaCitado]:
    """Acha os sistemas fora do inventário com o nome igual ou parecido (aviso, citado, homônimo).

    Igual é pelo nome normalizado; parecido, pelo operador `%` de trigramas do aviso de
    duplicado do registro. O nome juntado leva ao grupo do principal. Sem nome citado nem
    junção que bata, nem agrupa as citações: o registro chama isto a cada checagem.

    Args:
        nome: o nome digitado no registro.
        teto: o tamanho máximo do aviso, como o dos duplicados parecidos.
    Returns:
        Os sistemas, mais citados primeiro.
    """
    chave = nome_normalizado(nome)
    citados = {
        nome_normalizado(n)
        for n in sessao.scalars(
            select(Dependencia.destino_externo)
            .where(
                CITACAO_DECLARADA,
                or_(
                    Dependencia.destino_externo.op("%")(nome),
                    func.mapa_nome_normalizado(Dependencia.destino_externo) == chave,
                ),
            )
            .distinct()
        )
    }
    principais = principais_vigentes(sessao)
    alvo = citados | {chave}
    if not citados and not alvo & {*principais, *principais.values()}:
        return []
    sistemas = sistemas_citados(sessao, principais)
    return [s for s in sistemas if alvo & {s.chave, *s.juntados}][:teto]


def listar(sessao: Session) -> list[SistemaForaDoInventarioSaida]:
    """Lista os sistemas não registrados que os ativos citam (ligação externa, citado, órfão).

    Returns:
        Um item por sistema, mais citados primeiro; os ativos de cada um em ordem de nome, e
        os nomes juntados com o id da junção.
    """
    vigentes = juncoes_vigentes(sessao)
    sistemas = sistemas_citados(sessao, principal_de(vigentes))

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
