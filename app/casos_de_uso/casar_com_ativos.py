"""Casar as linhas da varredura bruta com os ativos cadastrados.

É o que os leitores das plataformas (etapas 2 a 4) chamam: um `Casador` por importação, que
lê os identificadores técnicos uma vez e consulta o nome parecido pelo índice `ativo_nome_trgm`
(operador `%`, limiar padrão do `pg_trgm`). Só a linha casada por identificador grava dado no
ativo; a casada por nome parecido gera, ao aplicar, uma sugestão de identificador no ativo mais
parecido, e os dados dela só entram na aplicação seguinte à confirmação. Nenhum ativo é criado.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoIdentificador, SugestaoDeIdentificador
from app.casos_de_uso.consultar_identificadores import ja_tem, tipos_do_dominio
from app.casos_de_uso.ler_ficha import buscar_ativo
from app.casos_de_uso.sugestoes_da_varredura import foi_descartada
from app.dominio.casamento_da_varredura import (
    ALVO_IDENTIFICADOR,
    SEM_CORRESPONDENCIA,
    SO_PLATAFORMA,
    Casamento,
    ChaveTecnica,
    NomeDeSistema,
    ResultadoDoCasamento,
    casar_por_identificador,
    conferir_nome_de_sistema,
    descarte_do_identificador,
    escolher_o_mais_parecido,
    substitui_a_sugestao,
)
from app.dominio.erros import RegraViolada
from app.dominio.identificadores import TipoDeIdentificador, conferir, normalizar
from app.dominio.varredura import Resultado, conferir_fonte

#: O ativo desativado não recebe sugestão: ninguém o mantém.
_SITUACAO_FORA = "desativado"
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
                    .where(Ativo.nome.op("%")(texto), Ativo.situacao != _SITUACAO_FORA)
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
    importacao_id: UUID | None = None,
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
    conferir_fonte(fonte)
    buscar_ativo(sessao, c.ativo_id, trava=True)
    tipo, valor = c.sugestao.tipo, c.sugestao.valor.strip()
    normalizado = normalizar(valor)
    descarte = descarte_do_identificador(tipo, valor)
    if foi_descartada(sessao, c.ativo_id, ALVO_IDENTIFICADOR, descarte):
        return Resultado.JA_DESCARTADA
    if ja_tem(sessao, c.ativo_id, tipo, normalizado):
        return Resultado.IGUAL
    atual = sessao.scalar(
        select(SugestaoDeIdentificador)
        .where(
            SugestaoDeIdentificador.ativo_id == c.ativo_id,
            SugestaoDeIdentificador.tipo == tipo,
            SugestaoDeIdentificador.valor_normalizado == normalizado,
        )
        .execution_options(populate_existing=True)
    )
    if atual is None:
        sessao.add(
            SugestaoDeIdentificador(
                ativo_id=c.ativo_id,
                tipo=tipo,
                valor=valor,
                valor_normalizado=normalizado,
                nome_na_varredura=c.nome_na_varredura,
                fonte=fonte,
                coletado_em=coletado_em,
                semelhanca=c.semelhanca,
                importacao_id=importacao_id,
            )
        )
        sessao.flush()
        return Resultado.SUGERIDA
    if not substitui_a_sugestao(atual.coletado_em, coletado_em):
        return Resultado.IGUAL
    atual.nome_na_varredura, atual.fonte, atual.coletado_em = (
        c.nome_na_varredura,
        fonte,
        coletado_em,
    )
    atual.semelhanca, atual.importacao_id = c.semelhanca, importacao_id
    atual.id = uuid4()
    sessao.flush()
    return Resultado.SUBSTITUIU


# -- o encaixe no envio em partes (contrato do envio em partes, B2 e B4) --------------------

#: O grupo da área do resultado que guarda a sugestão entre a simulação e a aplicação.
GRUPO_DA_SUGESTAO = "sugestao_de_identificador"


class _Identificador(Protocol):
    tipo: str
    valor: str


class _Ponta(Protocol):
    identificadores: Sequence[_Identificador]
    nome: str | None


class _Area(Protocol):
    def somar(
        self,
        ativo_id: UUID,
        grupo: str,
        chave: str,
        dados: Mapping[str, int | str],
        *,
        fonte: str,
        coletado_em: date,
        outro_ativo_id: UUID | None = None,
    ) -> None: ...


class _ResultadoGuardado(Protocol):
    ativo_id: UUID
    chave: str
    fonte: str
    coletado_em: date
    contagens: Mapping[str, int | str]


class CasadorDaImportacao:
    """Casa a ponta de um achado do leitor durante a simulação (envio em partes, casador).

    O leitor põe primeiro, na ponta, o identificador que o ativo receberia como sugestão. Sem
    identificador, a ponta não tem o que sugerir e o nome não é comparado: o nome parecido só
    gera sugestão de identificador (decisão Q3), nunca dado. O nome parecido vai para a área
    do resultado, no grupo da sugestão, e só vira `sugestao_de_identificador` ao aplicar.

    Args:
        area: a área do resultado da importação; sem ela (ou sem a fonte e a data da coleta),
            o nome parecido só conta.
    """

    def __init__(
        self,
        sessao: Session,
        area: _Area | None = None,
        *,
        fonte: str | None = None,
        coletado_em: date | None = None,
        casador: Casador | None = None,
    ) -> None:
        self._sessao = sessao
        self._area = area
        self._fonte = fonte
        self._coletado_em = coletado_em
        self._casador = casador or Casador.carregar(sessao)

    def casar(self, ponta: _Ponta) -> Casamento:
        """Casa a ponta do achado (identificador, nome parecido) e guarda a sugestão na área.

        Returns:
            O casamento, com `.ativo_id` e `.como` para o envio em partes.
        """
        chaves = [ChaveTecnica(i.tipo, i.valor) for i in ponta.identificadores]
        nome = None
        if ponta.nome and chaves:
            nome = NomeDeSistema(texto=ponta.nome, sugere=chaves[0])
        try:
            c = self._casador.casar(self._sessao, chaves, nome)
        except RegraViolada:
            # Identificador fora do formato do tipo, ou nome que não é de sistema: nada a sugerir.
            return SEM_CORRESPONDENCIA
        if c.resultado is ResultadoDoCasamento.POR_NOME_PARECIDO and self._guarda():
            self._area.somar(
                c.ativo_id,
                GRUPO_DA_SUGESTAO,
                f"{c.sugestao.tipo}:{c.sugestao.valor.strip()}",
                {"nome": c.nome_na_varredura},
                fonte=self._fonte,
                coletado_em=self._coletado_em,
            )
        return c

    def _guarda(self) -> bool:
        return self._area is not None and self._fonte is not None and self._coletado_em is not None


def aplicar_sugestoes_de_identificador(
    sessao: Session,
    resultados: Sequence[_ResultadoGuardado],
    _autor: object = None,
    *,
    importacao_id: UUID | None = None,
) -> dict[str, int]:
    """Grava as sugestões de identificador guardadas na simulação (aplicador do grupo).

    Cada linha é casada de novo antes de gravar: entre a simulação e a aplicação, o ativo pode
    ter sido desativado, o identificador pode ter ido para outro ativo, ou outro nome pode ter
    ficado mais parecido. A que não dá mais nome parecido com o mesmo ativo, e a que não se lê
    (chave sem tipo, sem nome, fora do formato), conta como obsoleta e não grava.

    Args:
        _autor: quem aplica; a sugestão não tem autor (ninguém a deu ainda).
        importacao_id: a importação aplicada, guardada com a sugestão.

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
        resultado = sugerir_identificador(
            sessao, c, fonte=r.fonte, coletado_em=r.coletado_em, importacao_id=importacao_id
        )
        contagem[str(resultado)] += 1
    return dict(contagem)


#: A sugestão guardada na simulação que não vale mais na aplicação.
OBSOLETA = "obsoleta"


def _casar_de_novo(sessao: Session, casador: Casador, r: _ResultadoGuardado) -> Casamento | None:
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
