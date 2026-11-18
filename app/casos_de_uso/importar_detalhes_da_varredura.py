"""Importar o CSV de detalhes da varredura (D1), separado do importador do V4.

Uma coleta por (ativo, fonte): a mais nova apaga a anterior inteira e insere, na mesma
transação; a mais antiga é ignorada; a mesma de novo é `igual` e não escreve nada. Uma
transação por ativo: o erro de um não impede os outros. O relatório sai sempre.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoEvento, DetalheDaVarredura
from app.dominio.detalhes_da_varredura import (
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
    """As linhas válidas, com os ativos resolvidos; as outras ficam com o motivo."""
    for x in linhas:
        try:
            x.lido = ler_linha(x.campos)
        except RegraViolada as erro:
            x.motivo = str(erro)
    lidas = [x for x in linhas if x.lido]
    ids = _por_codigo(sessao, {c for x in lidas for c in (x.lido.ativo, x.lido.outro) if c})
    validas: list[LinhaDeDetalhe] = []
    vistas: set[tuple] = set()
    for x in lidas:
        x.ativo_id = ids.get(x.lido.ativo.lower())
        if x.ativo_id is None:
            x.motivo = f"Ativo não encontrado pelo código: {x.lido.ativo}."
            continue
        if x.lido.outro:
            x.outro_id = ids.get(x.lido.outro.lower())
            if x.outro_id is None:
                x.motivo = f"A outra ponta não foi encontrada pelo código: {x.lido.outro}."
                continue
        chave = (x.ativo_id, x.lido.fonte, *x.lido.chave())
        if chave in vistas:
            # O banco guarda um objeto por nome na ligação; o repetido fica de fora (P68).
            x.motivo = "Objeto repetido na mesma ligação: fica a primeira linha."
            continue
        vistas.add(chave)
        validas.append(x)
    return validas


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


def _aplicar_ativo(
    sessao: Session, ativo_id: UUID, fonte: str, linhas: list[LinhaDeDetalhe]
) -> tuple[Resultado, str]:
    sessao.get(Ativo, ativo_id, with_for_update=True)
    gravados = list(
        sessao.scalars(
            select(DetalheDaVarredura).where(
                DetalheDaVarredura.ativo_id == ativo_id, DetalheDaVarredura.fonte == fonte
            )
        )
    )
    gravada_em = max((d.coletado_em for d in gravados), default=None)
    nova_em = linhas[0].lido.coletado_em
    novos = [_novo(x) for x in linhas]
    igual = sorted(map(_tupla, gravados), key=repr) == sorted(map(_tupla, novos), key=repr)
    resultado = decidir(gravada_em, nova_em, igual=igual)
    if resultado is Resultado.IGNORADO:
        return resultado, f"Já existe coleta mais nova ({gravada_em:%d/%m/%Y})."
    if resultado is Resultado.GRAVADO:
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
                texto=texto_do_evento(nova_em, contagens(x.lido.objeto for x in linhas), fonte),
            )
        )
        sessao.flush()
    return resultado, ""


def importar(sessao: Session, linhas: list[LinhaDeDetalhe], *, aplicar: bool) -> Relatorio:
    """Simulando, tudo é desfeito no fim. Quem chama faz o commit."""
    rodada = sessao.begin_nested()
    validas = _conferir(sessao, linhas)
    grupos: dict[tuple[UUID, str], list[LinhaDeDetalhe]] = defaultdict(list)
    for x in validas:
        grupos[(x.ativo_id, x.lido.fonte)].append(x)
    relatorio = Relatorio()
    for (ativo_id, fonte), doativo in grupos.items():
        codigo = doativo[0].lido.ativo
        datas = {x.lido.coletado_em for x in doativo}
        if len(datas) > 1:
            motivo = "Duas datas de coleta para o mesmo ativo e fonte: o ativo fica de fora."
            for x in doativo:
                x.motivo = motivo
            relatorio.ativos.append(
                ResultadoDoAtivo(codigo, fonte, None, Resultado.REJEITADO, motivo, len(doativo))
            )
            continue
        transacao = sessao.begin_nested()
        try:
            resultado, motivo = _aplicar_ativo(sessao, ativo_id, fonte, doativo)
            transacao.commit()
        except Exception as erro:  # noqa: BLE001 - um ativo com erro não para os outros
            transacao.rollback()
            resultado, motivo = Resultado.REJEITADO, f"Erro ao gravar o ativo: {erro}"
        relatorio.ativos.append(
            ResultadoDoAtivo(codigo, fonte, datas.pop(), resultado, motivo, len(doativo))
        )
    relatorio.rejeitadas = [x for x in linhas if x.motivo]
    if aplicar:
        rodada.commit()
    else:
        rodada.rollback()
    return relatorio


def _celula(valor: object) -> str:
    texto = "" if valor is None else str(valor)
    return f"'{texto}" if texto.startswith(("=", "+", "-", "@", "\t", "\r")) else texto


def relatorio_em_csv(r: Relatorio) -> bytes:
    """Uma linha por ativo, depois uma por linha rejeitada do arquivo."""
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(
        ["tipo", "linha", "ativo", "fonte", "coletado_em", "objetos", "resultado", "motivo"]
    )
    for a in r.ativos:
        escritor.writerow(
            [
                _celula(v)
                for v in (
                    "ativo",
                    "",
                    a.ativo,
                    a.fonte,
                    a.coletado_em or "",
                    a.objetos,
                    a.resultado,
                    a.motivo,
                )
            ]
        )
    for x in r.rejeitadas:
        c = x.campos
        escritor.writerow(
            [
                _celula(v)
                for v in (
                    "linha",
                    x.numero,
                    c.get("ativo", ""),
                    c.get("fonte", ""),
                    c.get("coletado_em", ""),
                    "",
                    Resultado.REJEITADO,
                    x.motivo,
                )
            ]
        )
    return saida.getvalue().encode("utf-8-sig")
