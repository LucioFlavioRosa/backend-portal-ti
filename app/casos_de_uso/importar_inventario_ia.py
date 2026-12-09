"""Importar os exports do Inventário de Agentes de IA pela página Arquivos (IA-3).

Na própria requisição (IA-D1): o original vai para o Blob antes de qualquer leitura, a leitura
decide o tipo pelo conteúdo, e a carga entra com a importação inativa; a ativação troca a ativa
do tipo numa transação só. Uma importação por tipo de cada vez (409, IA-V5). Ao concluir, a
retenção (IA-V9) apaga as linhas das concluídas além das cinco mais recentes do tipo e, depois
do commit, os originais com mais de doze meses.

Nada do conteúdo do arquivo vai para o log (CA-28, IA-V10): só identificador, tipo, estado,
contagens e duração.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from time import perf_counter
from uuid import UUID, uuid4

from sqlalchemy import Table, and_, delete, exists, func, insert, select, text, update
from sqlalchemy.orm import Session

from app.armazenamento import blob
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_inventario_ia import IA_IMPORTACAO, TABELA_DO_TIPO
from app.configuracao import obter_configuracao
from app.dominio import importacao_do_inventario_ia as regra
from app.dominio import leitura_do_inventario_ia as leitura
from app.dominio.arquivo_da_varredura import nome_limpo
from app.dominio.arquivos_do_inventario_ia import CLASSIFICACAO_BASE360, ESPECIFICACOES, ROTULOS
from app.dominio.erros import Conflito, NaoEncontrado
from app.dominio.identidade import UsuarioAtual
from app.esquemas.inventario_ia import (
    ImportacaoSaida,
    PaginaDeImportacoes,
    TipoDeArquivoSaida,
)
from app.observabilidade import obter_logger

logger = obter_logger("inventario_ia")

#: O original é texto e nunca é servido (IA-D15): nada de `text/html`, que um navegador renderiza.
TIPO_DO_ORIGINAL = "text/plain; charset=utf-8"

_FALHA = (
    "Não foi possível gravar as linhas deste arquivo, e a importação ativa não mudou. Envie "
    "de novo; se repetir, fale com quem administra o portal."
)
_EM_ANDAMENTO = (
    "Já há uma importação deste tipo de arquivo em andamento. Espere ela terminar e envie de novo."
)
_SEM_LINHAS = (
    "As linhas desta importação já foram apagadas pela retenção (ficam as cinco concluídas mais "
    "recentes de cada tipo). Envie o arquivo de novo."
)
_NAO_ENCONTRADA = "Importação não encontrada."
_SEM_ORIGINAL = (
    "O original desta importação não está mais no armazenamento. Envie o arquivo de novo."
)

_IMPORTACAO = IA_IMPORTACAO.c


@dataclass(frozen=True)
class ArquivoEnviado:
    """O arquivo que chega pela página Arquivos (export, envio, arquivo enviado, relatório).

    Args:
        nome: o nome que veio do navegador; só para mostrar e sugerir a data.
        conteudo: os bytes, já limitados ao teto mais um byte pela rota.
        data_referencia: a data que a pessoa escolheu; nula usa a do nome ou a do envio.
        tipo_informado: o tipo que a pessoa escolheu; nulo deixa o conteúdo decidir.
    """

    nome: str | None
    conteudo: bytes
    data_referencia: date | None = None
    tipo_informado: str | None = None


# -- o caminho de uma importação ---------------------------------------------------------------


def enviar(sessao: Session, arquivo: ArquivoEnviado, usuario: UsuarioAtual) -> ImportacaoSaida:
    """Recebe um export, guarda o original e importa (envio, importação, validação, ativação).

    Returns:
        A importação no estado em que parou: `concluido`, `aguardando_confirmacao`,
        `rejeitado` ou `falhou` (IA-D1).
    Raises:
        RegraViolada: arquivo vazio, acima do teto ou com extensão que não é .csv nem .html (422).
        Conflito: já há importação do mesmo tipo em andamento (409).
    """
    configuracao = obter_configuracao()
    regra.exigir_extensao(arquivo.nome)
    blob.exigir_tamanho_aceito(
        len(arquivo.conteudo), maximo=configuracao.inventario_ia_tamanho_maximo
    )
    importacao_id, agora = uuid4(), datetime.now(UTC)
    caminho = blob.caminho_do_inventario_ia(
        importacao_id=importacao_id, dia=agora.date(), nome=arquivo.nome or "arquivo"
    )
    # Devolve a conexão ao pool enquanto o original sobe; byte órfão não quebra nada.
    sessao.commit()
    blob.guardar(caminho, arquivo.conteudo, TIPO_DO_ORIGINAL)
    sessao.execute(
        insert(IA_IMPORTACAO).values(
            id=importacao_id,
            nome_arquivo=nome_limpo(arquivo.nome),
            blob_caminho=caminho,
            sha256=hashlib.sha256(arquivo.conteudo).hexdigest(),
            tamanho_bytes=len(arquivo.conteudo),
            data_referencia=arquivo.data_referencia
            or regra.data_de_referencia_sugerida(arquivo.nome, agora.date()),
            status="validando",
            enviado_por=usuario.id,
            enviado_em=agora,
        )
    )
    _processar(sessao, importacao_id, arquivo.conteudo, arquivo.tipo_informado, mostrados=None)
    return ler(sessao, importacao_id)


def confirmar(sessao: Session, importacao_id: UUID) -> ImportacaoSaida:
    """Segue com uma importação que pedia confirmação, relendo o original do Blob (aceite).

    Raises:
        NaoEncontrado: a importação, ou o original no Blob, não existe (404).
        Conflito: fora de `aguardando_confirmacao`, ou outra do tipo em andamento (409).
    Returns:
        A importação concluída; volta a `aguardando_confirmacao` se surgiu aviso que a pessoa
        ainda não viu (por exemplo, outra importação do tipo ficou ativa nesse meio tempo).
    """
    registro = _registro_para(sessao, importacao_id, "confirmar")
    try:
        conteudo = b"".join(blob.abrir(registro.blob_caminho))
    except NaoEncontrado as erro:
        raise NaoEncontrado(_SEM_ORIGINAL) from erro
    mostrados = {aviso["codigo"] for aviso in registro.avisos}
    _processar(sessao, importacao_id, conteudo, registro.tipo_arquivo, mostrados=mostrados)
    return ler(sessao, importacao_id)


def cancelar(sessao: Session, importacao_id: UUID) -> ImportacaoSaida:
    """Desiste de uma importação que pedia confirmação (cancelamento, descarte, desistência).

    Raises:
        NaoEncontrado e Conflito: como em `confirmar`, sem o original e sem a trava do tipo.
    """
    registro = _registro_para(sessao, importacao_id, "cancelar")
    _atualizar(sessao, importacao_id, status="cancelado", processado_em=datetime.now(UTC))
    _registrar_no_log(importacao_id, registro.tipo_arquivo, "cancelado")
    return ler(sessao, importacao_id)


def reativar(sessao: Session, importacao_id: UUID) -> ImportacaoSaida:
    """Volta a uma importação concluída: ela passa a ser a ativa do tipo (reativação, troca).

    Raises:
        NaoEncontrado: importação que não existe (404).
        Conflito: não concluída, já ativa, sem linhas pela retenção, ou outra em andamento (409).
    """
    registro = _registro_para(sessao, importacao_id, "reativar")
    if registro.ativa:
        raise Conflito("Esta importação já é a ativa deste tipo de arquivo.")
    # A trava vem antes da conferência: a retenção de outra importação não apaga as linhas no meio.
    _travar_o_tipo(sessao, registro.tipo_arquivo)
    tabela = TABELA_DO_TIPO[registro.tipo_arquivo]
    if not sessao.scalar(select(exists().where(tabela.c.importacao_id == importacao_id))):
        raise Conflito(_SEM_LINHAS)
    _ativar(sessao, importacao_id, registro.tipo_arquivo)
    _registrar_no_log(importacao_id, registro.tipo_arquivo, "reativada")
    return ler(sessao, importacao_id)


# -- leitura, carga e ativação -------------------------------------------------------------------


def _processar(
    sessao: Session,
    importacao_id: UUID,
    conteudo: bytes,
    tipo: str | None,
    *,
    mostrados: set[str] | None,
) -> None:
    """Lê, avalia e carrega; `mostrados` são os avisos já confirmados (nulo no envio)."""
    inicio = perf_counter()
    try:
        resultado = leitura.ler(conteudo, tipo)
    except leitura.ArquivoRecusado as recusa:
        _rejeitar(sessao, importacao_id, recusa, None, inicio)
        return
    except Exception as erro:  # noqa: BLE001 - erro inesperado na leitura vira `falhou`
        _falhar(sessao, importacao_id, tipo, erro, inicio)
        return
    _travar_o_tipo(sessao, resultado.tipo)
    try:
        # Savepoint: um erro de SQL aqui não derruba a transação, e o registro fica em `falhou`.
        with sessao.begin_nested():
            contagens = _avaliar(sessao, importacao_id, resultado, mostrados, inicio)
    except Exception as erro:  # noqa: BLE001 - erro inesperado na avaliação vira `falhou`
        _falhar(sessao, importacao_id, resultado.tipo, erro, inicio)
        return
    if contagens is not None:
        _carregar(sessao, importacao_id, resultado, contagens, inicio)


def _avaliar(
    sessao: Session,
    importacao_id: UUID,
    resultado: leitura.Resultado,
    mostrados: set[str] | None,
    inicio: float,
) -> dict | None:
    """Aplica o limite de rejeição e os avisos; devolve as contagens se a carga pode seguir."""
    contagens = {
        "tipo_arquivo": resultado.tipo,
        "periodo_inicio": resultado.periodo_inicio,
        "periodo_fim": resultado.periodo_fim,
        "linhas_lidas": resultado.lidas,
        "linhas_rejeitadas": len(resultado.rejeitadas),
        "erros": [asdict(r) for r in resultado.rejeitadas[: regra.ERROS_GUARDADOS]],
    }
    try:
        leitura.avaliar(resultado, obter_configuracao().inventario_ia_limite_rejeicao)
    except leitura.ArquivoRecusado as recusa:
        _rejeitar(sessao, importacao_id, recusa, contagens, inicio)
        return None
    avisos = _avisos(sessao, importacao_id, resultado)
    contagens["avisos"] = [_aviso(a) for a in avisos]
    novos = {a.codigo for a in avisos if a.pede_confirmacao} - (mostrados or set())
    if novos:
        _atualizar(sessao, importacao_id, status="aguardando_confirmacao", **contagens)
        _registrar_no_log(
            importacao_id,
            resultado.tipo,
            "aguardando_confirmacao",
            inicio,
            linhas_lidas=resultado.lidas,
            linhas_rejeitadas=len(resultado.rejeitadas),
        )
        return None
    return contagens


def _rejeitar(
    sessao: Session,
    importacao_id: UUID,
    recusa: leitura.ArquivoRecusado,
    contagens: dict | None,
    inicio: float,
) -> None:
    _atualizar(
        sessao,
        importacao_id,
        status="rejeitado",
        motivo_rejeicao=recusa.motivo,
        mensagem=str(recusa),
        processado_em=datetime.now(UTC),
        **(contagens or {}),
    )

    contagens = contagens or {}
    _registrar_no_log(
        importacao_id,
        contagens.get("tipo_arquivo"),
        f"rejeitado:{recusa.motivo}",
        inicio,
        linhas_lidas=contagens.get("linhas_lidas"),
        linhas_rejeitadas=contagens.get("linhas_rejeitadas"),
    )


def _avisos(
    sessao: Session, importacao_id: UUID, resultado: leitura.Resultado
) -> list[leitura.AvisoEmitido]:
    registro = sessao.execute(
        select(_IMPORTACAO.sha256, _IMPORTACAO.data_referencia).where(
            _IMPORTACAO.id == importacao_id
        )
    ).one()
    repetido = sessao.scalar(
        select(
            exists().where(
                _IMPORTACAO.sha256 == registro.sha256,
                _IMPORTACAO.status == "concluido",
                _IMPORTACAO.id != importacao_id,
            )
        )
    )
    data_da_ativa = sessao.scalar(
        select(_IMPORTACAO.data_referencia).where(
            _IMPORTACAO.tipo_arquivo == resultado.tipo, _IMPORTACAO.ativa
        )
    )
    return regra.avisos_do_envio(
        resultado,
        repetido=bool(repetido),
        data_referencia=registro.data_referencia,
        data_da_ativa=data_da_ativa,
    )


def _carregar(
    sessao: Session,
    importacao_id: UUID,
    resultado: leitura.Resultado,
    contagens: dict,
    inicio: float,
) -> None:
    tabela = TABELA_DO_TIPO[resultado.tipo]
    try:
        # Savepoint: se a carga falhar no meio, nenhuma linha fica e a ativa não muda (CA-07).
        with sessao.begin_nested():
            _atualizar(sessao, importacao_id, status="processando", **contagens)
            _inserir_linhas(sessao, tabela, importacao_id, resultado.linhas)
            _ativar(sessao, importacao_id, resultado.tipo)
            _aplicar_retencao(sessao, resultado.tipo)
    except Exception as erro:  # noqa: BLE001 - a importação vira `falhou`, com o motivo genérico
        _falhar(sessao, importacao_id, resultado.tipo, erro, inicio)
        return
    _atualizar(sessao, importacao_id, linhas_importadas=len(resultado.linhas))
    _registrar_no_log(
        importacao_id,
        resultado.tipo,
        "concluido",
        inicio,
        linhas_lidas=resultado.lidas,
        linhas_importadas=len(resultado.linhas),
        linhas_rejeitadas=len(resultado.rejeitadas),
    )
    # Os originais antigos saem depois do commit: se ele voltasse atrás, nada se perdeu.
    sessao.commit()
    _apagar_originais_antigos()


def _falhar(
    sessao: Session, importacao_id: UUID, tipo: str | None, erro: Exception, inicio: float
) -> None:
    _atualizar(
        sessao, importacao_id, status="falhou", mensagem=_FALHA, processado_em=datetime.now(UTC)
    )
    # Só a classe do erro: a mensagem do banco pode citar o valor de uma célula (CA-28).
    _registrar_no_log(importacao_id, tipo, f"falhou:{type(erro).__name__}", inicio)


def _inserir_linhas(sessao: Session, tabela: Table, importacao_id: UUID, linhas: list) -> None:
    if linhas:
        sessao.execute(
            insert(tabela), [{**linha, "importacao_id": importacao_id} for linha in linhas]
        )


def _ativar(sessao: Session, importacao_id: UUID, tipo: str) -> None:
    """Troca a ativa do tipo: a anterior desativa e esta ativa, na mesma transação."""
    sessao.execute(
        update(IA_IMPORTACAO)
        .where(_IMPORTACAO.tipo_arquivo == tipo, _IMPORTACAO.ativa)
        .values(ativa=False)
    )
    _atualizar(
        sessao, importacao_id, ativa=True, status="concluido", processado_em=datetime.now(UTC)
    )


def _aplicar_retencao(sessao: Session, tipo: str) -> None:
    """Apaga as linhas das concluídas além das cinco mais recentes do tipo; a ativa fica."""
    tabela = TABELA_DO_TIPO[tipo]
    recentes = (
        select(_IMPORTACAO.id)
        .where(_IMPORTACAO.tipo_arquivo == tipo, _IMPORTACAO.status == "concluido")
        .order_by(_IMPORTACAO.enviado_em.desc())
        .limit(regra.CONCLUIDAS_COM_LINHAS)
    )
    antigas = select(_IMPORTACAO.id).where(
        _IMPORTACAO.tipo_arquivo == tipo,
        _IMPORTACAO.status == "concluido",
        ~_IMPORTACAO.ativa,
        _IMPORTACAO.id.not_in(recentes.scalar_subquery()),
    )
    sessao.execute(delete(tabela).where(tabela.c.importacao_id.in_(antigas.scalar_subquery())))


def _apagar_originais_antigos(hoje: date | None = None) -> None:
    """Apaga do Blob os originais enviados há mais de doze meses, pelo mês do caminho."""
    hoje = hoje or datetime.now(UTC).date()
    meses = hoje.year * 12 + hoje.month - 1 - regra.MESES_DO_ORIGINAL
    corte = f"{blob.PASTA_DO_INVENTARIO_IA}{meses // 12:04d}/{meses % 12 + 1:02d}/"
    try:
        for caminho in blob.listar(blob.PASTA_DO_INVENTARIO_IA):
            if caminho < corte:
                blob.apagar(caminho)
    except Exception as erro:  # noqa: BLE001 - a retenção tenta de novo na próxima importação
        logger.warning("retencao dos originais do inventario de IA falhou: %s", type(erro).__name__)


# -- banco -------------------------------------------------------------------------------------


def _travar_o_tipo(sessao: Session, tipo: str) -> None:
    """Uma importação por tipo de cada vez: a segunda recebe 409 (IA-V5)."""
    livre = sessao.scalar(
        text("select pg_try_advisory_xact_lock(hashtext('ia_importacao'), hashtext(:tipo))"),
        {"tipo": tipo},
    )
    if not livre:
        raise Conflito(_EM_ANDAMENTO)


def _registro_para(sessao: Session, importacao_id: UUID, acao: str):  # noqa: ANN202 - linha do Core
    """Trava a linha da importação e confere se ela aceita a ação."""
    registro = sessao.execute(
        select(IA_IMPORTACAO).where(_IMPORTACAO.id == importacao_id).with_for_update()
    ).first()
    if registro is None:
        raise NaoEncontrado(_NAO_ENCONTRADA)
    regra.exigir_estado(acao, registro.status)
    return registro


def _atualizar(sessao: Session, importacao_id: UUID, **valores: object) -> None:
    sessao.execute(update(IA_IMPORTACAO).where(_IMPORTACAO.id == importacao_id).values(**valores))


def _aviso(aviso: leitura.AvisoEmitido) -> dict:
    return {
        "codigo": aviso.codigo,
        "mensagem": aviso.mensagem,
        "linhas": aviso.linhas,
        "exige_confirmacao": aviso.pede_confirmacao,
    }


def _registrar_no_log(
    importacao_id: UUID, tipo: str | None, estado: str, inicio: float | None = None, **contagens
) -> None:
    duracao = round((perf_counter() - inicio) * 1000) if inicio is not None else None
    numeros = " ".join(f"{nome}={valor}" for nome, valor in contagens.items())
    logger.info(
        "importacao do inventario de IA id=%s tipo=%s estado=%s duracao_ms=%s %s",
        importacao_id,
        tipo,
        estado,
        duracao,
        numeros,
    )


# -- o que a página Arquivos lê ------------------------------------------------------------------


def _consulta():  # noqa: ANN202 - consulta montada
    return select(IA_IMPORTACAO, Usuario.nome.label("enviado_por_nome")).join(
        Usuario, Usuario.id == _IMPORTACAO.enviado_por
    )


def _saida(linha) -> ImportacaoSaida:  # noqa: ANN001 - linha do Core
    dados = dict(linha._mapping)
    dados["enviado_por"] = dados.pop("enviado_por_nome")
    return ImportacaoSaida.model_validate(dados)


def ler(sessao: Session, importacao_id: UUID) -> ImportacaoSaida:
    """Lê uma importação (ficha, detalhe, estado, resultado): contagens, avisos, erros, original.

    Raises:
        NaoEncontrado: importação que não existe (404).
    """
    linha = sessao.execute(_consulta().where(_IMPORTACAO.id == importacao_id)).first()
    if linha is None:
        raise NaoEncontrado(_NAO_ENCONTRADA)
    return _saida(linha)


def listar(
    sessao: Session,
    *,
    tipo: str | None = None,
    estado: str | None = None,
    pagina: int = 1,
    tamanho: int = 10,
) -> PaginaDeImportacoes:
    """Lista o histórico de importações, da mais recente para a mais antiga (página, filtro).

    Args:
        tipo: só as deste tipo de arquivo; nulo traz todos.
        estado: só as neste estado; nulo traz todos.
        pagina: a partir de 1.
        tamanho: importações por página.
    """
    filtros = and_(
        _IMPORTACAO.tipo_arquivo == tipo if tipo else True,
        _IMPORTACAO.status == estado if estado else True,
    )
    total = sessao.scalar(select(func.count()).select_from(IA_IMPORTACAO).where(filtros))
    linhas = sessao.execute(
        _consulta()
        .where(filtros)
        .order_by(_IMPORTACAO.enviado_em.desc(), _IMPORTACAO.id)
        .limit(tamanho)
        .offset((pagina - 1) * tamanho)
    )
    return PaginaDeImportacoes(
        itens=[_saida(linha) for linha in linhas], total=total, pagina=pagina, tamanho=tamanho
    )


def tipos(sessao: Session) -> list[TipoDeArquivoSaida]:
    """Lista os nove tipos de arquivo com situação e importação ativa (fontes, exports, Arquivos)."""
    ativas = {
        linha.tipo_arquivo: _saida(linha)
        for linha in sessao.execute(_consulta().where(_IMPORTACAO.ativa))
    }
    inventario = ativas.get("inventario_agentes")
    dias = obter_configuracao().inventario_ia_dias_desatualizado
    saida = []
    for especificacao in ESPECIFICACOES.values():
        ativa = ativas.get(especificacao.tipo)
        html = especificacao is CLASSIFICACAO_BASE360
        saida.append(
            TipoDeArquivoSaida(
                tipo_arquivo=especificacao.tipo,
                nome=ROTULOS[especificacao.tipo][0],
                descricao=ROTULOS[especificacao.tipo][1],
                extensoes=[".html"] if html else [".csv"],
                assinatura=[] if html else list(especificacao.assinatura),
                situacao=regra.situacao_da_fonte(
                    ativa.data_referencia if ativa else None,
                    bool(ativa and ativa.avisos),
                    inventario.data_referencia if inventario else None,
                    dias,
                ),
                importacao_ativa=ativa,
            )
        )
    return saida
