"""Casar as linhas da varredura bruta com os ativos cadastrados.

O envio em partes chama, por parte, o `CasadorDaImportacao`: um `Casador`, que
lê os identificadores técnicos uma vez e consulta o nome parecido pelo índice `ativo_nome_trgm`
(operador `%`, limiar padrão do `pg_trgm`). Só a linha casada por identificador grava dado no
ativo; a casada por nome parecido gera, ao aplicar, uma sugestão de identificador no ativo mais
parecido, e os dados dela ficam guardados até a confirmação (`dados_da_sugestao`). Nenhum ativo
é criado.
Ao aplicar, o grafo da coleta também sugere, pela ligação entre as fontes, os identificadores
ligados a um já confirmado (`aplicar_ligacoes_entre_fontes`).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import NamedTuple, Protocol
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, func, select, tuple_
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoIdentificador, SugestaoDeIdentificador
from app.casos_de_uso.consultar_identificadores import ja_tem, tipos_do_dominio
from app.casos_de_uso.ler_ficha import buscar_ativo
from app.casos_de_uso.sugestoes_da_varredura import foi_descartada
from app.dominio.casamento_da_varredura import (
    ALVO_IDENTIFICADOR,
    LIGACAO_ENTRE_FONTES,
    NOME_PARECIDO,
    SEM_CORRESPONDENCIA,
    SO_PLATAFORMA,
    Casamento,
    ChaveTecnica,
    NomeDeSistema,
    ResultadoDoCasamento,
    casar_por_identificador,
    chave_em_texto,
    chaves_pendentes,
    conferir_nome_de_sistema,
    escolher_o_mais_parecido,
    substitui_a_sugestao,
)
from app.dominio.erros import RegraViolada
from app.dominio.grafo_da_coleta import (
    CATALOGO,
    SCHEMA,
    SUGERIVEIS,
    GrafoDaColeta,
    LigacaoSugerida,
    No,
    propagar,
)
from app.dominio.identidade import UsuarioAtual
from app.dominio.identificadores import TipoDeIdentificador, conferir, normalizar
from app.dominio.leitor_de_varredura import Casamento as CasamentoDaPonta
from app.dominio.leitor_de_varredura import Elo, Ponta
from app.dominio.varredura import Resultado, conferir_fonte

#: O ativo desativado não recebe sugestão: ninguém o mantém.
SITUACAO_FORA = "desativado"
#: Bastam dois: o primeiro e quem empata com ele.
_CANDIDATOS = 2
SO_NOME_PARECIDO = (
    "Esta linha não gera sugestão de identificador: ela casou pelo identificador ou não tem "
    "nome parecido. Só a casada por nome parecido sugere."
)


class Casador:
    """Casa cada linha da importação com um ativo (identificador igual, nome parecido, sem par).

    Um por importação: os identificadores são lidos ao criar, e a busca por nome parecido fica
    em memória pelo texto, para a linha repetida não consultar o banco de novo.
    """

    def __init__(
        self,
        indice: Mapping[tuple[str, str], frozenset[UUID]],
        tipos: Mapping[str, TipoDeIdentificador],
    ) -> None:
        self._indice = indice
        self._tipos = tipos
        self._parecidos: dict[str, list[tuple[UUID, float]]] = {}

    @classmethod
    def carregar(cls, sessao: Session) -> Casador:
        """Prepara o casamento da importação (carrega o índice de identificadores, uma vez)."""
        indice: dict[tuple[str, str], set[UUID]] = defaultdict(set)
        for ativo_id, tipo, valor in sessao.execute(
            select(
                AtivoIdentificador.ativo_id,
                AtivoIdentificador.tipo,
                AtivoIdentificador.valor_normalizado,
            )
        ):
            indice[(tipo, valor)].add(ativo_id)
        return cls({k: frozenset(v) for k, v in indice.items()}, tipos_do_dominio(sessao))

    def casar(
        self, sessao: Session, chaves: Iterable[ChaveTecnica], nome: NomeDeSistema | None = None
    ) -> Casamento:
        """Casa a linha: primeiro pelas chaves técnicas, depois pelo nome de sistema parecido.

        Args:
            chaves: os identificadores da linha, em ordem de preferência.
            nome: o nome de sistema da linha (nunca de pessoa) e o identificador a sugerir.
        Raises:
            RegraViolada: o nome vazio, a sugestão do tipo Outro ou fora do formato do tipo.
        """
        chaves = list(chaves)
        if nome is not None:
            # A sugestão que já é identificador de algum ativo casa por ele, sem pedir confirmação.
            chaves.append(nome.sugere)
        achado = casar_por_identificador(self._indice, chaves)
        if achado is not None:
            return achado
        if nome is None:
            return SEM_CORRESPONDENCIA
        self._conferir(nome)
        return escolher_o_mais_parecido(self._parecidos_com(sessao, nome.texto.strip()), nome)

    def _conferir(self, nome: NomeDeSistema) -> None:
        conferir_nome_de_sistema(nome)
        tipo = self._tipos.get(nome.sugere.tipo)
        if tipo is None:
            raise RegraViolada(SO_PLATAFORMA)
        conferir(tipo, nome.sugere.valor, None)

    def _parecidos_com(self, sessao: Session, texto: str) -> list[tuple[UUID, float]]:
        if texto not in self._parecidos:
            nota = func.similarity(Ativo.nome, texto)
            self._parecidos[texto] = [
                (ativo_id, float(n))
                for ativo_id, n in sessao.execute(
                    select(Ativo.id, nota)
                    .where(Ativo.nome.op("%")(texto), Ativo.situacao != SITUACAO_FORA)
                    .order_by(nota.desc(), Ativo.id)
                    .limit(_CANDIDATOS)
                )
            ]
        return self._parecidos[texto]


def sugerir_identificador(
    sessao: Session,
    c: Casamento,
    *,
    fonte: str,
    coletado_em: date,
) -> Resultado:
    """Grava a sugestão de identificador no ativo mais parecido (nome parecido, a confirmar).

    Roda ao aplicar a importação, nunca na simulação. Uma por (ativo, tipo, valor): a coleta
    mais nova atualiza a data e a semelhança e troca o `id`, para quem decidiu olhando a
    anterior recarregar a ficha; o descartado neste ativo não volta. Trava o ativo antes de
    conferir: a confirmação e o descarte travam o mesmo ativo, então não se cruzam.

    Args:
        c: o casamento `POR_NOME_PARECIDO` da linha.
        coletado_em: a data da coleta, não a da importação.
    Returns:
        Sugerida, substituiu (coleta mais nova), igual (já sugerida ou já identificador do
        ativo) ou já descartada.
    Raises:
        RegraViolada: o casamento não é por nome parecido, ou a fonte está fora da lista.
    """
    if c.resultado is not ResultadoDoCasamento.POR_NOME_PARECIDO:
        raise RegraViolada(SO_NOME_PARECIDO)
    return _gravar_sugestao(
        sessao,
        c.ativo_id,
        c.sugestao,
        c.nome_na_varredura,
        _Motivo(semelhanca=c.semelhanca),
        fonte=fonte,
        coletado_em=coletado_em,
    )


@dataclass(frozen=True)
class _Motivo:
    """Por que se sugere: a semelhança do nome parecido ou o caminho da ligação entre fontes."""

    semelhanca: float | None = None
    ligacao: str | None = None

    @property
    def codigo(self) -> str:
        return LIGACAO_ENTRE_FONTES if self.ligacao else NOME_PARECIDO


def _gravar_sugestao(
    sessao: Session,
    ativo_id: UUID,
    chave: ChaveTecnica,
    nome_na_varredura: str,
    motivo: _Motivo,
    *,
    fonte: str,
    coletado_em: date,
) -> Resultado:
    """Grava ou atualiza a sugestão do ativo; o descartado e o já identificador não voltam.

    Uma por (ativo, tipo, valor), qualquer que seja o motivo: a coleta mais nova troca o motivo,
    os dados e o `id` (na mesma data, a ligação entre fontes troca o nome parecido). Trava o
    ativo antes de conferir, como a confirmação e o descarte.
    """
    conferir_fonte(fonte)
    buscar_ativo(sessao, ativo_id, trava=True)
    tipo, valor = chave.tipo, chave.valor.strip()
    normalizado = normalizar(valor)
    descarte = chave_em_texto(tipo, valor)
    if foi_descartada(sessao, ativo_id, ALVO_IDENTIFICADOR, descarte):
        return Resultado.JA_DESCARTADA
    if ja_tem(sessao, ativo_id, tipo, normalizado):
        return Resultado.IGUAL
    atual = sessao.scalar(
        select(SugestaoDeIdentificador)
        .where(
            SugestaoDeIdentificador.ativo_id == ativo_id,
            SugestaoDeIdentificador.tipo == tipo,
            SugestaoDeIdentificador.valor_normalizado == normalizado,
        )
        .execution_options(populate_existing=True)
    )
    if atual is None:
        sessao.add(
            SugestaoDeIdentificador(
                ativo_id=ativo_id,
                tipo=tipo,
                valor=valor,
                valor_normalizado=normalizado,
                nome_na_varredura=nome_na_varredura,
                fonte=fonte,
                coletado_em=coletado_em,
                semelhanca=motivo.semelhanca,
                motivo=motivo.codigo,
                ligacao=motivo.ligacao,
            )
        )
        sessao.flush()
        return Resultado.SUGERIDA
    if not substitui_a_sugestao(atual.coletado_em, coletado_em, atual.motivo, motivo.codigo):
        return Resultado.IGUAL
    atual.nome_na_varredura, atual.fonte, atual.coletado_em = (
        nome_na_varredura,
        fonte,
        coletado_em,
    )
    atual.semelhanca, atual.motivo, atual.ligacao = (
        motivo.semelhanca,
        motivo.codigo,
        motivo.ligacao,
    )
    atual.id = uuid4()
    sessao.flush()
    return Resultado.SUBSTITUIU


# -- o encaixe no envio em partes (contrato do envio em partes, B2 e B4) --------------------

#: O grupo da área do resultado que guarda a sugestão entre a simulação e a aplicação.
GRUPO_DA_SUGESTAO = "sugestao_de_identificador"


class AreaDoResultado(Protocol):
    """O que o casador usa da área do resultado do envio em partes (guardar até aplicar).

    A área é do envio em partes, que importa este módulo: aqui só a forma, sem o import.
    """

    def somar(
        self,
        ativo_id: UUID,
        grupo: str,
        chave: str,
        dados: Mapping[str, int | str],
        *,
        fonte: str,
        coletado_em: date,
    ) -> None:
        """Soma o achado do ativo no grupo, até a aplicação."""
        ...


class ResultadoGuardado(Protocol):
    """O que o aplicador lê de uma linha da área do resultado (ativo, chave, nome, coleta).

    O ativo é nulo só no elo do grafo da coleta.
    """

    ativo_id: UUID | None
    chave: str
    fonte: str
    coletado_em: date
    contagens: Mapping[str, int | str]


class CasadorDaImportacao:
    """Casa a ponta de um achado do leitor durante a simulação (envio em partes, casador).

    Um por parte: lê os identificadores ao criar. O leitor põe primeiro, na ponta, o
    identificador que o ativo receberia como sugestão. Sem identificador, a ponta não tem o que
    sugerir e o nome não é comparado: o nome parecido só gera sugestão de identificador (decisão
    Q3), nunca dado. O nome parecido vai para a área do resultado, no grupo da sugestão, e só
    vira `sugestao_de_identificador` ao aplicar.

    Args:
        area: a área do resultado da importação.
        fonte: a plataforma do arquivo, e `coletado_em` a data da coleta dele.
    """

    def __init__(
        self, sessao: Session, area: AreaDoResultado, *, fonte: str, coletado_em: date
    ) -> None:
        self._sessao = sessao
        self._area = area
        self._fonte = fonte
        self._coletado_em = coletado_em
        self._casador = Casador.carregar(sessao)

    def casar(self, ponta: Ponta) -> CasamentoDaPonta:
        """Casa a ponta do achado (identificador, nome parecido) e guarda a sugestão na área.

        Returns:
            O ativo e como casou, nos nomes do envio em partes; o empate conta como sem
            correspondência. A ponta que pode virar sugestão leva os identificadores em
            `pendente` (envio único).
        """
        chaves = [ChaveTecnica(i.tipo, i.valor) for i in ponta.identificadores]
        nome = None
        if ponta.nome and chaves:
            nome = NomeDeSistema(texto=ponta.nome, sugere=chaves[0])
        try:
            c = self._casador.casar(self._sessao, chaves, nome)
        except RegraViolada:
            # Identificador fora do formato do tipo, ou nome que não é de sistema: nada a sugerir.
            c = SEM_CORRESPONDENCIA
        if c.resultado is ResultadoDoCasamento.POR_NOME_PARECIDO:
            self._area.somar(
                c.ativo_id,
                GRUPO_DA_SUGESTAO,
                f"{c.sugestao.tipo}:{c.sugestao.valor.strip()}",
                {"nome": c.nome_na_varredura},
                fonte=self._fonte,
                coletado_em=self._coletado_em,
            )
        return CasamentoDaPonta(c.ativo_id, c.como, chaves_pendentes(chaves, c))


def aplicar_sugestoes_de_identificador(
    sessao: Session, resultados: Iterable[ResultadoGuardado], _autor: UsuarioAtual
) -> dict[str, int]:
    """Grava as sugestões de identificador guardadas na simulação (aplicador do grupo).

    Cada linha é casada de novo antes de gravar: entre a simulação e a aplicação, o ativo pode
    ter sido desativado, o identificador pode ter ido para outro ativo, ou outro nome pode ter
    ficado mais parecido. A que não dá mais nome parecido com o mesmo ativo, e a que não se lê
    (chave sem tipo, sem nome, fora do formato), conta como obsoleta e não grava.

    Args:
        _autor: quem aplica; a sugestão não tem autor (ninguém a deu ainda).

    Returns:
        Quantas deram em cada resultado (sugerida, igual, substituiu, já descartada, obsoleta).
    """
    casador = Casador.carregar(sessao)
    contagem: dict[str, int] = defaultdict(int)
    for r in resultados:
        c = _casar_de_novo(sessao, casador, r)
        if c is None:
            contagem[OBSOLETA] += 1
            continue
        resultado = sugerir_identificador(sessao, c, fonte=r.fonte, coletado_em=r.coletado_em)
        contagem[str(resultado)] += 1
    return dict(contagem)


#: A sugestão guardada na simulação que não vale mais na aplicação.
OBSOLETA = "obsoleta"
#: O valor que o grafo ligou e que o formato do tipo de identificador recusa.
FORA_DO_FORMATO = "fora_do_formato"
#: O schema que o grafo ligou e cujo catálogo é identificador de outro ativo.
CATALOGO_DE_OUTRO = "catalogo_de_outro_ativo"


def aplicar_ligacoes_entre_fontes(
    sessao: Session, resultados: Iterable[ResultadoGuardado], _autor: UsuarioAtual
) -> dict[str, int]:
    """Sugere os identificadores que as fontes ligam a um já confirmado (aplicador do grafo).

    Monta o grafo da coleta com os elos guardados na importação e propaga, a partir dos
    identificadores confirmados agora (na aplicação, não na simulação), até dois saltos
    (`grafo_da_coleta`). Cada ligação vira uma sugestão a confirmar com o motivo
    `ligacao_entre_fontes`; nada entra no ativo sem uma pessoa confirmar. O ativo desativado
    não recebe, e o que já é identificador de algum ativo não é sugerido.

    Args:
        resultados: as linhas do grupo do grafo (elo na chave, sem ativo).
        _autor: quem aplica; a sugestão não tem autor (ninguém a deu ainda).
    Returns:
        Quantas deram em cada resultado (sugerida, igual, substituiu, já descartada, fora do
        formato, catálogo de outro ativo).
    """
    tipos = tipos_do_dominio(sessao)
    contagem: dict[str, int] = defaultdict(int)
    for s in ligacoes_possiveis(sessao, resultados):
        recusa = _recusa_da_ligacao(sessao, tipos, s)
        if recusa:
            contagem[recusa] += 1
            continue
        resultado = _gravar_sugestao(
            sessao,
            s.ativo_id,
            ChaveTecnica(s.tipo, s.valor),
            s.nome_na_varredura,
            _Motivo(ligacao=s.ligacao),
            fonte=s.fonte,
            coletado_em=s.coletado_em,
        )
        contagem[str(resultado)] += 1
    return dict(contagem)


class Dono(NamedTuple):
    """Um identificador confirmado que pode ser nó do grafo: o ativo e a situação dele."""

    ativo_id: UUID
    tipo: str
    valor_normalizado: str
    situacao: str


def donos_confirmados(sessao: Session) -> list[Dono]:
    """Os identificadores confirmados dos tipos que o grafo liga, de todos os ativos."""
    return _ler_donos(sessao, AtivoIdentificador.tipo.in_(SUGERIVEIS))


def ligacoes_possiveis(
    sessao: Session,
    resultados: Iterable[ResultadoGuardado],
    donos: Iterable[Dono] | None = None,
) -> list[LigacaoSugerida]:
    """Propaga pelo grafo da coleta os identificadores confirmados agora (ligação, alcance, elos).

    Monta o grafo com os elos guardados e caminha, até dois saltos, a partir dos identificadores
    que os ativos têm confirmados neste momento. Não grava nada: o formato do tipo e o catálogo de
    outro ativo ainda podem recusar a ligação.

    Args:
        resultados: as linhas do grupo do grafo (elo na chave, sem ativo).
        donos: os confirmados já lidos por quem escolheu os elos pela vizinhança deles; a
            confirmação que chega depois não entra pela metade. Nulo: lidos agora.
    """
    grafo = GrafoDaColeta()
    for r in resultados:
        elo = Elo.da_chave(r.chave)
        if elo is not None:
            grafo.ligar(elo, r.fonte, r.coletado_em)
    nos = grafo.nos_sugeriveis()
    if donos is None:
        donos = _donos_dos_nos(sessao, nos)
    return propagar(grafo, *_juntar_donos(donos, nos))


def _recusa_da_ligacao(
    sessao: Session, tipos: Mapping[str, TipoDeIdentificador], s: LigacaoSugerida
) -> str | None:
    """Diz por que a ligação não vira sugestão (recusa, formato, catálogo); nulo se vira.

    O schema de um catálogo que é identificador de outro ativo casaria com os dois ativos.
    """
    try:
        conferir(tipos[s.tipo], s.valor, None)
    except (KeyError, RegraViolada):
        return FORA_DO_FORMATO
    if s.tipo != SCHEMA:
        return None
    de_outro = sessao.scalar(
        select(AtivoIdentificador.ativo_id)
        .where(
            AtivoIdentificador.tipo == CATALOGO,
            AtivoIdentificador.valor_normalizado == normalizar(s.valor.split(".", 1)[0]),
            AtivoIdentificador.ativo_id != s.ativo_id,
        )
        .limit(1)
    )
    return CATALOGO_DE_OUTRO if de_outro else None


def _donos_dos_nos(sessao: Session, nos: set[No]) -> list[Dono]:
    """Os identificadores confirmados que são nós do grafo."""
    if not nos:
        return []
    par = tuple_(AtivoIdentificador.tipo, AtivoIdentificador.valor_normalizado)
    return _ler_donos(sessao, par.in_(sorted(nos)))


def _ler_donos(sessao: Session, filtro: ColumnElement[bool]) -> list[Dono]:
    consulta = (
        select(
            AtivoIdentificador.ativo_id,
            AtivoIdentificador.tipo,
            AtivoIdentificador.valor_normalizado,
            Ativo.situacao,
        )
        .join(Ativo, Ativo.id == AtivoIdentificador.ativo_id)
        .where(filtro)
    )
    return [Dono(*linha) for linha in sessao.execute(consulta)]


def _juntar_donos(
    donos: Iterable[Dono], nos: set[No]
) -> tuple[dict[No, frozenset[UUID]], set[UUID]]:
    """Os ativos de cada nó do grafo pelo identificador confirmado, e os que podem receber."""
    por_no: dict[No, set[UUID]] = defaultdict(set)
    recebem: set[UUID] = set()
    for d in donos:
        if (d.tipo, d.valor_normalizado) not in nos:
            continue
        por_no[(d.tipo, d.valor_normalizado)].add(d.ativo_id)
        if d.situacao != SITUACAO_FORA:
            recebem.add(d.ativo_id)
    return {k: frozenset(v) for k, v in por_no.items()}, recebem


def _casar_de_novo(sessao: Session, casador: Casador, r: ResultadoGuardado) -> Casamento | None:
    tipo, separador, valor = r.chave.partition(":")
    nome = r.contagens.get("nome")
    if not separador or not isinstance(nome, str):
        return None
    try:
        c = casador.casar(sessao, [], NomeDeSistema(nome, ChaveTecnica(tipo, valor)))
    except RegraViolada:
        return None
    if c.resultado is not ResultadoDoCasamento.POR_NOME_PARECIDO or c.ativo_id != r.ativo_id:
        return None
    return c
