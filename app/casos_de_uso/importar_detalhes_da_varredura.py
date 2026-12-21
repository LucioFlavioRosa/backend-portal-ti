"""Importar o CSV de detalhes da varredura (D1), separado do importador do V4.

Uma coleta por (ativo, fonte): a mais nova apaga a anterior inteira e insere, na mesma
transação; a mais antiga é ignorada; a mesma de novo é `igual` e não escreve nada. Uma
transação por ativo: o erro de um não impede os outros. O relatório sai sempre.
"""

from __future__ import annotations

import csv
import io
import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoEvento, DetalheDaVarredura
from app.dominio.detalhes_da_varredura import (
    FONTES,
    MAX_LINHAS,
    ObjetoLido,
    Resultado,
    contagens,
    decidir,
    ler_linha,
    texto_do_evento,
)
from app.dominio.erros import RegraViolada

COLUNAS = (
    "ativo",
    "outro",
    "ligacao",
    "objeto",
    "schema",
    "nome",
    "ambiente",
    "atualizado_ou_executado_em",
    "execucoes_90d",
    "ultimo_resultado",
    "acessos_90d",
    "pessoas_90d",
    "servicos_90d",
    "detalhe",
    "fonte",
    "coletado_em",
)
TIPO_DO_EVENTO = "detalhes_da_varredura"
_log = logging.getLogger(__name__)
_CAMPOS_COMPARADOS = (
    "outro_id",
    "ligacao",
    "objeto",
    "schema_pai",
    "nome",
    "ambiente",
    "atualizado_ou_executado_em",
    "execucoes_90d",
    "ultimo_resultado",
    "acessos_90d",
    "pessoas_90d",
    "servicos_90d",
    "detalhe",
    "coletado_em",
    "sentido",
)


class ArquivoInvalido(ValueError):
    """O arquivo inteiro não serve (cabeçalho, tamanho): nada é lido."""


@dataclass
class LinhaDeDetalhe:
    numero: int
    campos: dict[str, str]
    lido: ObjetoLido | None = None
    ativo_id: UUID | None = None
    outro_id: UUID | None = None
    #: O código do ativo, só quando bate com um ativo do banco: é o que o relatório pode repetir.
    codigo: str | None = None
    motivo: str = ""


@dataclass
class ResultadoDoAtivo:
    ativo: str
    fonte: str
    coletado_em: date | None
    resultado: str
    motivo: str = ""
    objetos: int = 0


@dataclass
class Relatorio:
    ativos: list[ResultadoDoAtivo] = field(default_factory=list)
    rejeitadas: list[LinhaDeDetalhe] = field(default_factory=list)


def ler_csv(conteudo: bytes) -> list[LinhaDeDetalhe]:
    texto = conteudo.decode("utf-8-sig")
    leitor = csv.DictReader(io.StringIO(texto), delimiter=";")
    if leitor.fieldnames is None or set(COLUNAS) - {c.strip() for c in leitor.fieldnames}:
        raise ArquivoInvalido(f"O cabeçalho precisa ter as colunas: {';'.join(COLUNAS)}.")
    linhas = []
    for n, r in enumerate(leitor, start=2):
        if len(linhas) >= MAX_LINHAS:
            raise ArquivoInvalido(f"O arquivo passa de {MAX_LINHAS} linhas.")
        linhas.append(
            LinhaDeDetalhe(
                numero=n,
                campos={k.strip(): (v or "").strip() for k, v in r.items() if k is not None},
            )
        )
    return linhas


def _por_codigo(sessao: Session, codigos: set[str]) -> dict[str, UUID]:
    if not codigos:
        return {}
    return {
        c.lower(): i
        for c, i in sessao.execute(
            select(Ativo.codigo, Ativo.id).where(
                func.lower(Ativo.codigo).in_([c.lower() for c in codigos])
            )
        )
    }


def _conferir(sessao: Session, linhas: list[LinhaDeDetalhe]) -> list[LinhaDeDetalhe]:
    """As linhas válidas, com os ativos resolvidos; as outras ficam com o motivo.

    Os motivos não repetem o que a linha trouxe: um e-mail digitado no lugar do código não volta
    no relatório.
    """
    for x in linhas:
        try:
            x.lido = ler_linha(x.campos)
        except RegraViolada as erro:
            x.motivo = str(erro)
    lidas = [x for x in linhas if x.lido]
    brutos = {x.campos.get("ativo", "").strip() for x in linhas} - {""}
    ids = _por_codigo(
        sessao, brutos | {c for x in lidas for c in (x.lido.ativo, x.lido.outro) if c}
    )
    for x in linhas:
        if x.campos.get("ativo", "").strip().lower() in ids:
            x.codigo = x.campos["ativo"].strip().lower()
    validas: list[LinhaDeDetalhe] = []
    for x in lidas:
        x.ativo_id = ids.get(x.lido.ativo.lower())
        if x.ativo_id is None:
            x.motivo = "Ativo não encontrado pelo código."
            continue
        if x.lido.outro:
            x.outro_id = ids.get(x.lido.outro.lower())
            if x.outro_id is None:
                x.motivo = "A outra ponta não foi encontrada pelo código."
                continue
        validas.append(x)
    return validas


def _sem_repetidos(linhas: list[LinhaDeDetalhe]) -> list[LinhaDeDetalhe]:
    """O banco guarda um objeto por nome na ligação; o repetido fica de fora (P68)."""
    vistas: set[tuple] = set()
    unicas = []
    for x in linhas:
        if x.lido.chave() in vistas:
            x.motivo = "Objeto repetido na mesma ligação: fica a primeira linha."
            continue
        vistas.add(x.lido.chave())
        unicas.append(x)
    return unicas


def _tupla(registro: object) -> tuple:
    return tuple(getattr(registro, c) for c in _CAMPOS_COMPARADOS)


def _novo(x: LinhaDeDetalhe) -> DetalheDaVarredura:
    o = x.lido
    return DetalheDaVarredura(
        ativo_id=x.ativo_id,
        outro_id=x.outro_id,
        fonte=o.fonte,
        coletado_em=o.coletado_em,
        ligacao=o.ligacao,
        objeto=o.objeto,
        schema_pai=o.schema_pai,
        nome=o.nome,
        ambiente=o.ambiente,
        atualizado_ou_executado_em=o.atualizado_ou_executado_em,
        execucoes_90d=o.execucoes_90d,
        ultimo_resultado=o.ultimo_resultado,
        acessos_90d=o.acessos_90d,
        pessoas_90d=o.pessoas_90d,
        servicos_90d=o.servicos_90d,
        detalhe=o.detalhe,
    )


def gravar_coleta(
    sessao: Session,
    ativo_id: UUID,
    fonte: str,
    nova_em: date,
    novos: list[DetalheDaVarredura],
    *,
    gravar: bool,
) -> tuple[Resultado, str]:
    """Troca a coleta de detalhes do ativo pela nova (substituir, gravar, fotografia).

    A coleta mais nova apaga a anterior inteira de (ativo, fonte) e insere, com um evento; a mais
    antiga é ignorada; a mesma de novo é `igual` e não escreve nada. Simulando (`gravar=False`),
    só lê e compara: nada de trava, DELETE, INSERT nem evento.

    Args:
        nova_em: a data da coleta dos objetos novos.
        novos: os objetos, ainda fora da sessão, todos de `ativo_id` e `fonte`.
    Returns:
        O resultado e, quando ignorada, o motivo.
    """
    if gravar:
        sessao.get(Ativo, ativo_id, with_for_update=True)
    gravados = list(
        sessao.scalars(
            select(DetalheDaVarredura).where(
                DetalheDaVarredura.ativo_id == ativo_id, DetalheDaVarredura.fonte == fonte
            )
        )
    )
    gravada_em = max((d.coletado_em for d in gravados), default=None)
    igual = sorted(map(_tupla, gravados), key=repr) == sorted(map(_tupla, novos), key=repr)
    resultado = decidir(gravada_em, nova_em, igual=igual)
    if resultado is Resultado.IGNORADO:
        return resultado, f"Já existe coleta mais nova ({gravada_em:%d/%m/%Y})."
    if resultado is Resultado.GRAVADO and gravar:
        # A fotografia é uma só: a coleta anterior sai inteira antes de a nova entrar.
        sessao.execute(
            delete(DetalheDaVarredura).where(
                DetalheDaVarredura.ativo_id == ativo_id, DetalheDaVarredura.fonte == fonte
            )
        )
        sessao.add_all(novos)
        sessao.add(
            AtivoEvento(
                ativo_id=ativo_id,
                tipo=TIPO_DO_EVENTO,
                texto=texto_do_evento(
                    nova_em, contagens((d.objeto for d in novos), fonte), fonte
                ),
            )
        )
        sessao.flush()
    return resultado, ""


def _aplicar_ativo(
    sessao: Session, ativo_id: UUID, fonte: str, linhas: list[LinhaDeDetalhe], *, gravar: bool
) -> tuple[Resultado, str]:
    nova_em = linhas[0].lido.coletado_em
    return gravar_coleta(
        sessao, ativo_id, fonte, nova_em, [_novo(x) for x in linhas], gravar=gravar
    )


def importar(
    sessao: Session,
    linhas: list[LinhaDeDetalhe],
    *,
    aplicar: bool,
    confirmar: Callable[[], None] | None = None,
) -> Relatorio:
    """Aplicando, cada ativo é uma transação: `confirmar` (o commit do comando) roda depois de
    cada um, e uma queda no meio não leva os que já entraram. Simulando, nada é escrito.
    """
    validas = _conferir(sessao, linhas)
    grupos: dict[tuple[UUID, str], list[LinhaDeDetalhe]] = defaultdict(list)
    for x in validas:
        grupos[(x.ativo_id, x.lido.fonte)].append(x)
    relatorio = Relatorio()
    for (ativo_id, fonte), doativo in grupos.items():
        codigo = doativo[0].lido.ativo
        # As datas antes de tirar os repetidos: um repetido com outra data também conta.
        datas = {x.lido.coletado_em for x in doativo}
        if len(datas) > 1:
            motivo = "Duas datas de coleta para o mesmo ativo e fonte: o ativo fica de fora."
            for x in doativo:
                x.motivo = motivo
            relatorio.ativos.append(
                ResultadoDoAtivo(codigo, fonte, None, Resultado.REJEITADO, motivo, len(doativo))
            )
            continue
        unicas = _sem_repetidos(doativo)
        transacao = sessao.begin_nested()
        try:
            resultado, motivo = _aplicar_ativo(sessao, ativo_id, fonte, unicas, gravar=aplicar)
            transacao.commit()
            if aplicar and confirmar is not None:
                confirmar()
        except Exception:  # noqa: BLE001 - um ativo com erro não para os outros
            transacao.rollback()
            _log.exception("Falha ao gravar os detalhes de um ativo")
            resultado, motivo = (
                Resultado.REJEITADO,
                "Erro ao gravar o ativo; o detalhe está no log.",
            )
        relatorio.ativos.append(
            ResultadoDoAtivo(codigo, fonte, datas.pop(), resultado, motivo, len(unicas))
        )
    # O ativo que existe mas teve todas as linhas recusadas também ganha a sua linha.
    com_resultado = {a.ativo.lower() for a in relatorio.ativos}
    for x in linhas:
        if x.codigo and x.codigo not in com_resultado:
            com_resultado.add(x.codigo)
            fonte = x.campos.get("fonte", "") if x.campos.get("fonte") in FONTES else ""
            relatorio.ativos.append(
                ResultadoDoAtivo(
                    x.codigo,
                    fonte,
                    None,
                    Resultado.REJEITADO,
                    "Todas as linhas do ativo foram rejeitadas.",
                )
            )
    relatorio.rejeitadas = [x for x in linhas if x.motivo]
    return relatorio


def _celula(valor: object) -> str:
    texto = "" if valor is None else str(valor)
    return f"'{texto}" if texto.startswith(("=", "+", "-", "@", "\t", "\r")) else texto


CABECALHO_DO_RELATORIO = (
    "tipo",
    "linha",
    "ativo",
    "fonte",
    "coletado_em",
    "objetos",
    "resultado",
    "motivo",
)


def _escrever(linhas: list[tuple]) -> bytes:
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(CABECALHO_DO_RELATORIO)
    for linha in linhas:
        escritor.writerow([_celula(v) for v in linha])
    return saida.getvalue().encode("utf-8-sig")


def relatorio_em_csv(r: Relatorio) -> bytes:
    """Uma linha por ativo, depois uma por linha rejeitada. Da linha rejeitada sai só o que foi
    conferido: o número, e o ativo e a coleta quando passaram pela validação."""
    linhas: list[tuple] = [
        ("ativo", "", a.ativo, a.fonte, a.coletado_em or "", a.objetos, a.resultado, a.motivo)
        for a in r.ativos
    ]
    for x in r.rejeitadas:
        conferida = x.lido if x.ativo_id else None
        linhas.append(
            (
                "linha",
                x.numero,
                x.codigo or "",
                conferida.fonte if conferida else "",
                conferida.coletado_em if conferida else "",
                "",
                Resultado.REJEITADO,
                x.motivo,
            )
        )
    return _escrever(linhas)


def relatorio_do_arquivo_recusado(motivo: str) -> bytes:
    """O arquivo inteiro não serve (cabeçalho, tamanho): o relatório diz por quê."""
    return _escrever([("arquivo", "", "", "", "", "", Resultado.REJEITADO, motivo)])
