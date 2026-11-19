"""Importar o CSV de sugestões da varredura (varreduras na plataforma, V4).

Cada linha passa pelas mesmas regras da API e pelo V2/V3: nunca grava `declarada`, nunca
sobrescreve gente, respeita o descartado e deixa a coleta mais nova valer. Uma transação por
ativo: o erro de um não impede os outros. Rodar o mesmo arquivo de novo não escreve nada.
O relatório sai sempre, simulando ou aplicando; a evidência não volta nele.
"""

from __future__ import annotations

import csv
import io
import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoEvento,
    AtivoIdentificador,
    SugestaoEmConflito,
    Tecnologia,
)
from app.banco.tabelas_vocabulario import TipoDeIdentificador as TipoNoBanco
from app.casos_de_uso import medir_uso
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.dominio.dependencias import conferir_ligacao
from app.dominio.erros import Conflito, NaoEncontrado, RegraViolada
from app.dominio.identificadores import TipoDeIdentificador, conferir, normalizar, rotulo_curto
from app.dominio.importacao_da_varredura import (
    data_da_coleta,
    ligacao_da_linha,
    motivo_da_evidencia,
    uso_da_linha,
)
from app.dominio.varredura import FONTES, Resultado, Sugestao, rotulo_da_fonte

COLUNAS = ("ativo", "alvo", "valor", "fonte", "coletado_em", "evidencia")
REJEITADA = "rejeitada"
COMPARTILHADO = "O identificador aponta para mais de um ativo: informe o código."
SEM_TECNOLOGIA = "A tecnologia não está no catálogo: cadastre no catálogo primeiro."
_log = logging.getLogger(__name__)


class ArquivoInvalido(ValueError):
    """O arquivo inteiro não serve (cabeçalho): nada é lido."""


@dataclass
class Linha:
    numero: int
    campos: dict[str, str]
    ativo_id: UUID | None = None
    resultado: str = ""
    motivo: str = ""


@dataclass
class Relatorio:
    linhas: list[Linha] = field(default_factory=list)

    def contagem(self) -> dict[str, int]:
        total: dict[str, int] = defaultdict(int)
        for x in self.linhas:
            total[x.resultado] += 1
        return dict(total)


def ler_csv(conteudo: bytes) -> list[Linha]:
    texto = conteudo.decode("utf-8-sig")
    leitor = csv.DictReader(io.StringIO(texto), delimiter=";")
    if leitor.fieldnames is None or set(COLUNAS) - {c.strip() for c in leitor.fieldnames}:
        raise ArquivoInvalido(f"O cabeçalho precisa ter as colunas: {';'.join(COLUNAS)}.")
    return [
        Linha(
            numero=n,
            campos={k.strip(): (v or "").strip() for k, v in r.items() if k is not None},
        )
        for n, r in enumerate(leitor, start=2)
    ]


# -- de qual ativo é a linha -----------------------------------------------------------------


def _uuid(texto: str) -> UUID | None:
    try:
        return UUID(texto)
    except ValueError:
        return None


def _tipos(sessao: Session) -> dict[str, TipoDeIdentificador]:
    return {
        t.codigo: TipoDeIdentificador(t.codigo, t.rotulo, t.formato, t.exemplo)
        for t in sessao.scalars(select(TipoNoBanco))
    }


def _por_codigo(sessao: Session, codigo: str) -> UUID | None:
    return sessao.scalar(select(Ativo.id).where(func.upper(Ativo.codigo) == codigo.upper()))


def resolver_ativo(
    sessao: Session,
    ref: str,
    tipos: dict[str, TipoDeIdentificador],
    do_arquivo: dict[tuple[str, str], set[UUID]] | None = None,
) -> UUID:
    """O código, o id ou um identificador técnico `tipo:valor` que aponte para um ativo só."""
    ref = (ref or "").strip()
    if not ref:
        raise RegraViolada("Informe o ativo: código, id ou tipo:valor de um identificador.")
    if (i := _uuid(ref)) is not None:
        if sessao.get(Ativo, i) is None:
            raise NaoEncontrado("Ativo não encontrado.")
        return i
    tipo, _, valor = ref.partition(":")
    if valor and tipo in tipos:
        ids = set(
            sessao.scalars(
                select(AtivoIdentificador.ativo_id).where(
                    AtivoIdentificador.tipo == tipo,
                    AtivoIdentificador.valor_normalizado == normalizar(valor),
                )
            )
        ) | (do_arquivo or {}).get((tipo, normalizar(valor)), set())
        if len(ids) > 1:
            raise RegraViolada(COMPARTILHADO)
        if not ids:
            raise NaoEncontrado("Nenhum ativo tem este identificador técnico.")
        return next(iter(ids))
    if (i := _por_codigo(sessao, ref)) is None:
        raise NaoEncontrado("Ativo não encontrado pelo código.")
    return i


# -- cada alvo -------------------------------------------------------------------------------


def _sugestao(campos: dict[str, str], em: date) -> Sugestao:
    return Sugestao(
        valor=campos["valor"],
        fonte=campos["fonte"],
        em=em,
        evidencia=campos.get("evidencia") or None,
    )


def _conflito(sessao: Session, ativo_id: UUID, alvo: str) -> tuple | None:
    c = sessao.get(SugestaoEmConflito, (ativo_id, alvo))
    return (c.valor, c.fonte, c.coletado_em) if c else None


def _dependencia(sessao: Session, a: Ativo, valor: str) -> sv.DependenciaSugerida:
    lig = ligacao_da_linha(valor)
    outro = None
    if lig.outro is not None:
        outro = _por_codigo(sessao, lig.outro) or _uuid(lig.outro)
        if outro is None or sessao.get(Ativo, outro) is None:
            raise NaoEncontrado(f"O ativo `{lig.outro}` da dependência não existe.")
        if outro == a.id:
            raise RegraViolada("A dependência precisa ligar dois ativos diferentes.")
    externo = lig.externo
    if externo is not None or lig.tipo == "dados" and lig.sentido == "envia":
        origem, destino = a.id, outro
    else:
        # `dados` recebe e `infra`: quem vem de lá é o outro (o provedor, em infra).
        origem, destino = outro, a.id
    sentido_externo = lig.sentido if externo is not None and lig.tipo == "dados" else None
    conferir_ligacao(
        str(a.id),
        tipo=lig.tipo,
        origem=str(origem),
        destino=str(destino) if destino else None,
        destino_externo=externo,
        grau=None,
        fluxo=lig.fluxo,
        situacao="ativa",
        sentido_externo=sentido_externo,
    )
    return sv.DependenciaSugerida(
        tipo=lig.tipo,
        origem_id=origem,
        destino_id=destino,
        destino_externo=externo,
        sentido_externo=sentido_externo,
        fluxo=lig.fluxo,
    )


def _identificador(
    sessao: Session, a: Ativo, valor: str, evidencia: str | None, tipos: dict
) -> Resultado:
    codigo, _, bruto = valor.partition(":")
    tipo = tipos.get(codigo)
    if tipo is None or not bruto:
        raise RegraViolada("Informe o identificador como tipo:valor, com um tipo da lista.")
    limpo = conferir(tipo, bruto, evidencia)
    normalizado = normalizar(limpo)
    ja = sessao.scalar(
        select(AtivoIdentificador.id).where(
            AtivoIdentificador.ativo_id == a.id,
            AtivoIdentificador.tipo == tipo.codigo,
            AtivoIdentificador.valor_normalizado == normalizado,
        )
    )
    if ja is not None:
        return Resultado.IGUAL
    sessao.add(
        AtivoIdentificador(
            ativo_id=a.id,
            tipo=tipo.codigo,
            valor=limpo,
            valor_normalizado=normalizado,
            observacao=evidencia if tipo.codigo == "outro" else None,
        )
    )
    # Como pela tela: o histórico diz a ferramenta, nunca o valor.
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="identificador",
            texto=f"Identificador técnico adicionado ({rotulo_curto(tipo)})",
        )
    )
    sessao.flush()
    return Resultado.SUGERIDA


def aplicar_linha(sessao: Session, a: Ativo, linha: Linha, tipos: dict) -> tuple[Resultado, bool]:
    """O resultado, e se a linha abriu (ou mudou) uma divergência nesta rodada."""
    c = linha.campos
    em = data_da_coleta(c["coletado_em"])
    s = _sugestao(c, em)
    alvo = c["alvo"]
    if alvo.startswith("resposta:"):
        pergunta = alvo.removeprefix("resposta:")
        antes = _conflito(sessao, a.id, alvo)
        r = sv.sugerir_resposta(sessao, a, pergunta, c["valor"], s)
        return r, r is Resultado.DIVERGENCIA and _conflito(sessao, a.id, alvo) != antes
    if alvo == "hospedagem":
        antes = _conflito(sessao, a.id, sv.ALVO_HOSPEDAGEM)
        r = sv.sugerir_hospedagem(sessao, a, c["valor"].split("|"), s)
        mudou = _conflito(sessao, a.id, sv.ALVO_HOSPEDAGEM) != antes
        return r, r is Resultado.DIVERGENCIA and mudou
    if alvo == "tecnologia":
        t = sessao.scalar(
            select(Tecnologia).where(Tecnologia.chave_normalizada == c["valor"].strip().lower())
        )
        if t is None or not t.ativa:
            raise RegraViolada(SEM_TECNOLOGIA)
        return sv.sugerir_tecnologia(sessao, a, t, s), False
    if alvo == "dependencia":
        return sv.sugerir_dependencia(sessao, a, _dependencia(sessao, a, c["valor"]), s), False
    if alvo == "uso":
        m = uso_da_linha(c["valor"], c["fonte"], em)
        return medir_uso.registrar_da_varredura(sessao, a, m), False
    if alvo == "identificador":
        return _identificador(sessao, a, c["valor"], s.evidencia, tipos), False
    raise RegraViolada(
        "Alvo desconhecido: use resposta:<pergunta>, hospedagem, tecnologia, dependencia, "
        "uso ou identificador."
    )


def _conferir_campos(c: dict[str, str]) -> None:
    if c.get("fonte") not in FONTES:
        raise RegraViolada("A fonte é entra, azure, databricks ou illumio.")
    if not c.get("alvo"):
        raise RegraViolada("Informe o alvo.")
    if not c.get("valor"):
        raise RegraViolada("Informe o valor.")
    data_da_coleta(c.get("coletado_em", ""))
    if motivo := motivo_da_evidencia(c.get("evidencia")):
        raise RegraViolada(motivo)


def _evento(sessao: Session, a: Ativo, linhas: Iterable[tuple[Linha, bool]]) -> None:
    """Um por ativo e por rodada (fonte e data). Só quando algo novo entrou."""
    por_rodada: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    for x, divergencia_nova in linhas:
        chave = (x.campos["fonte"], x.campos["coletado_em"])
        if x.resultado in (Resultado.SUGERIDA, Resultado.SUBSTITUIU):
            por_rodada[chave][0] += 1
        if divergencia_nova:
            por_rodada[chave][1] += 1
    for (fonte, quando), (sugestoes, divergencias) in sorted(por_rodada.items()):
        if sugestoes or divergencias:
            sv.registrar_evento_da_rodada(
                sessao,
                a,
                rotulo_da_fonte(fonte),
                date.fromisoformat(quando),
                sugestoes,
                divergencias,
            )


def importar(sessao: Session, linhas: list[Linha], *, aplicar: bool) -> Relatorio:
    """Simulando, tudo é desfeito no fim; o relatório diz o que aconteceria. Quem chama faz o
    commit: aqui, a rodada inteira é um savepoint, e cada ativo outro dentro dele."""
    tipos = _tipos(sessao)
    rodada = sessao.begin_nested()
    # O identificador que o próprio arquivo cria já aponta o ativo nesta rodada: sem isto, a
    # linha que o usa só entraria na segunda, e o arquivo não seria idempotente.
    do_arquivo = _identificadores_do_arquivo(sessao, linhas, tipos)
    por_ativo: dict[UUID, list[Linha]] = defaultdict(list)
    for x in linhas:
        try:
            _conferir_campos(x.campos)
            x.ativo_id = resolver_ativo(sessao, x.campos.get("ativo", ""), tipos, do_arquivo)
        except (RegraViolada, NaoEncontrado) as erro:
            x.resultado, x.motivo = REJEITADA, str(erro)
            continue
        por_ativo[x.ativo_id].append(x)

    for ativo_id, doativo in por_ativo.items():
        transacao = sessao.begin_nested()
        try:
            a = sessao.get(Ativo, ativo_id, with_for_update=True)
            feitas: list[tuple[Linha, bool]] = []
            for x in doativo:
                ponto = sessao.begin_nested()
                try:
                    resultado, divergencia_nova = aplicar_linha(sessao, a, x, tipos)
                    ponto.commit()
                    x.resultado = str(resultado)
                    feitas.append((x, divergencia_nova))
                except (RegraViolada, NaoEncontrado, Conflito) as erro:
                    ponto.rollback()
                    x.resultado, x.motivo = REJEITADA, str(erro)
            _evento(sessao, a, feitas)
            sessao.flush()
            transacao.commit()
        except Exception:  # noqa: BLE001 - um ativo com erro não para os outros
            transacao.rollback()
            # Frase fixa: a exceção pode trazer SQL e parâmetros, e o relatório vai para a tela
            # e para o histórico. O diagnóstico fica no log.
            _log.exception("Falha ao aplicar as sugestões de um ativo")
            for x in doativo:
                x.resultado = REJEITADA
                x.motivo = "Erro ao aplicar no ativo; o detalhe está no log."
    if aplicar:
        rodada.commit()
    else:
        rodada.rollback()
    return Relatorio(linhas)


def _identificadores_do_arquivo(
    sessao: Session, linhas: list[Linha], tipos: dict[str, TipoDeIdentificador]
) -> dict[tuple[str, str], set[UUID]]:
    """(tipo, valor normalizado) → ativos, das linhas `identificador` válidas do arquivo."""
    achados: dict[tuple[str, str], set[UUID]] = defaultdict(set)
    for x in linhas:
        c = x.campos
        if c.get("alvo") != "identificador":
            continue
        codigo, _, bruto = c.get("valor", "").partition(":")
        tipo = tipos.get(codigo)
        try:
            _conferir_campos(c)
            if tipo is None or not bruto:
                continue
            limpo = conferir(tipo, bruto, c.get("evidencia") or None)
            ativo_id = resolver_ativo(sessao, c.get("ativo", ""), tipos)
        except (RegraViolada, NaoEncontrado):
            continue
        achados[(tipo.codigo, normalizar(limpo))].add(ativo_id)
    return achados


def _celula(valor: object) -> str:
    texto = str(valor)
    return f"'{texto}" if texto.startswith(("=", "+", "-", "@", "\t", "\r")) else texto


def relatorio_em_csv(r: Relatorio) -> bytes:
    """Uma linha por linha de entrada. Sem a evidência: a recusada pode trazer o que não deve."""
    saida = io.StringIO()
    escritor = csv.writer(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(
        ["linha", "ativo", "alvo", "valor", "fonte", "coletado_em", "resultado", "motivo"]
    )
    for x in r.linhas:
        c = x.campos
        escritor.writerow(
            [
                _celula(v)
                for v in (
                    x.numero,
                    c.get("ativo", ""),
                    c.get("alvo", ""),
                    c.get("valor", ""),
                    c.get("fonte", ""),
                    c.get("coletado_em", ""),
                    x.resultado,
                    x.motivo,
                )
            ]
        )
    return saida.getvalue().encode("utf-8-sig")
