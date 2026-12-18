"""Os sistemas fora do inventário citados nas ligações declaradas (tela "Ligações sem cadastro")."""

from __future__ import annotations

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, Dependencia, MesmoSistema
from app.banco.tabelas_organizacao import Torre
from app.dominio.fora_do_inventario import (
    Citacao,
    SistemaCitado,
    agrupar_citacoes,
    o_igual_primeiro,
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


#: A junção que não foi desfeita.
JUNCAO_VIGENTE = MesmoSistema.desfeito_em.is_(None)


def citacoes_declaradas(sessao: Session, *filtros: ColumnElement[bool]) -> list[Citacao]:
    """Lê as ligações declaradas com sistema fora do inventário (citações, externos, menções).

    Args:
        filtros: condições a mais sobre `dependencia`, para ler só uma parte.
    """
    return [
        Citacao(*linha)
        for linha in sessao.execute(
            select(
                Dependencia.origem_id, Dependencia.destino_externo, Dependencia.sentido_externo
            ).where(CITACAO_DECLARADA, *filtros)
        )
    ]


def juncoes_vigentes(sessao: Session) -> dict[str, MesmoSistema]:
    """Lê as junções vigentes de nomes (mesmo sistema, grupos, vínculos, juntados).

    Returns:
        Do nome normalizado juntado para a linha de `mesmo_sistema` que o liga ao principal.
    """
    return {j.nome: j for j in sessao.scalars(select(MesmoSistema).where(JUNCAO_VIGENTE))}


def principal_de(vigentes: dict[str, MesmoSistema]) -> dict[str, str]:
    """Diz o principal de cada nome juntado (grupo, mesmo sistema, agrupamento)."""
    return {nome: j.principal for nome, j in vigentes.items()}


def principais_vigentes(sessao: Session, *filtros: ColumnElement[bool]) -> dict[str, str]:
    """Lê o principal de cada nome juntado (junções vigentes, grupo, mesmo sistema).

    Args:
        filtros: condições a mais sobre `mesmo_sistema`, para ler só uma parte.
    Returns:
        Do nome normalizado juntado para o principal.
    """
    return dict(
        sessao.execute(
            select(MesmoSistema.nome, MesmoSistema.principal).where(JUNCAO_VIGENTE, *filtros)
        ).all()
    )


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

    Bate o nome que alguma ligação declarada cita e que não é de um ativo: igual pelo nome
    normalizado, parecido pelo operador `%` de trigramas do aviso de duplicado do registro. O
    nome juntado leva ao grupo do principal. Só lê as citações dos grupos que bateram: o
    registro chama isto a cada checagem.

    Args:
        nome: o nome digitado no registro.
        teto: o tamanho máximo do aviso, como o dos duplicados parecidos.
    Returns:
        Os sistemas: o do nome igual primeiro, depois os mais citados.
    """
    grupos, do_igual = _grupos_que_batem(sessao, nome)
    if not grupos:
        return []
    principais = principais_vigentes(sessao, MesmoSistema.principal.in_(grupos))
    integrantes = grupos | set(principais)
    citacoes = citacoes_declaradas(
        sessao, func.mapa_nome_normalizado(Dependencia.destino_externo).in_(integrantes)
    )
    registrados = nomes_registrados(sessao, integrantes)
    sistemas = agrupar_citacoes(citacoes, registrados=registrados, principal_de=principais)
    return o_igual_primeiro(sistemas, do_igual)[:teto]


def _grupos_que_batem(sessao: Session, nome: str) -> tuple[set[str], str | None]:
    """Acha os grupos dos nomes citados iguais ou parecidos com o digitado (principal, aviso).

    Returns:
        Os principais dos grupos, e o do grupo do nome igual, se algum o cita.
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
    if citados:
        # O nome que já é de um ativo não conta, nem leva ao grupo em que foi juntado.
        citados -= nomes_registrados(sessao, citados)
    if not citados:
        return set(), None
    juntado_a = principais_vigentes(sessao, MesmoSistema.nome.in_(citados))
    do_igual = juntado_a.get(chave, chave) if chave in citados else None
    return {juntado_a.get(n, n) for n in citados}, do_igual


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
