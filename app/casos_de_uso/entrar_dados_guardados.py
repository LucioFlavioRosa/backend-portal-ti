"""Fazer entrar no ativo os dados guardados da sugestão confirmada (envio único, confirmar).

A confirmação da sugestão de identificador casa de novo as linhas guardadas daquela chave,
com a mesma regra da importação (`casar_por_identificador`), e as manda aos mesmos aplicadores
da importação bruta (`APLICADORES`): as regras de data, de descarte e de "a confirmar" são as
da aplicação normal. A linha cuja outra ponta ainda espera outra sugestão fica guardada; a que
casa com mais de um ativo, ou com ativo desativado, sai sem entrar.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import or_, select, tuple_
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoIdentificador, DadoDaSugestao
from app.casos_de_uso.dados_da_sugestao import (
    BASE,
    FOTOGRAFIA,
    PENDENTE,
    base_da_linha,
    podar_dados_guardados,
)
from app.casos_de_uso.importar_varredura_bruta import APLICADORES, Resultado, somar_no_lote
from app.dominio.casamento_da_varredura import (
    ChaveTecnica,
    ResultadoDoCasamento,
    casar_por_identificador,
)
from app.dominio.identidade import UsuarioAtual

#: O ativo desativado não recebe dado da varredura: ninguém o mantém.
_DESATIVADO = "desativado"
#: Um lado da linha ainda sem dono: espera outra sugestão.
_ESPERA = object()
#: Um lado que casa com mais de um ativo ou com um desativado: a linha não entra.
_FORA = object()

#: (importação, ativo, grupo, chave, outro ativo, fonte): a mesma soma da área do resultado.
_Chave = tuple[UUID, UUID, str, str, UUID | None, str]


def entrar_dados_guardados(sessao: Session, chaves: Iterable[str], autor: UsuarioAtual) -> int:
    """Aplica os dados guardados das chaves confirmadas (envio único, entrar, confirmar).

    Roda depois de gravar os identificadores confirmados, com o ativo travado. A fotografia do
    ativo (detalhes, login, uso) é refeita com a base guardada e o que entrou, e fica como a
    nova base, para a próxima confirmação do mesmo ativo não apagar esta.

    Args:
        chaves: as sugestões confirmadas, como `tipo:valor normalizado`.
        autor: quem confirmou; vai aos aplicadores como quem aplica.
    Returns:
        Quantas linhas guardadas entraram.
    """
    chaves = sorted(set(chaves))
    agora = datetime.now(UTC)
    pendentes = list(sessao.scalars(
        select(DadoDaSugestao)
        .where(
            DadoDaSugestao.papel == PENDENTE,
            DadoDaSugestao.guardado_ate > agora,
            or_(
                DadoDaSugestao.chaves_da_ponta.overlap(chaves),
                DadoDaSugestao.chaves_da_outra.overlap(chaves),
            ),
        )
        .order_by(DadoDaSugestao.id)
        # Espera quem confirma a outra ponta ao mesmo tempo e relê a linha depois: pular a linha
        # travada perderia a ligação cujas duas pontas são confirmadas juntas. Os lados são
        # casados só depois da trava, com os identificadores que a outra gravou.
        .with_for_update()
        .execution_options(populate_existing=True)
    ))
    if not pendentes:
        return 0
    lado = _casador_dos_lados(sessao, pendentes)
    linhas: dict[_Chave, dict] = {}
    prazo: dict[UUID, datetime] = {}
    entraram = 0
    for d in pendentes:
        ponta = lado(d.ativo_id, d.chaves_da_ponta)
        outra = lado(d.outro_ativo_id, d.chaves_da_outra)
        if _FORA in (ponta, outra):
            sessao.delete(d)
        elif _ESPERA in (ponta, outra):
            _resolver_o_que_casou(d, ponta, outra)
        else:
            _somar(linhas, (d.importacao_id, ponta, d.grupo, d.chave, outra, d.fonte), d)
            prazo[d.importacao_id] = d.guardado_ate
            sessao.delete(d)
            entraram += 1
    sessao.flush()
    if linhas:
        _juntar_as_bases(sessao, linhas)
        _aplicar(sessao, linhas, autor)
        _guardar_a_nova_base(sessao, linhas, prazo)
    podar_dados_guardados(sessao)
    return entraram


def _casador_dos_lados(sessao: Session, pendentes: list[DadoDaSugestao]):  # noqa: ANN202
    """Casa cada lado pelos identificadores de agora, como a próxima importação casaria."""
    nos = {
        tuple(k.split(":", 1))
        for d in pendentes
        for k in (*d.chaves_da_ponta, *d.chaves_da_outra)
    }
    indice: dict[tuple[str, str], set[UUID]] = defaultdict(set)
    for ativo_id, tipo, valor in sessao.execute(
        select(AtivoIdentificador.ativo_id, AtivoIdentificador.tipo,
               AtivoIdentificador.valor_normalizado)
        .where(tuple_(AtivoIdentificador.tipo, AtivoIdentificador.valor_normalizado)
               .in_(sorted(nos)))
    ):
        indice[(tipo, valor)].add(ativo_id)
    congelado = {k: frozenset(v) for k, v in indice.items()}
    envolvidos = {a for v in congelado.values() for a in v}
    envolvidos |= {x for d in pendentes for x in (d.ativo_id, d.outro_ativo_id) if x}
    desativados = set(sessao.scalars(
        select(Ativo.id).where(Ativo.id.in_(envolvidos), Ativo.situacao == _DESATIVADO)
    ))

    def lado(ativo_id: UUID | None, chaves: list[str]) -> object:
        if ativo_id is None and chaves:
            c = casar_por_identificador(
                congelado, [ChaveTecnica(*k.split(":", 1)) for k in chaves]
            )
            if c is None:
                return _ESPERA
            if c.resultado is not ResultadoDoCasamento.CASADA:
                return _FORA
            ativo_id = c.ativo_id
        return _FORA if ativo_id in desativados else ativo_id

    return lado


def _resolver_o_que_casou(d: DadoDaSugestao, ponta: object, outra: object) -> None:
    """O lado que casou vira ativo; a linha espera a sugestão do outro lado."""
    if ponta is not _ESPERA and d.ativo_id is None:
        d.ativo_id, d.chaves_da_ponta = ponta, []
    if outra is not _ESPERA and outra is not None and d.outro_ativo_id is None:
        d.outro_ativo_id, d.chaves_da_outra = outra, []


def _somar(linhas: dict[_Chave, dict], k: _Chave, d: DadoDaSugestao) -> None:
    somar_no_lote(linhas, k, d.contagens, d.coletado_em)


def _juntar_as_bases(sessao: Session, linhas: dict[_Chave, dict]) -> None:
    """Junta a fotografia já guardada dos ativos que recebem, nos grupos de fotografia."""
    alvos = {(k[0], k[1], k[2]) for k in linhas if k[2] in FOTOGRAFIA}
    if not alvos:
        return
    bases = sessao.scalars(
        select(DadoDaSugestao).where(
            DadoDaSugestao.papel == BASE,
            tuple_(DadoDaSugestao.importacao_id, DadoDaSugestao.ativo_id, DadoDaSugestao.grupo)
            .in_(sorted(alvos, key=str)),
        )
    ).all()
    for b in bases:
        _somar(linhas, (b.importacao_id, b.ativo_id, b.grupo, b.chave, b.outro_ativo_id,
                        b.fonte), b)
        sessao.delete(b)
    sessao.flush()


def _aplicar(sessao: Session, linhas: dict[_Chave, dict], autor: UsuarioAtual) -> None:
    """Manda cada grupo de cada importação ao seu aplicador numa chamada só (consolidar, aplicar).

    Como na aplicação, o grupo da importação vai inteiro, com todas as datas de coleta dela: o
    aplicador consolida por ativo e fica com a mais nova. As importações vão da coleta mais velha
    à mais nova; dentro de uma, os grupos na ordem da aplicação.
    """
    por_grupo: dict[tuple[UUID, str], list[Resultado]] = defaultdict(list)
    mais_nova: dict[UUID, date] = {}
    for (iid, ativo_id, grupo, chave, outro, fonte), v in linhas.items():
        por_grupo[(iid, grupo)].append(
            Resultado(ativo_id, chave, outro, fonte, v["coletado_em"], v["dados"], iid)
        )
        mais_nova[iid] = max(mais_nova.get(iid, v["coletado_em"]), v["coletado_em"])
    for iid, grupo in sorted(por_grupo, key=lambda k: (mais_nova[k[0]], str(k[0]), k[1])):
        APLICADORES[grupo](sessao, por_grupo[(iid, grupo)], autor)


def _guardar_a_nova_base(
    sessao: Session, linhas: dict[_Chave, dict], prazo: dict[UUID, datetime]
) -> None:
    """A fotografia que acabou de entrar vira a base do ativo, até o prazo da importação."""
    sessao.add_all(
        base_da_linha(iid, ativo_id, grupo, chave, outro, fonte, v["coletado_em"], v["dados"],
                      guardado_ate=prazo[iid])
        for (iid, ativo_id, grupo, chave, outro, fonte), v in linhas.items()
        if grupo in FOTOGRAFIA and iid in prazo
    )
    sessao.flush()
