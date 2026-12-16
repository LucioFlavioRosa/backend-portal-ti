"""Importar a planilha de ativos: simular linha a linha e só então aplicar.

Cada linha grava pelos casos de uso da ficha (`editar_registro`, `registrar_completo`), com
autor e histórico. A simulação roda tudo e desfaz no fim; a aplicação confirma. O histórico
é o da importação da varredura, com o tipo `planilha`, e vale a mesma regra: só se aplica o
mesmo arquivo simulado, uma vez, em até 24 horas.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session, aliased

from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import Ativo, ImportacaoDaVarredura
from app.casos_de_uso import arquivo_xlsx_de_ativos
from app.casos_de_uso.editar_registro import editar_registro
from app.casos_de_uso.planilha_de_ativos import (
    ativo_na_planilha,
    carregar_listas,
    carregar_rotulos,
)
from app.casos_de_uso.registrar_ativo_completo import registrar_completo
from app.casos_de_uso.torre_dos_bps import ler_torre_dos_bps
from app.dominio import arquivo_da_varredura as regra
from app.dominio import planilha_de_ativos as p
from app.dominio.erros import Conflito, NaoAutorizado, NaoEncontrado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.esquemas.ativos import RegistroDeAtivo, RegistroEdicao
from app.esquemas.planilha_de_ativos import (
    ContagemDaPlanilha,
    ImportacaoDaPlanilhaResumo,
    ImportacaoDaPlanilhaSaida,
    ItemDaPlanilhaSaida,
)

TIPO = "planilha"
#: Uma planilha aplicada por vez: duas ao mesmo tempo disputariam as mesmas fichas.
_TRAVA = "select pg_advisory_xact_lock(hashtext('importacao_da_planilha_de_ativos'))"
NOME_PADRAO = "planilha.xlsx"
ERRO_NA_LINHA = "Erro ao gravar esta linha; o detalhe está no log. Avise o suporte."
VALOR_INVALIDO = (
    "Valor inválido na linha: confira o nome das pessoas (ao menos 2 caracteres) e o "
    "formato do e-mail (nome@empresa.com.br)."
)

_log = logging.getLogger(__name__)

#: O resultado de uma rodada: as linhas lidas e os itens.
Rodada = tuple[int, list[p.ItemDaPlanilha]]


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
    listas: p.ListasDaPlanilha,
    autor: UsuarioAtual,
) -> p.ItemDaPlanilha:
    p.conferir_linha_nova(celulas)
    chaves = [c for c in p.EDITAVEIS if celulas.get(c)]
    gravacao = p.gravacao_da_linha(chaves, celulas, listas, torre_atual=None)
    corpo = RegistroDeAtivo.model_validate(p.corpo_do_ativo_novo(celulas["nome"], gravacao))
    registrar_completo(sessao, corpo, autor, como_pendencia=True)
    return p.ItemDaPlanilha(
        numero, None, celulas["nome"], p.CRIA, p.rotulos_das_colunas([*chaves, "nome"])
    )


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
    atual = ativo_na_planilha(a, contexto.rotulos, contexto.torre_dos_bps)
    p.conferir_versao(a.versao, celulas)
    p.conferir_so_leitura(atual, celulas)
    mudadas = p.colunas_mudadas(atual, celulas)
    if not mudadas:
        return p.ItemDaPlanilha(numero, a.codigo, a.nome, p.SEM_MUDANCA)
    gravacao = p.gravacao_da_linha(mudadas, celulas, contexto.listas, torre_atual=a.torre_id)
    editar_registro(sessao, a.id, _edicao(a, gravacao), autor, como_pendencia=True)
    return p.ItemDaPlanilha(numero, a.codigo, a.nome, p.ATUALIZA, p.rotulos_das_colunas(mudadas))


class _Contexto:
    """O que as linhas consultam várias vezes: as listas, os nomes e a torre dos BPs."""

    def __init__(self, sessao: Session) -> None:
        self.listas = carregar_listas(sessao)
        self.rotulos = carregar_rotulos(sessao)
        self.torre_dos_bps = ler_torre_dos_bps(sessao)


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
) -> p.ItemDaPlanilha:
    """Roda uma linha no savepoint dela: recusada ou sem mudança desfazem, as outras ficam."""
    ponto = sessao.begin_nested()
    try:
        if celulas["codigo"] in repetidos:
            raise RegraViolada(p.CODIGO_REPETIDO, campo="codigo")
        if celulas["codigo"]:
            item = _linha_de_ativo(sessao, numero, celulas, contexto, autor)
        else:
            item = _linha_nova(sessao, numero, celulas, contexto.listas, autor)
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
    return item


def _rodar(sessao: Session, conteudo: bytes, autor: UsuarioAtual, *, aplicar: bool) -> Rodada:
    """Roda a planilha linha a linha; sem `aplicar`, desfaz tudo no fim."""
    cabecalho, linhas = arquivo_xlsx_de_ativos.ler(conteudo)
    indices = p.indices_do_cabecalho(cabecalho)
    lidas = [(n, p.celulas_da_linha(indices, v)) for n, v in linhas]
    repetidos = p.codigos_repetidos(c["codigo"] for _, c in lidas if c["codigo"])
    rodada = sessao.begin_nested()
    contexto = _Contexto(sessao)
    itens = [_uma_linha(sessao, n, c, contexto, repetidos, autor) for n, c in lidas]
    if aplicar:
        rodada.commit()
    else:
        rodada.rollback()
    return len(lidas), itens


def _resultado(itens: list[p.ItemDaPlanilha]) -> dict:
    return {
        "resumo": p.resumo_dos_itens(itens),
        "itens": [i.como_dicionario() for i in itens],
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
    linhas, itens = _rodar(sessao, conteudo, usuario, aplicar=False)
    registro = ImportacaoDaVarredura(
        tipo=TIPO,
        nome_do_arquivo=regra.nome_limpo(nome) if nome else NOME_PADRAO,
        sha256=hashlib.sha256(conteudo).hexdigest(),
        tamanho=len(conteudo),
        linhas=linhas,
        situacao="simulada",
        resumo_da_simulacao=_resultado(itens),
        relatorio_da_simulacao=p.relatorio_em_csv(itens),
        simulada_por=usuario.id,
        simulada_em=datetime.now(UTC),
    )
    sessao.add(registro)
    sessao.flush()
    return ler(sessao, registro.id)


def aplicar(
    sessao: Session, id: UUID, conteudo: bytes, usuario: UsuarioAtual
) -> ImportacaoDaPlanilhaSaida:
    """Aplica o mesmo arquivo que foi simulado (aplicar planilha, confirmar, gravar em lote).

    O resultado pode diferir da simulação se o portal mudou entre uma e outra: vale o da
    aplicação, que fica guardado ao lado.

    Raises:
        NaoEncontrado: a importação não existe ou não é de planilha.
        Conflito: já foi aplicada.
        RegraViolada: arquivo diferente do simulado, simulação com mais de 24 horas ou
            arquivo inválido.
    """
    sessao.execute(text(_TRAVA))
    registro = sessao.get(ImportacaoDaVarredura, id, with_for_update=True)
    if registro is None or registro.tipo != TIPO:
        raise NaoEncontrado("Importação não encontrada.")
    regra.conferir_tamanho(len(conteudo))
    regra.conferir_aplicacao(
        situacao=registro.situacao,
        sha256_simulado=registro.sha256,
        sha256_enviado=hashlib.sha256(conteudo).hexdigest(),
        simulada_em=registro.simulada_em,
        agora=datetime.now(UTC),
    )
    _, itens = _rodar(sessao, conteudo, usuario, aplicar=True)
    registro.situacao = "aplicada"
    registro.resumo_da_aplicacao = _resultado(itens)
    registro.relatorio_da_aplicacao = p.relatorio_em_csv(itens)
    registro.aplicada_por = usuario.id
    registro.aplicada_em = datetime.now(UTC)
    sessao.flush()
    return ler(sessao, registro.id)


def _com_nomes():  # noqa: ANN202 - consulta montada
    quem_simulou, quem_aplicou = aliased(Usuario), aliased(Usuario)
    return (
        select(ImportacaoDaVarredura, quem_simulou.nome, quem_aplicou.nome)
        .join(quem_simulou, quem_simulou.id == ImportacaoDaVarredura.simulada_por)
        .outerjoin(quem_aplicou, quem_aplicou.id == ImportacaoDaVarredura.aplicada_por)
        .where(ImportacaoDaVarredura.tipo == TIPO)
    )


def _vigente(registro: ImportacaoDaVarredura) -> dict:
    """O resultado que vale: o da aplicação, se houve; senão, o da simulação."""
    return registro.resumo_da_aplicacao or registro.resumo_da_simulacao


def ler(sessao: Session, id: UUID) -> ImportacaoDaPlanilhaSaida:
    """Lê uma importação de planilha com o resultado vigente (itens por linha, resumo).

    Raises:
        NaoEncontrado: a importação não existe ou não é de planilha.
    """
    linha = sessao.execute(_com_nomes().where(ImportacaoDaVarredura.id == id)).first()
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
    consulta = _com_nomes().order_by(ImportacaoDaVarredura.simulada_em.desc()).limit(limite)
    return [
        ImportacaoDaPlanilhaResumo(
            id=r.id,
            nome_do_arquivo=r.nome_do_arquivo,
            tamanho=r.tamanho,
            linhas=r.linhas,
            situacao=r.situacao,
            simulada_por=simulou,
            simulada_em=r.simulada_em,
            aplicada_por=aplicou,
            aplicada_em=r.aplicada_em,
            resumo=ContagemDaPlanilha(**_vigente(r)["resumo"]),
        )
        for r, simulou, aplicou in sessao.execute(consulta)
    ]


def relatorio(sessao: Session, id: UUID, de: str) -> tuple[str, bytes]:
    """Dá o CSV da simulação ou da aplicação, para baixar (relatório, motivos por linha).

    Raises:
        NaoEncontrado: a importação não existe, ou ainda não foi aplicada (`de=aplicacao`).
    """
    registro = sessao.get(ImportacaoDaVarredura, id)
    if registro is None or registro.tipo != TIPO:
        raise NaoEncontrado("Importação não encontrada.")
    conteudo = (
        registro.relatorio_da_aplicacao if de == "aplicacao" else registro.relatorio_da_simulacao
    )
    if conteudo is None:
        raise NaoEncontrado("Este arquivo ainda não foi aplicado.")
    base = registro.nome_do_arquivo.rsplit(".", 1)[0]
    return f"relatorio_{de}_{base}.csv", conteudo
