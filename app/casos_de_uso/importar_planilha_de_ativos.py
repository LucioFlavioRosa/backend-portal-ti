"""Importar a planilha de ativos: simular linha a linha e só então aplicar.

Cada linha grava pelos casos de uso da ficha (`editar_registro`, `registrar_completo`), com
autor e histórico. A simulação roda tudo e desfaz no fim; a aplicação confirma. O histórico
é o da importação da varredura, com o tipo `planilha`, e vale a mesma regra: só se aplica o
mesmo arquivo simulado, uma vez, em até 24 horas.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Iterable
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, ImportacaoDaVarredura
from app.casos_de_uso import arquivo_xlsx_de_ativos
from app.casos_de_uso import importar_pela_tela as tela
from app.casos_de_uso.editar_registro import editar_registro
from app.casos_de_uso.ler_ficha import papel_de
from app.casos_de_uso.planilha_de_ativos import (
    ativo_na_planilha,
    carregar_escolhas,
    carregar_listas,
    carregar_rotulos,
    colunas_das_perguntas_do_papel,
)
from app.casos_de_uso.registrar_ativo_completo import registrar_completo
from app.casos_de_uso.torre_dos_bps import ler_torre_dos_bps
from app.dominio import arquivo_da_varredura as regra
from app.dominio import planilha_de_ativos as p
from app.dominio.erros import Conflito, NaoAutorizado, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.perguntas import ContextoDoAtivo
from app.esquemas.ativos import RegistroDeAtivo, RegistroEdicao
from app.esquemas.planilha_de_ativos import (
    ContagemDaPlanilha,
    ImportacaoDaPlanilhaResumo,
    ImportacaoDaPlanilhaSaida,
    ItemDaPlanilhaSaida,
)

TIPO = "planilha"
ERRO_NA_LINHA = "Erro ao gravar esta linha; o detalhe está no log. Avise o suporte."
VALOR_INVALIDO = (
    "Valor inválido na linha: confira o nome das pessoas (ao menos 2 caracteres) e o "
    "formato do e-mail (nome@empresa.com.br)."
)

MUDOU_DEPOIS = "O ativo mudou depois da simulação. Simule de novo e confira antes de aplicar."
RESOLVIDA_DIFERENTE = (
    "As listas ou as perguntas do portal mudaram depois da simulação, e esta linha já não "
    "grava o mesmo. Simule de novo e confira antes de aplicar."
)
ATIVO_OCUPADO = (
    "Um ativo desta planilha está sendo alterado por outra pessoa agora. Suba a planilha de "
    "novo em instantes."
)
#: Prazos da trava coletiva, em ms, abaixo do `statement_timeout` de 30 s da conexão: o de
#: cada espera (`lock_timeout`) e o do comando inteiro, que soma as esperas de vários ativos.
_PRAZO_DA_TRAVA_MS = 20_000
_PRAZO_DO_COMANDO_MS = 25_000
#: SQLSTATE `lock_not_available` (o `lock_timeout` esgotou) e `query_canceled` (o
#: `statement_timeout` esgotou, ou alguém cancelou a consulta).
_TRAVA_INDISPONIVEL = "55P03"
_CONSULTA_CANCELADA = "57014"

_log = logging.getLogger(__name__)

#: O resultado de uma rodada: as linhas lidas, os itens e o que a aplicação confere.
Rodada = tuple[int, list[p.ItemDaPlanilha], dict[str, dict]]


def _edicao(a: Ativo, gravacao: p.Gravacao) -> RegistroEdicao:
    """Monta o pedido de edição só com o que a linha muda; a marca que ganhou valor sai."""
    campos = dict(gravacao.campos)
    if gravacao.marcas:
        marcas = (set(a.campos_nao_sei or ()) - gravacao.respondidos) | gravacao.marcas
        campos["campos_nao_sei"] = sorted(marcas)
    return RegistroEdicao(versao=a.versao, **campos)


def _linha_nova(
    sessao: Session,
    numero: int,
    celulas: dict[str, str],
    contexto: _Contexto,
    autor: UsuarioAtual,
) -> p.ItemDaPlanilha:
    p.conferir_linha_nova(celulas)
    # Sem natureza (a confirmar), só valem as perguntas que valem para todas.
    fora = p.fora_da_natureza(contexto.perguntas, ContextoDoAtivo())
    editaveis = [*p.EDITAVEIS, *(c.chave for c in contexto.perguntas if c.chave not in fora)]
    chaves = [c for c in editaveis if celulas.get(c)]
    gravacao = p.gravacao_da_linha(
        chaves, celulas, contexto.listas, torre_atual=None, perguntas=contexto.perguntas
    )
    contexto.conferir_a_simulacao(numero, chaves, gravacao)
    corpo = RegistroDeAtivo.model_validate(p.corpo_do_ativo_novo(celulas["nome"], gravacao))
    registrar_completo(sessao, corpo, autor, como_pendencia=True)
    rotulos = p.rotulos_das_colunas([*chaves, "nome"], contexto.perguntas)
    aviso = p.aviso_das_perguntas_ignoradas(celulas, contexto.perguntas, fora)
    return p.ItemDaPlanilha(numero, None, celulas["nome"], p.CRIA, rotulos, aviso=aviso)


def _linha_de_ativo(
    sessao: Session,
    numero: int,
    celulas: dict[str, str],
    contexto: _Contexto,
    autor: UsuarioAtual,
) -> p.ItemDaPlanilha:
    a = sessao.scalar(
        select(Ativo)
        .where(Ativo.codigo == celulas["codigo"])
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if a is None:
        raise RegraViolada(p.CODIGO_NAO_ENCONTRADO, campo="codigo")
    contexto.versoes_vistas[a.codigo] = a.versao
    if (
        contexto.versoes_simuladas is not None
        and contexto.versoes_simuladas.get(a.codigo) != a.versao
    ):
        raise RegraViolada(MUDOU_DEPOIS, campo="versao")
    escolhas = carregar_escolhas(sessao, [a.id])
    atual = ativo_na_planilha(
        a, contexto.rotulos, contexto.torre_dos_bps, escolhas, contexto.perguntas
    )
    p.conferir_versao(a.versao, celulas)
    p.conferir_so_leitura(atual, celulas)
    mudadas = p.colunas_mudadas(atual, celulas)
    if not mudadas:
        contexto.conferir_a_simulacao(numero, mudadas, None)
        return p.ItemDaPlanilha(numero, a.codigo, a.nome, p.SEM_MUDANCA)
    gravacao = p.gravacao_da_linha(
        mudadas,
        celulas,
        contexto.listas,
        torre_atual=a.torre_id,
        perguntas=contexto.perguntas,
        atual=atual,
    )
    contexto.conferir_a_simulacao(numero, mudadas, gravacao)
    editar_registro(sessao, a.id, _edicao(a, gravacao), autor, como_pendencia=True)
    rotulos = p.rotulos_das_colunas(mudadas, contexto.perguntas)
    return p.ItemDaPlanilha(numero, a.codigo, a.nome, p.ATUALIZA, rotulos)


class _Contexto:
    """O que as linhas consultam várias vezes: listas, nomes, torre dos BPs e perguntas."""

    def __init__(self, sessao: Session, autor: UsuarioAtual, simulado: dict | None = None) -> None:
        """Lê as listas; ao aplicar, `simulado` é o resultado guardado da simulação.

        Na aplicação só roda o que a simulação aprovou: a linha recusada continua recusada, e o
        ativo que mudou de versão depois da simulação é recusado. As perguntas restritas que o
        papel de quem sobe não lê ficam em `restritas`: a linha que as preenche é recusada.
        """
        self.perguntas, self.restritas = colunas_das_perguntas_do_papel(sessao, papel_de(autor))
        self.listas = carregar_listas(sessao)
        self.rotulos = carregar_rotulos(sessao)
        self.torre_dos_bps = ler_torre_dos_bps(sessao)
        self.versoes_vistas: dict[str, int] = {}
        self.versoes_simuladas = simulado["versoes"] if simulado else None
        self.mudancas_vistas: dict[str, str] = {}
        self.mudancas_simuladas: dict[str, str] | None = (simulado or {}).get("mudancas")
        self.recusadas = {
            i["linha"]: i["motivo"]
            for i in (simulado or {"itens": []})["itens"]
            if i["acao"] == p.RECUSADA
        }

    def conferir_a_simulacao(
        self, numero: int, chaves: Iterable[str], gravacao: p.Gravacao | None
    ) -> None:
        """Guarda a mudança resolvida da linha e, ao aplicar, confere que é a da simulação.

        O catálogo, as listas ou as pessoas podem mudar entre simular e aplicar; a aplicação só
        grava a linha que se resolve no mesmo pedido que a simulação aprovou.

        Raises:
            RegraViolada: a linha se resolve diferente da simulação (simule de novo).
        """
        impressao = _impressao(chaves, gravacao)
        self.mudancas_vistas[str(numero)] = impressao
        simulada = (self.mudancas_simuladas or {}).get(str(numero))
        if self.mudancas_simuladas is not None and simulada != impressao:
            raise RegraViolada(RESOLVIDA_DIFERENTE)


def _impressao(chaves: Iterable[str], gravacao: p.Gravacao | None) -> str:
    """Dá a impressão digital da mudança resolvida de uma linha (hash, assinatura, resumo)."""
    pedido = {"chaves": sorted(chaves)}
    if gravacao is not None:
        pedido |= {
            "campos": gravacao.campos,
            "marcas": sorted(gravacao.marcas),
            "respondidos": sorted(gravacao.respondidos),
        }
    texto = json.dumps(pedido, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(texto.encode()).hexdigest()


def _recusada(numero: int, celulas: dict[str, str], motivo: str) -> p.ItemDaPlanilha:
    return p.ItemDaPlanilha(
        numero, celulas["codigo"] or None, celulas["nome"], p.RECUSADA, motivo=motivo
    )


def _uma_linha(
    sessao: Session,
    numero: int,
    celulas: dict[str, str],
    contexto: _Contexto,
    repetidos: set[str],
    autor: UsuarioAtual,
    aviso: str | None = None,
) -> p.ItemDaPlanilha:
    """Roda uma linha no savepoint dela: recusada ou sem mudança desfazem, as outras ficam.

    Args:
        aviso: as colunas ignoradas que a linha preencheu; vai no item que não é recusado.
    """
    ponto = sessao.begin_nested()
    try:
        if numero in contexto.recusadas:
            raise RegraViolada(contexto.recusadas[numero])
        if celulas["codigo"] in repetidos:
            raise RegraViolada(p.CODIGO_REPETIDO, campo="codigo")
        p.conferir_colunas_restritas(celulas, contexto.restritas)
        if celulas["codigo"]:
            item = _linha_de_ativo(sessao, numero, celulas, contexto, autor)
        else:
            item = _linha_nova(sessao, numero, celulas, contexto, autor)
        sessao.flush()
    except (RegraViolada, Conflito, NaoEncontrado, NaoAutorizado) as erro:
        ponto.rollback()
        return _recusada(numero, celulas, str(erro))
    except ValidationError:
        ponto.rollback()
        return _recusada(numero, celulas, VALOR_INVALIDO)
    except Exception:  # noqa: BLE001 - uma linha com erro não para as outras
        ponto.rollback()
        # Frase fixa: a exceção pode trazer SQL e parâmetros, e o relatório vai para a tela.
        _log.exception("Falha ao gravar a linha %s da planilha de ativos", numero)
        return _recusada(numero, celulas, ERRO_NA_LINHA)
    ponto.commit()
    return item.com_aviso(aviso)


def _travar_na_ordem_do_id(sessao: Session, codigos: set[str]) -> None:
    """Trava os ativos da planilha de uma vez, pela ordem do id (trava, impasse, deadlock).

    É a ordem de quem reorganiza o Mapa de funções: sem ela, a planilha travava na ordem das
    linhas e as duas escritas podiam esperar uma pela outra. As linhas seguem na ordem do
    arquivo no relatório.

    Os prazos valem só para este comando: os de antes voltam depois dele.

    Args:
        codigos: só os das linhas que podem gravar (sem repetido nem recusada na simulação).
    Raises:
        Conflito: uma espera passou de `_PRAZO_DA_TRAVA_MS`, ou as esperas somadas passaram
            de `_PRAZO_DO_COMANDO_MS`. A consulta cancelada antes disso segue como erro.
    """
    if not codigos:
        return
    antes = _prazos_de_agora(sessao)
    ponto = sessao.begin_nested()
    inicio = time.monotonic()
    try:
        _definir_prazos(sessao, _PRAZO_DA_TRAVA_MS, _PRAZO_DO_COMANDO_MS)
        sessao.execute(
            select(Ativo.id).where(Ativo.codigo.in_(codigos)).order_by(Ativo.id).with_for_update()
        )
        _definir_prazos(sessao, *antes)
    except OperationalError as erro:
        ponto.rollback()  # desfaz também os prazos
        if not _esperou_demais(erro, (time.monotonic() - inicio) * 1000):
            raise
        raise Conflito(ATIVO_OCUPADO) from erro
    ponto.commit()


def _prazos_de_agora(sessao: Session) -> tuple[str, str]:
    """Lê o `lock_timeout` e o `statement_timeout` em vigor na transação (SHOW, prazos)."""
    return tuple(
        sessao.execute(
            text("select current_setting('lock_timeout'), current_setting('statement_timeout')")
        ).one()
    )


def _definir_prazos(sessao: Session, trava: int | str, comando: int | str) -> None:
    """Põe o `lock_timeout` e o `statement_timeout` até o fim da transação (SET LOCAL, prazos).

    Args:
        trava: em ms (número) ou como o Postgres mostra ("20s").
        comando: idem.
    """
    sessao.execute(
        text(
            "select set_config('lock_timeout', :t, true), set_config('statement_timeout', :c, true)"
        ),
        {"t": str(trava), "c": str(comando)},
    )


def _esperou_demais(erro: OperationalError, decorrido_ms: float) -> bool:
    """Diz se a trava falhou por espera (prazo da trava, ou do comando já vencido)."""
    codigo = getattr(erro.orig, "pgcode", None)
    if codigo == _TRAVA_INDISPONIVEL:
        return True
    return codigo == _CONSULTA_CANCELADA and decorrido_ms >= _PRAZO_DO_COMANDO_MS


def _rodar(
    sessao: Session,
    conteudo: bytes,
    autor: UsuarioAtual,
    *,
    aplicar: bool,
    simulado: dict | None = None,
) -> Rodada:
    """Roda a planilha linha a linha; sem `aplicar`, desfaz tudo no fim.

    A coluna que a planilha não usa (Camada, pergunta fora do modal, restrita ou não, coluna a
    mais) é ignorada e não recusa a linha; a linha que a preencheu leva o aviso.
    """
    cabecalho, linhas = arquivo_xlsx_de_ativos.ler(conteudo)
    contexto = _Contexto(sessao, autor, simulado)
    indices = p.indices_do_cabecalho(cabecalho, (*contexto.perguntas, *contexto.restritas))
    ignoradas = p.colunas_ignoradas(cabecalho, indices)
    lidas = [
        (n, p.celulas_da_linha(indices, v), p.celulas_da_linha(ignoradas, v)) for n, v in linhas
    ]
    repetidos = p.codigos_repetidos(c["codigo"] for _, c, _ in lidas if c["codigo"])
    _travar_na_ordem_do_id(
        sessao,
        {
            c["codigo"]
            for n, c, _ in lidas
            if c["codigo"] and c["codigo"] not in repetidos and n not in contexto.recusadas
        },
    )
    rodada = sessao.begin_nested()
    itens = [
        _uma_linha(
            sessao, n, c, contexto, repetidos, autor,
            aviso=p.aviso_das_colunas_ignoradas(ignoradas_da_linha),
        )  # fmt: skip
        for n, c, ignoradas_da_linha in lidas
    ]
    if aplicar:
        rodada.commit()
    else:
        rodada.rollback()
    conferencia = {"versoes": contexto.versoes_vistas, "mudancas": contexto.mudancas_vistas}
    return len(lidas), itens, conferencia


def _resultado(itens: list[p.ItemDaPlanilha], conferencia: dict[str, dict]) -> dict:
    """O resultado guardado no histórico; `versoes` e `mudancas` só conferem a aplicação."""
    return {
        "resumo": p.resumo_dos_itens(itens),
        "itens": [i.como_dicionario() for i in itens],
        **conferencia,
    }


# -- o que a tela chama ----------------------------------------------------------------------


def simular(
    sessao: Session, nome: str | None, conteudo: bytes, usuario: UsuarioAtual
) -> ImportacaoDaPlanilhaSaida:
    """Simula a planilha sem gravar nas fichas e guarda o relatório no histórico (simulação).

    Raises:
        RegraViolada: arquivo vazio, grande demais, que não é .xlsx, com cabeçalho mudado, ou
            com mais linhas que o teto.
    """
    regra.conferir_tamanho(len(conteudo))
    linhas, itens, versoes = _rodar(sessao, conteudo, usuario, aplicar=False)
    registro = tela.guardar_simulacao(
        sessao,
        TIPO,
        nome,
        conteudo,
        linhas,
        _resultado(itens, versoes),
        p.relatorio_em_csv(itens),
        usuario,
    )
    return ler(sessao, registro.id)


def aplicar(
    sessao: Session, id: UUID, conteudo: bytes, usuario: UsuarioAtual
) -> ImportacaoDaPlanilhaSaida:
    """Aplica o mesmo arquivo que foi simulado (aplicar planilha, confirmar, gravar em lote).

    Só roda o que a simulação aprovou: a linha recusada continua recusada, e o ativo que
    mudou de versão depois da simulação é recusado, sem gravar. O resultado vale o da aplicação,
    que fica guardado ao lado.

    Raises:
        NaoEncontrado: a importação não existe ou não é de planilha.
        Conflito: já foi aplicada.
        RegraViolada: arquivo diferente do simulado, simulação com mais de 24 horas ou
            arquivo inválido.
    """
    regra.conferir_tamanho(len(conteudo))
    registro = tela.abrir_para_aplicar(
        sessao, id, hashlib.sha256(conteudo).hexdigest(), planilha=True
    )
    _, itens, versoes = _rodar(
        sessao, conteudo, usuario, aplicar=True, simulado=registro.resumo_da_simulacao
    )
    tela.guardar_aplicacao(registro, _resultado(itens, versoes), p.relatorio_em_csv(itens), usuario)
    sessao.flush()
    return ler(sessao, registro.id)


def _vigente(registro: ImportacaoDaVarredura) -> dict:
    """O resultado que vale: o da aplicação, se houve; senão, o da simulação."""
    return registro.resumo_da_aplicacao or registro.resumo_da_simulacao


def ler(sessao: Session, id: UUID) -> ImportacaoDaPlanilhaSaida:
    """Lê uma importação de planilha com o resultado vigente (itens por linha, resumo).

    Raises:
        NaoEncontrado: a importação não existe ou não é de planilha.
    """
    consulta = tela.com_nomes(planilha=True).where(ImportacaoDaVarredura.id == id)
    linha = sessao.execute(consulta).first()
    if linha is None:
        raise NaoEncontrado("Importação não encontrada.")
    registro = linha[0]
    resultado = _vigente(registro)
    return ImportacaoDaPlanilhaSaida(
        id=registro.id,
        linhas=registro.linhas,
        resumo=ContagemDaPlanilha(**resultado["resumo"]),
        itens=[ItemDaPlanilhaSaida(**i) for i in resultado["itens"]],
        situacao=registro.situacao,
        aplicar_ate=(
            registro.simulada_em + regra.VALIDADE_DA_SIMULACAO
            if registro.situacao == "simulada"
            else None
        ),
    )


def listar(sessao: Session, limite: int = 50) -> list[ImportacaoDaPlanilhaResumo]:
    """Lista o histórico das planilhas importadas, da mais nova à mais velha (histórico)."""
    consulta = (
        tela.com_nomes(planilha=True)
        .order_by(ImportacaoDaVarredura.simulada_em.desc())
        .limit(limite)
    )
    return [
        ImportacaoDaPlanilhaResumo(
            **tela.linha_do_historico(r, simulou, aplicou),
            resumo=ContagemDaPlanilha(**_vigente(r)["resumo"]),
        )
        for r, simulou, aplicou in sessao.execute(consulta)
    ]


def relatorio(sessao: Session, id: UUID, de: str) -> tuple[str, bytes]:
    """Dá o CSV da simulação ou da aplicação da planilha, para baixar (relatório, motivos).

    Raises:
        NaoEncontrado: a importação não existe, ou ainda não foi aplicada (`de=aplicacao`).
    """
    return tela.relatorio(sessao, id, de, planilha=True)
