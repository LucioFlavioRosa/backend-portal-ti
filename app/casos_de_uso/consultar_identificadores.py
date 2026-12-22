"""Ler os identificadores técnicos (varreduras na plataforma, V1). Quem chama confere a bandeira."""

from __future__ import annotations

import csv
import io
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.banco.tabelas_ativos import Ativo, AtivoIdentificador, SugestaoDeIdentificador
from app.banco.tabelas_vocabulario import TipoDeIdentificador
from app.casos_de_uso.dados_da_sugestao import contar_dados_guardados
from app.dominio.casamento_da_varredura import (
    LIGACAO_ENTRE_FONTES,
    descarte_do_identificador,
    texto_da_sugestao,
)
from app.dominio.identificadores import TipoDeIdentificador as TipoDeIdentificadorDaRegra
from app.esquemas.identificadores import (
    IdentificadorSaida,
    LinhaDoMapaDeIdentificadores,
    OutroAtivo,
    SugestaoDeIdentificadorSaida,
    TipoDeIdentificadorSaida,
)


def ja_tem(sessao: Session, ativo_id: UUID, tipo: str, valor_normalizado: str) -> bool:
    """Diz se o ativo já tem este identificador técnico (repetido, duplicado, já gravado)."""
    return (
        sessao.scalar(
            select(AtivoIdentificador.id).where(
                AtivoIdentificador.ativo_id == ativo_id,
                AtivoIdentificador.tipo == tipo,
                AtivoIdentificador.valor_normalizado == valor_normalizado,
            )
        )
        is not None
    )


def outros_ativos(
    sessao: Session, ativo_id: UUID, tipo: str, valor_normalizado: str
) -> list[OutroAtivo]:
    return [
        OutroAtivo(id=i, nome=n)
        for i, n in sessao.execute(
            select(Ativo.id, Ativo.nome)
            .join(AtivoIdentificador, AtivoIdentificador.ativo_id == Ativo.id)
            .where(
                AtivoIdentificador.tipo == tipo,
                AtivoIdentificador.valor_normalizado == valor_normalizado,
                AtivoIdentificador.ativo_id != ativo_id,
            )
            .order_by(Ativo.nome, Ativo.id)
        )
    ]


def do_ativo(sessao: Session, ativo_id: UUID) -> list[IdentificadorSaida]:
    outro = aliased(AtivoIdentificador)
    linhas = sessao.execute(
        select(AtivoIdentificador, TipoDeIdentificador.rotulo)
        .join(TipoDeIdentificador, TipoDeIdentificador.codigo == AtivoIdentificador.tipo)
        .where(AtivoIdentificador.ativo_id == ativo_id)
        .order_by(TipoDeIdentificador.ordem, AtivoIdentificador.criado_em)
    ).all()
    compartilhados: dict[tuple[str, str], list[OutroAtivo]] = {}
    if linhas:
        chaves = {(i.tipo, i.valor_normalizado) for i, _ in linhas}
        for tipo, normalizado, aid, nome in sessao.execute(
            select(outro.tipo, outro.valor_normalizado, Ativo.id, Ativo.nome)
            .join(Ativo, Ativo.id == outro.ativo_id)
            .where(
                outro.ativo_id != ativo_id,
                outro.tipo.in_({t for t, _ in chaves}),
                outro.valor_normalizado.in_({v for _, v in chaves}),
            )
            .order_by(Ativo.nome, Ativo.id)
        ):
            if (tipo, normalizado) in chaves:
                compartilhados.setdefault((tipo, normalizado), []).append(
                    OutroAtivo(id=aid, nome=nome)
                )
    return [
        IdentificadorSaida(
            id=i.id,
            tipo=i.tipo,
            rotulo=rotulo,
            valor=i.valor,
            observacao=i.observacao,
            criado_em=i.criado_em,
            outros_ativos=compartilhados.get((i.tipo, i.valor_normalizado), []),
        )
        for i, rotulo in linhas
    ]


def tipos_do_dominio(sessao: Session) -> dict[str, TipoDeIdentificadorDaRegra]:
    """Os tipos de identificador com o formato, para a regra conferir (regex, exemplo, rótulo)."""
    return {
        t.codigo: TipoDeIdentificadorDaRegra(t.codigo, t.rotulo, t.formato, t.exemplo)
        for t in sessao.scalars(select(TipoDeIdentificador))
    }


def sugestoes_do_ativo(sessao: Session, ativo_id: UUID) -> list[SugestaoDeIdentificadorSaida]:
    """As sugestões de identificador (nome parecido, ligação entre fontes) que esperam decisão.

    A ligação entre fontes vem primeiro; depois o nome parecido, o mais parecido primeiro.
    Cada uma diz quantos dados da varredura estão guardados à espera dela (envio único).
    Quem chama confere a edição: só o superusuário e o Owner do ativo as veem.
    """
    linhas = sessao.execute(
        select(SugestaoDeIdentificador, TipoDeIdentificador.rotulo)
        .join(TipoDeIdentificador, TipoDeIdentificador.codigo == SugestaoDeIdentificador.tipo)
        .where(SugestaoDeIdentificador.ativo_id == ativo_id)
        .order_by(
            (SugestaoDeIdentificador.motivo == LIGACAO_ENTRE_FONTES).desc(),
            SugestaoDeIdentificador.semelhanca.desc().nulls_last(),
            SugestaoDeIdentificador.coletado_em.desc(),
            SugestaoDeIdentificador.id,
        )
    ).all()
    guardados = contar_dados_guardados(
        sessao, (descarte_do_identificador(s.tipo, s.valor) for s, _ in linhas)
    )
    return [
        SugestaoDeIdentificadorSaida(
            id=s.id,
            tipo=s.tipo,
            rotulo=rotulo,
            valor=s.valor,
            nome_na_varredura=s.nome_na_varredura,
            fonte=s.fonte,
            coletado_em=s.coletado_em,
            motivo=s.motivo,
            semelhanca=None if s.semelhanca is None else round(s.semelhanca, 2),
            texto=texto_da_sugestao(s.tipo, s.nome_na_varredura, s.fonte, s.ligacao),
            dados_guardados=guardados.get(descarte_do_identificador(s.tipo, s.valor), 0),
        )
        for s, rotulo in linhas
    ]


def tipos(sessao: Session) -> list[TipoDeIdentificadorSaida]:
    return [
        TipoDeIdentificadorSaida(codigo=t.codigo, rotulo=t.rotulo, exemplo=t.exemplo)
        for t in sessao.scalars(select(TipoDeIdentificador).order_by(TipoDeIdentificador.ordem))
    ]


def mapa(sessao: Session, tipo: str | None = None) -> list[LinhaDoMapaDeIdentificadores]:
    consulta = (
        select(
            Ativo.id, Ativo.codigo, Ativo.nome, AtivoIdentificador.tipo, AtivoIdentificador.valor
        )
        .select_from(AtivoIdentificador)
        .join(Ativo, Ativo.id == AtivoIdentificador.ativo_id)
        .order_by(AtivoIdentificador.tipo, AtivoIdentificador.valor_normalizado, Ativo.nome)
    )
    if tipo:
        consulta = consulta.where(AtivoIdentificador.tipo == tipo)
    return [
        LinhaDoMapaDeIdentificadores(ativo_id=i, codigo=c, nome=n, tipo=t, valor=v)
        for i, c, n, t, v in sessao.execute(consulta)
    ]


#: O Excel lê como fórmula a célula que começa com estes caracteres (injeção de CSV).
_INICIO_DE_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def _celula(valor: object) -> str:
    texto = str(valor)
    return f"'{texto}" if texto.startswith(_INICIO_DE_FORMULA) else texto


def mapa_em_csv(linhas: list[LinhaDoMapaDeIdentificadores]) -> bytes:
    """`;` e UTF-8 com BOM: abre direto no Excel em português. Fórmula sai como texto."""
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(["ativo_id", "codigo", "nome", "tipo", "valor"])
    for x in linhas:
        escritor.writerow([_celula(v) for v in (x.ativo_id, x.codigo, x.nome, x.tipo, x.valor)])
    return saida.getvalue().encode("utf-8-sig")
