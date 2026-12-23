"""Fazer entrar no ativo os dados guardados da sugestão confirmada (envio único, confirmar).

A confirmação da sugestão de identificador casa de novo as linhas guardadas daquela chave,
com a mesma regra da importação (`casar_por_identificador`), e as manda aos mesmos aplicadores
da importação bruta (`APLICADORES`): as regras de data, de descarte e de "a confirmar" são as
da aplicação normal. A linha cuja outra ponta ainda espera outra sugestão fica guardada; a que
casa com mais de um ativo, ou cuja ponta já casada é de ativo desativado, sai sem entrar; a que
cai num ativo desativado pela chave sugerida fica para a poda decidir (a chave pode estar
sugerida a outro ativo).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from typing import NamedTuple
from uuid import UUID

from sqlalchemy import or_, select, true, tuple_
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoEvento, AtivoIdentificador, DadoDaSugestao
from app.casos_de_uso.aplicadores_da_varredura import APLICADORES, Resultado, somar_no_lote
from app.casos_de_uso.aplicar_coleta_databricks import aplicar_detalhes
from app.casos_de_uso.casar_com_ativos import SITUACAO_FORA
from app.casos_de_uso.dados_da_sugestao import (
    BASE,
    FOTOGRAFIA,
    PENDENTE,
    base_da_linha,
    podar_dados_guardados,
)
from app.dominio.casamento_da_varredura import (
    ResultadoDoCasamento,
    casar_por_identificador,
    ler_chave_em_texto,
)
from app.dominio.dados_que_entraram import texto_das_contagens
from app.dominio.identidade import UsuarioAtual
from app.dominio.leitores import databricks

#: As frases do evento no ativo que recebeu; `{}` são as contagens por fonte e grupo.
LEVADOS_AO_APLICAR = "Dados guardados da varredura levados ao ativo ao aplicar a importação ({})"
LEVADOS_PELA_CONFIRMACAO = (
    "Dados guardados da varredura levados ao ativo pela confirmação de um identificador em "
    "outro ativo ({})"
)
#: Um lado da linha ainda sem dono: espera outra sugestão.
_ESPERA = object()
#: Um lado que nunca vai entrar (mais de um ativo, ou a ponta já casada desativada): sai.
_FORA = object()
#: O lado pendente que casou com um ativo desativado: não entra agora, fica para a poda.
_NO_DESATIVADO = object()


class _Destino(NamedTuple):
    """Onde a linha guardada entra: a mesma soma da área do resultado, por importação."""

    importacao_id: UUID
    ativo_id: UUID
    grupo: str
    chave: str
    outro_ativo_id: UUID | None
    fonte: str


class DadosQueEntraram(NamedTuple):
    """Quantas linhas guardadas entraram e quantas ficaram de fora nesta confirmação.

    Args:
        entraram: as levadas ao aplicador, tirando as do ativo que deu erro ao gravar.
        nao_entraram: casaram com mais de um ativo, com ativo desativado, ou o ativo deu erro
            ao gravar.
        por_ativo: as que entraram, por ativo que recebeu → fonte → grupo (o histórico).
    """

    entraram: int
    nao_entraram: int
    por_ativo: Mapping[UUID, Mapping[str, Mapping[str, int]]]

    def resumo(self) -> dict[str, int]:
        """Dá os dois números do relatório da aplicação (resumo, totais, `dados_guardados`)."""
        return {"entraram": self.entraram, "nao_entraram": self.nao_entraram}

    def por_fonte(self) -> dict[str, dict[str, int]]:
        """Soma as que entraram em todos os ativos, por fonte → grupo (contagens, total)."""
        soma: dict[str, Counter[str]] = defaultdict(Counter)
        for fontes in self.por_ativo.values():
            for fonte, grupos in fontes.items():
                soma[fonte].update(grupos)
        return {f: dict(g) for f, g in soma.items()}


def entrar_dados_guardados(
    sessao: Session,
    chaves: Iterable[str],
    autor: UsuarioAtual,
    *,
    importacao_id: UUID | None = None,
) -> DadosQueEntraram:
    """Aplica os dados guardados das chaves confirmadas (envio único, entrar, confirmar).

    Roda depois de gravar os identificadores confirmados, com o ativo travado, ou ao aplicar a
    importação, para a chave confirmada entre a simulação e a aplicação. A fotografia do ativo
    (detalhes, login, uso) é refeita com a base guardada e o que entrou, e fica como a nova
    base, para a próxima confirmação do mesmo ativo não apagar esta.

    Args:
        chaves: os identificadores confirmados, como `tipo:valor normalizado`.
        autor: quem confirmou ou aplicou; vai aos aplicadores como quem aplica.
        importacao_id: só o guardado desta importação; nulo, o de todas.
    Returns:
        Quantas linhas guardadas entraram e quantas ficaram de fora.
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
            DadoDaSugestao.importacao_id == importacao_id if importacao_id else true(),
        )
        .order_by(DadoDaSugestao.id)
        # Espera quem confirma a outra ponta ao mesmo tempo e relê a linha depois: pular a linha
        # travada perderia a ligação cujas duas pontas são confirmadas juntas. Os lados são
        # casados só depois da trava, com os identificadores que a outra gravou.
        .with_for_update()
        .execution_options(populate_existing=True)
    ))
    if not pendentes:
        return DadosQueEntraram(0, 0, {})
    lado = _casador_dos_lados(sessao, pendentes)
    linhas: dict[_Destino, dict] = {}
    vindas: Counter[_Destino] = Counter()
    prazo: dict[UUID, datetime] = {}
    nao_entraram = 0
    for d in pendentes:
        lados = (lado(d.ativo_id, d.chaves_da_ponta), lado(d.outro_ativo_id, d.chaves_da_outra))
        if _FORA in lados:
            sessao.delete(d)
            nao_entraram += 1
        elif _ESPERA in lados or _NO_DESATIVADO in lados:
            nao_entraram += _NO_DESATIVADO in lados
            _resolver_o_que_casou(d, *lados)
        else:
            k = _Destino(d.importacao_id, lados[0], d.grupo, d.chave, lados[1], d.fonte)
            _somar(linhas, k, d)
            vindas[k] += 1
            prazo[d.importacao_id] = d.guardado_ate
            sessao.delete(d)
    sessao.flush()
    falharam: set[tuple[UUID, UUID]] = set()
    if linhas:
        _juntar_as_bases(sessao, linhas)
        falharam = _aplicar(sessao, linhas, autor)
        _guardar_a_nova_base(sessao, linhas, prazo)
    podar_dados_guardados(sessao)
    com_erro = sum(n for k, n in vindas.items() if _falhou(k, falharam))
    por_ativo: dict[UUID, dict[str, dict[str, int]]] = defaultdict(lambda: defaultdict(dict))
    for k, n in vindas.items():
        if not _falhou(k, falharam):
            grupos = por_ativo[k.ativo_id][k.fonte]
            grupos[k.grupo] = grupos.get(k.grupo, 0) + n
    return DadosQueEntraram(
        vindas.total() - com_erro,
        nao_entraram + com_erro,
        {a: dict(fontes) for a, fontes in por_ativo.items()},
    )


def registrar_nos_que_receberam(
    sessao: Session,
    entrada: DadosQueEntraram,
    autor: UsuarioAtual,
    texto: str,
    *,
    exceto: UUID | None = None,
    **dados: object,
) -> None:
    """Conta no histórico de cada ativo que recebeu dados guardados (evento, rastro, contagens).

    As contagens são das linhas guardadas levadas ao aplicador; ele aplica as regras de sempre
    (coleta mais velha não muda nada, ligação descartada não volta), como na importação.

    Args:
        texto: a frase do evento, com `{}` no lugar das contagens por fonte e grupo.
        exceto: o ativo que já ganhou o seu evento (o confirmado, na confirmação).
        dados: o que vai junto em `dados` do evento, além de `por_fonte`.
    """
    sessao.add_all(
        AtivoEvento(
            ativo_id=ativo_id,
            tipo="varredura",
            texto=texto.format(texto_das_contagens(fontes)),
            dados={**dados, "por_fonte": fontes},
            por=autor.id,
        )
        for ativo_id, fontes in sorted(entrada.por_ativo.items(), key=lambda x: str(x[0]))
        if ativo_id != exceto
    )


def _casador_dos_lados(sessao: Session, pendentes: list[DadoDaSugestao]):  # noqa: ANN202
    """Casa cada lado pelos identificadores de agora, como a próxima importação casaria."""
    nos = {
        ler_chave_em_texto(k).normalizada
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
        select(Ativo.id).where(Ativo.id.in_(envolvidos), Ativo.situacao == SITUACAO_FORA)
    ))

    def lado(ativo_id: UUID | None, chaves: list[str]) -> object:
        if ativo_id is not None or not chaves:
            return _FORA if ativo_id in desativados else ativo_id
        c = casar_por_identificador(congelado, [ler_chave_em_texto(k) for k in chaves])
        if c is None:
            return _ESPERA
        if c.resultado is not ResultadoDoCasamento.CASADA:
            return _FORA
        return _NO_DESATIVADO if c.ativo_id in desativados else c.ativo_id

    return lado


def _resolver_o_que_casou(d: DadoDaSugestao, ponta: object, outra: object) -> None:
    """O lado que casou com ativo em uso vira ativo; o outro continua esperando uma sugestão."""
    sem_dono = (_ESPERA, _NO_DESATIVADO)
    if ponta not in sem_dono and d.ativo_id is None:
        d.ativo_id, d.chaves_da_ponta = ponta, []
    if outra not in sem_dono and outra is not None and d.outro_ativo_id is None:
        d.outro_ativo_id, d.chaves_da_outra = outra, []


def _somar(linhas: dict[_Destino, dict], k: _Destino, d: DadoDaSugestao) -> None:
    somar_no_lote(linhas, k, d.contagens, d.coletado_em)


def _juntar_as_bases(sessao: Session, linhas: dict[_Destino, dict]) -> None:
    """Junta as linhas-base dos ativos que recebem, nos grupos de fotografia.

    Trava antes os ativos que recebem, na ordem do id: duas confirmações de sugestões diferentes
    podem refazer a fotografia do mesmo ativo (o dono do aplicativo), e a que lesse a base antes
    de a outra gravar apagaria o que a outra fez entrar. A base é lida depois da trava.
    """
    alvos = {(k.importacao_id, k.ativo_id, k.grupo) for k in linhas if k.grupo in FOTOGRAFIA}
    if not alvos:
        return
    recebem = {ativo_id for _, ativo_id, _ in alvos}
    sessao.execute(
        select(Ativo.id).where(Ativo.id.in_(recebem)).order_by(Ativo.id).with_for_update()
    )
    bases = sessao.scalars(
        select(DadoDaSugestao)
        .where(
            DadoDaSugestao.papel == BASE,
            tuple_(DadoDaSugestao.importacao_id, DadoDaSugestao.ativo_id, DadoDaSugestao.grupo)
            .in_(sorted(alvos, key=str)),
        )
        .execution_options(populate_existing=True)
    ).all()
    for b in bases:
        k = _Destino(b.importacao_id, b.ativo_id, b.grupo, b.chave, b.outro_ativo_id, b.fonte)
        _somar(linhas, k, b)
        sessao.delete(b)
    sessao.flush()


def _aplicar(sessao: Session, linhas: dict[_Destino, dict], autor: UsuarioAtual) -> set[UUID]:
    """Manda cada grupo de cada importação ao seu aplicador numa chamada só (consolidar, aplicar).

    Como na aplicação, o grupo da importação vai inteiro, com todas as datas de coleta dela: o
    aplicador consolida por ativo e fica com a mais nova. As importações vão da coleta mais velha
    à mais nova; dentro de uma, os grupos na ordem da aplicação.

    Returns:
        (importação, ativo) cujos detalhes do Databricks deram erro ao gravar (nada entrou).
    """
    por_grupo: dict[tuple[UUID, str], list[Resultado]] = defaultdict(list)
    mais_nova: dict[UUID, date] = {}
    for k, v in linhas.items():
        por_grupo[(k.importacao_id, k.grupo)].append(
            Resultado(k.ativo_id, k.chave, k.outro_ativo_id, k.fonte, v["coletado_em"],
                      v["dados"], k.importacao_id)
        )
        mais_nova[k.importacao_id] = max(
            mais_nova.get(k.importacao_id, v["coletado_em"]), v["coletado_em"]
        )
    falharam: set[tuple[UUID, UUID]] = set()
    for iid, grupo in sorted(por_grupo, key=lambda k: (mais_nova[k[0]], str(k[0]), k[1])):
        if grupo == databricks.GRUPO_DETALHES:
            # Por importação: o erro numa não tira da conta o que a outra gravou no mesmo ativo.
            da_importacao: set[UUID] = set()
            aplicar_detalhes(sessao, por_grupo[(iid, grupo)], autor, falharam=da_importacao)
            falharam |= {(iid, a) for a in da_importacao}
        else:
            APLICADORES[grupo](sessao, por_grupo[(iid, grupo)], autor)
    return falharam


def _falhou(k: _Destino, falharam: set[tuple[UUID, UUID]]) -> bool:
    return k.grupo == databricks.GRUPO_DETALHES and (k.importacao_id, k.ativo_id) in falharam


def _guardar_a_nova_base(
    sessao: Session, linhas: dict[_Destino, dict], prazo: dict[UUID, datetime]
) -> None:
    """A fotografia que acabou de entrar vira a base do ativo, até o prazo da importação.

    A do ativo que deu erro ao gravar também: a próxima confirmação nele tenta de novo.
    """
    sessao.add_all(
        base_da_linha(
            k.importacao_id, k.ativo_id, k.grupo, k.chave, k.outro_ativo_id, k.fonte,
            v["coletado_em"], v["dados"], guardado_ate=prazo[k.importacao_id],
        )
        for k, v in linhas.items()
        if k.grupo in FOTOGRAFIA and k.importacao_id in prazo
    )
    sessao.flush()
