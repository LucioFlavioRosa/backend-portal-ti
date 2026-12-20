"""Importar a varredura pela tela (U1): subir, simular e aplicar.

A tela não tem regra própria: o arquivo vai para o importador de sugestões (V4) ou para o de
detalhes (D1), os mesmos dos comandos. Aqui se decide o tipo pelo cabeçalho, se guarda o
histórico e se garante que só se aplica o arquivo que foi simulado, uma vez.
"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter, defaultdict
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session, aliased

from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import ImportacaoDaVarredura
from app.casos_de_uso import importar_detalhes_da_varredura as detalhes
from app.casos_de_uso import importar_varredura as sugestoes
from app.dominio import arquivo_da_varredura as regra
from app.dominio.erros import NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.esquemas.importacao_da_varredura import (
    ImportacaoResumo,
    ImportacaoSaida,
    ItemDoRelatorio,
    ResumoDaRodada,
)

#: Linhas lidas, o resumo e o relatório em CSV.
Rodada = tuple[int, ResumoDaRodada, bytes]

#: A tela mostra até estes itens; o relatório em CSV traz todos.
ITENS_NA_TELA = 2000
#: Um arquivo aplicado por vez: dois ao mesmo tempo disputariam as mesmas fichas.
_TRAVA = "select pg_advisory_xact_lock(hashtext('importacao_da_varredura'))"


def _data(texto: str | None) -> date | None:
    try:
        return date.fromisoformat((texto or "").strip())
    except ValueError:
        return None


# -- rodar cada importador e resumir ---------------------------------------------------------


def _rodar_sugestoes(sessao: Session, texto: str, aplicar: bool) -> Rodada:
    try:
        linhas = sugestoes.ler_csv(texto.encode("utf-8"))
    except sugestoes.ArquivoInvalido as erro:
        raise RegraViolada(str(erro)) from erro
    relatorio = sugestoes.importar(sessao, linhas, aplicar=aplicar)
    por_alvo: dict[str, Counter] = defaultdict(Counter)
    for x in relatorio.linhas:
        por_alvo[x.campos.get("alvo", "") or "(sem alvo)"][x.resultado] += 1
    itens = [
        ItemDoRelatorio(
            tipo="linha",
            linha=x.numero,
            ativo=x.campos.get("ativo", "")[:200],
            alvo=x.campos.get("alvo", "")[:100],
            valor=x.campos.get("valor", "")[:200],
            fonte=x.campos.get("fonte", "")[:40],
            coletado_em=_data(x.campos.get("coletado_em")),
            resultado=x.resultado,
            motivo=x.motivo,
        )
        for x in relatorio.linhas
    ]
    resumo = ResumoDaRodada(
        por_resultado=dict(relatorio.contagem()),
        por_alvo={a: dict(c) for a, c in sorted(por_alvo.items())},
        ativos=len(
            {x.ativo_id for x in relatorio.linhas if x.resultado != sugestoes.REJEITADA} - {None}
        ),
        linhas_rejeitadas=sum(1 for x in relatorio.linhas if x.resultado == sugestoes.REJEITADA),
        itens=itens[:ITENS_NA_TELA],
        total_de_itens=len(itens),
    )
    return len(linhas), resumo, sugestoes.relatorio_em_csv(relatorio)


def _rodar_detalhes(sessao: Session, texto: str, aplicar: bool) -> Rodada:
    try:
        linhas = detalhes.ler_csv(texto.encode("utf-8"))
    except detalhes.ArquivoInvalido as erro:
        raise RegraViolada(str(erro)) from erro
    # Na tela, a aplicação é uma transação só (a do pedido); cada ativo segue num savepoint.
    relatorio = detalhes.importar(sessao, linhas, aplicar=aplicar)
    itens = [
        ItemDoRelatorio(
            tipo="ativo",
            ativo=a.ativo,
            fonte=a.fonte,
            coletado_em=a.coletado_em,
            objetos=a.objetos,
            resultado=str(a.resultado),
            motivo=a.motivo,
        )
        for a in relatorio.ativos
    ] + [
        ItemDoRelatorio(
            tipo="linha",
            linha=x.numero,
            ativo=x.codigo or "",
            resultado="rejeitado",
            motivo=x.motivo,
        )
        for x in relatorio.rejeitadas
    ]
    rejeitado = "rejeitado"
    resumo = ResumoDaRodada(
        por_resultado=dict(Counter(str(a.resultado) for a in relatorio.ativos)),
        ativos=len(relatorio.ativos),
        linhas_rejeitadas=len(relatorio.rejeitadas),
        objetos=sum(a.objetos for a in relatorio.ativos if str(a.resultado) != rejeitado),
        itens=itens[:ITENS_NA_TELA],
        total_de_itens=len(itens),
    )
    return len(linhas), resumo, detalhes.relatorio_em_csv(relatorio)


def _rodar(sessao: Session, tipo: str, texto: str, aplicar: bool) -> Rodada:
    try:
        if tipo == regra.SUGESTOES:
            return _rodar_sugestoes(sessao, texto, aplicar)
        return _rodar_detalhes(sessao, texto, aplicar)
    except csv.Error as erro:
        # Célula grande demais ou aspas sem fechar: é o arquivo, não o portal (422, não 500).
        raise RegraViolada(regra.CSV_ILEGIVEL) from erro


def _ler(conteudo: bytes) -> tuple[str, str, str]:
    regra.conferir_tamanho(len(conteudo))
    texto = regra.decodificar(conteudo)
    return texto, regra.tipo_do_arquivo(texto), hashlib.sha256(conteudo).hexdigest()


# -- o que a tela chama ----------------------------------------------------------------------


def simular(
    sessao: Session, nome: str | None, conteudo: bytes, usuario: UsuarioAtual
) -> ImportacaoSaida:
    """Roda o importador sem gravar nada nas fichas e guarda o relatório no histórico."""
    texto, tipo, sha256 = _ler(conteudo)
    linhas, resumo, csv_do_relatorio = _rodar(sessao, tipo, texto, aplicar=False)
    resumo_em_json = resumo.model_dump(mode="json")
    registro = guardar_simulacao(
        sessao, tipo, nome, conteudo, linhas, resumo_em_json, csv_do_relatorio, usuario
    )
    return ler(sessao, registro.id)


def aplicar(sessao: Session, id: UUID, conteudo: bytes, usuario: UsuarioAtual) -> ImportacaoSaida:
    """Aplica o mesmo arquivo que foi simulado. O resultado pode diferir da simulação se o
    portal mudou entre uma e outra: vale o da aplicação, que fica guardado ao lado."""
    texto, tipo, sha256 = _ler(conteudo)
    registro = abrir_para_aplicar(sessao, id, sha256)
    _, resumo, csv_do_relatorio = _rodar(sessao, tipo, texto, aplicar=True)
    guardar_aplicacao(registro, resumo.model_dump(mode="json"), csv_do_relatorio, usuario)
    sessao.flush()
    return ler(sessao, registro.id)


def guardar_simulacao(
    sessao: Session,
    tipo: str,
    nome: str | None,
    conteudo: bytes,
    linhas: int,
    resumo: dict,
    relatorio_csv: bytes,
    usuario: UsuarioAtual,
) -> ImportacaoDaVarredura:
    """Grava a simulação no histórico das importações (guardar arquivo, relatório, resumo).

    Args:
        tipo: `sugestoes`, `detalhes` ou `planilha`.
        nome: nome enviado pelo navegador (só para mostrar no histórico).
        resumo: o resultado da simulação, em JSON.
        relatorio_csv: o CSV da simulação, para baixar depois.
    Returns:
        O registro do histórico, já com id.
    """
    registro = ImportacaoDaVarredura(
        tipo=tipo,
        nome_do_arquivo=regra.nome_limpo(nome),
        sha256=hashlib.sha256(conteudo).hexdigest(),
        tamanho=len(conteudo),
        linhas=linhas,
        situacao="simulada",
        resumo_da_simulacao=resumo,
        relatorio_da_simulacao=relatorio_csv,
        simulada_por=usuario.id,
        simulada_em=datetime.now(UTC),
    )
    sessao.add(registro)
    sessao.flush()
    return registro


def _fluxo(tipo: str) -> str:
    return tipo if tipo in ("planilha", "bruta") else "tela"


def abrir_para_aplicar(
    sessao: Session,
    id: UUID,
    sha256: str | None,
    *,
    planilha: bool = False,
    bruta: bool = False,
) -> ImportacaoDaVarredura:
    """Trava e confere uma importação simulada antes de aplicar (aplicar, confirmar, gravar).

    Uma importação por vez, o mesmo arquivo da simulação, em até 24 horas e uma só vez.

    Args:
        sha256: do arquivo que voltou da tela; nulo na importação bruta, que aplica o
            resultado guardado sem reenviar.
        planilha: a importação é da planilha de ativos (e não da varredura).
        bruta: a importação é a bruta da varredura (§15.8).
    Raises:
        NaoEncontrado: não existe, ou é de outro tipo.
        RegraViolada, Conflito: arquivo diferente, simulação vencida ou já aplicada.
    """
    sessao.execute(text(_TRAVA))
    registro = sessao.get(ImportacaoDaVarredura, id, with_for_update=True)
    esperado = "planilha" if planilha else "bruta" if bruta else "tela"
    if registro is None or _fluxo(registro.tipo) != esperado:
        raise NaoEncontrado("Importação não encontrada.")
    regra.conferir_aplicacao(
        situacao=registro.situacao,
        sha256_simulado=registro.sha256,
        sha256_enviado=sha256,
        simulada_em=registro.simulada_em,
        agora=datetime.now(UTC),
    )
    return registro


def guardar_aplicacao(
    registro: ImportacaoDaVarredura, resumo: dict, relatorio_csv: bytes, usuario: UsuarioAtual
) -> None:
    """Marca a importação como aplicada, com o resultado e o relatório (quem, quando)."""
    registro.situacao = "aplicada"
    registro.resumo_da_aplicacao = resumo
    registro.relatorio_da_aplicacao = relatorio_csv
    registro.aplicada_por = usuario.id
    registro.aplicada_em = datetime.now(UTC)


def com_nomes(*, planilha: bool = False):  # noqa: ANN202 - consulta montada
    """Consulta o histórico das importações com o nome de quem simulou e de quem aplicou.

    Args:
        planilha: só as da planilha de ativos; sem isso, só as da varredura.
    """
    quem_simulou, quem_aplicou = aliased(Usuario), aliased(Usuario)
    de_planilha = ImportacaoDaVarredura.tipo == "planilha"
    return (
        select(ImportacaoDaVarredura, quem_simulou.nome, quem_aplicou.nome)
        .join(quem_simulou, quem_simulou.id == ImportacaoDaVarredura.simulada_por)
        .outerjoin(quem_aplicou, quem_aplicou.id == ImportacaoDaVarredura.aplicada_por)
        .where(de_planilha if planilha else ~de_planilha)
    )


def linha_do_historico(registro: ImportacaoDaVarredura, simulou: str, aplicou: str | None) -> dict:
    """Dá os campos de uma linha do histórico das importações (quem simulou, quem aplicou).

    Args:
        simulou, aplicou: nomes de quem simulou e de quem aplicou (nulo se ainda não aplicou).
    """
    return dict(
        id=registro.id,
        nome_do_arquivo=registro.nome_do_arquivo,
        tamanho=registro.tamanho,
        linhas=registro.linhas,
        situacao=registro.situacao,
        simulada_por=simulou,
        simulada_em=registro.simulada_em,
        aplicada_por=aplicou,
        aplicada_em=registro.aplicada_em,
    )


def _resumo(registro: ImportacaoDaVarredura, simulou: str, aplicou: str | None) -> dict:
    rodada = registro.resumo_da_aplicacao or registro.resumo_da_simulacao
    return dict(
        linha_do_historico(registro, simulou, aplicou),
        tipo=registro.tipo,
        por_resultado=rodada.get("por_resultado", {}),
    )


def ler(sessao: Session, id: UUID) -> ImportacaoSaida:
    linha = sessao.execute(com_nomes().where(ImportacaoDaVarredura.id == id)).first()
    if linha is None:
        raise NaoEncontrado("Importação não encontrada.")
    registro, simulou, aplicou = linha
    return ImportacaoSaida(
        **_resumo(registro, simulou, aplicou),
        simulacao=ResumoDaRodada.model_validate(registro.resumo_da_simulacao),
        aplicacao=(
            ResumoDaRodada.model_validate(registro.resumo_da_aplicacao)
            if registro.resumo_da_aplicacao
            else None
        ),
        aplicar_ate=(
            registro.simulada_em + regra.VALIDADE_DA_SIMULACAO
            if registro.situacao == "simulada"
            else None
        ),
    )


def listar(sessao: Session, limite: int = 50) -> list[ImportacaoResumo]:
    consulta = com_nomes().order_by(ImportacaoDaVarredura.simulada_em.desc()).limit(limite)
    return [ImportacaoResumo(**_resumo(r, s, a)) for r, s, a in sessao.execute(consulta)]


def relatorio(sessao: Session, id: UUID, de: str, *, planilha: bool = False) -> tuple[str, bytes]:
    """O CSV da simulação ou da aplicação, para baixar (relatório, motivos).

    Args:
        de: `simulacao` ou `aplicacao`.
        planilha: a importação é da planilha de ativos (e não da varredura).
    Raises:
        NaoEncontrado: não existe, é de outro tipo, ou ainda não foi aplicada.
    """
    registro = sessao.get(ImportacaoDaVarredura, id)
    if registro is None or (registro.tipo == "planilha") != planilha:
        raise NaoEncontrado("Importação não encontrada.")
    conteudo = (
        registro.relatorio_da_aplicacao if de == "aplicacao" else registro.relatorio_da_simulacao
    )
    if conteudo is None:
        raise NaoEncontrado("Este arquivo ainda não foi aplicado.")
    base = registro.nome_do_arquivo.rsplit(".", 1)[0]
    return f"relatorio_{de}_{base}.csv", conteudo
