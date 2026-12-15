"""Tradução de erro de domínio para resposta HTTP.

O domínio não importa FastAPI. Este módulo é a única ponte entre os dois.

O QUE SAI NA RESPOSTA, E O QUE FICA SÓ NO LOG

A mensagem COMPLETA vai sempre para o log. O que muda é o que o cliente recebe,
e quem decide é o próprio erro (`publica`, em `app/dominio/erros.py`): mensagem sobre
o PEDIDO é específica para todos; sobre o SISTEMA, específica só para quem é da
casa; sobre a EXISTÊNCIA de um registro, genérica sempre.

Toda resposta de erro leva uma `referencia`. Com mensagem genérica, ela é o que
permite a alguém dizer ao suporte "deu erro, código 4f2a1c" e o suporte achar a
linha exata — sem a referência, "acesso negado" é indistinguível de qualquer
outro "acesso negado" do dia.
"""

from __future__ import annotations

from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import TimeoutError as TempoEsgotadoNoPool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.dominio.erros import (
    Conflito,
    ErroDeDominio,
    Indisponivel,
    NaoAutorizado,
    NaoEncontrado,
    RegraViolada,
    SessaoAusente,
)
from app.observabilidade import consulta_sanitizada, obter_logger
from app.seguranca.limite_de_taxa import (
    ExcessoDeRequisicoes,
    resposta_de_excesso,
)

logger = obter_logger("erros")

_STATUS_POR_ERRO: list[tuple[type[ErroDeDominio], int]] = [
    (NaoEncontrado, 404),
    # Antes de `NaoAutorizado`, de quem herda.
    (SessaoAusente, 401),
    (NaoAutorizado, 403),
    # ANTES de `RegraViolada` não precisa: `Conflito` desce de
    # `ErroDeDominio` direto, justamente para a ordem desta lista não
    # virar uma armadilha silenciosa.
    (Conflito, 409),
    (RegraViolada, 422),
    (Indisponivel, 503),
]


def _referencia() -> str:
    """Um código curto para o usuário citar ao suporte.

    Oito caracteres: suficiente para achar a linha no log de um dia, curto o
    bastante para alguém ditar por telefone sem errar.
    """
    return uuid4().hex[:8]


JSON_INVALIDO = "O corpo do pedido não é um JSON válido."


def resposta_de_entrada_invalida(detalhe: str, campo: str | None) -> JSONResponse:
    """Monta o 422 de entrada recusada (validação, campo inválido, dado malformado).

    É a forma de toda recusa de entrada antes do caso de uso: `detalhe`, `campo` e `referencia`.

    Args:
        detalhe: a frase para a pessoa, em português.
        campo: o caminho do campo com pontos (`itens.2.nome`), ou nulo quando não há um.
    """
    return JSONResponse(
        status_code=422,
        content={"detalhe": detalhe, "campo": campo, "referencia": _referencia()},
    )


FRASE_DO_EMAIL = "Confira o e-mail: use o formato nome@empresa.com."
_FRASE_PADRAO = "Confira o campo {rotulo}."
#: A frase de cada tipo de erro do Pydantic; as chaves entre chaves vêm do `ctx` do erro.
_FRASE_DO_TIPO = {
    "missing": "Preencha o campo {rotulo}.",
    "string_too_short": "Confira o campo {rotulo}: use pelo menos {min_length} caracteres.",
    "string_too_long": "Confira o campo {rotulo}: use no máximo {max_length} caracteres.",
}
#: O campo que não se diz palavra por palavra.
_ROTULO_DO_CAMPO = {"bp_n2": "BP", "bp": "BP", "n2": "N2", "cmdb_codigo": "código do CMDB"}
#: A grafia das palavras dos nomes de campo, que o código escreve sem acento.
_ACENTO = dict(
    par.split(":")
    for par in (
        "area:área ate:até atualizacao:atualização codigo:código classificacao:classificação "
        "critico:crítico criticos:críticos dependencia:dependência dependencias:dependências "
        "descricao:descrição direcao:direção divergencia:divergência documentacao:documentação "
        "evidencia:evidência evidencias:evidências excecao:exceção exibicao:exibição "
        "extensao:extensão familia:família funcao:função funcoes:funções frequencia:frequência "
        "gestao:gestão inicio:início instancia:instância ja:já lider:líder ligacao:ligação "
        "ligacoes:ligações maximo:máximo media:média nao:não negocio:negócio nivel:nível "
        "numero:número observacao:observação opcao:opção opcoes:opções padrao:padrão "
        "pagina:página periodo:período permissoes:permissões posicao:posição propria:própria "
        "reclassificacao:reclassificação referencia:referência rejeicao:rejeição "
        "responsaveis:responsáveis responsavel:responsável rotulo:rótulo servicos:serviços "
        "situacao:situação substituido:substituído tecnico:técnico titulo:título "
        "tolerancia:tolerância ultima:última ultimo:último usuario:usuário versao:versão"
    ).split()
)


def rotulo_do_campo(campo: str) -> str:
    """Diz o nome de gente de um campo da API (rótulo, legenda, nome do campo com acento).

    Args:
        campo: o nome na API, sem acento (`responsavel_tecnico_id`, `bp_n2_id`).
    Returns:
        O nome com acento e sem o `_id` (`responsável técnico`, `BP`).
    """
    base = campo.removesuffix("_id")
    if base in _ROTULO_DO_CAMPO:
        return _ROTULO_DO_CAMPO[base]
    return " ".join(_ACENTO.get(p, p) for p in base.split("_"))


def frase_da_validacao(erro: dict) -> str:
    """Diz qual campo a validação recusou e o que fazer (422, entrada inválida, mensagem).

    Sem termo técnico: o campo sai pelo nome de gente (`rotulo_do_campo`), e o erro que o
    validador do esquema levanta, escrito para gente, vale como está. Faltando no `ctx` o
    limite que a frase cita, sai a frase geral do campo.

    Args:
        erro: o primeiro item de `RequestValidationError.errors()`.
    Returns:
        A frase em português para o `detalhe`.
    """
    nomes = [p for p in erro.get("loc", ()) if isinstance(p, str)]
    nomes = [p for p in nomes if p not in ("body", "query", "path")]
    if not nomes:
        return "Confira os dados enviados."
    campo = nomes[-1]
    if campo == "email" or campo.endswith("_email"):
        return FRASE_DO_EMAIL
    ctx = erro.get("ctx") or {}
    if erro.get("type") == "value_error" and isinstance(ctx.get("error"), ValueError):
        return str(ctx["error"])
    rotulo = f"“{rotulo_do_campo(campo)}”"
    try:
        return _FRASE_DO_TIPO.get(erro.get("type", ""), _FRASE_PADRAO).format(rotulo=rotulo, **ctx)
    except (KeyError, IndexError):
        return _FRASE_PADRAO.format(rotulo=rotulo)


def _texto_http(erro: StarletteHTTPException) -> str:
    """Frase de quem levantou, ou uma padrão: o `Not Found` do framework não é para gente."""
    if erro.status_code == 404:
        return NaoEncontrado.PUBLICA
    return str(erro.detail)


def _e_externo(requisicao: Request) -> bool:
    """Quem está pedindo é de fora?

    Na dúvida, SIM. Se a identidade ainda não foi resolvida — erro no meio da
    própria autenticação, por exemplo —, o lado seguro é o genérico: uma
    mensagem específica a mais para alguém de fora custa mais do que uma
    mensagem genérica a mais para alguém da casa.
    """
    usuario = getattr(requisicao.state, "usuario", None)
    if usuario is None:
        return True

    # `getattr` com padrão `True`, pelos dois motivos ao mesmo tempo: não
    # estourar dentro do tratador de erro, e cair no lado seguro quando não dá
    # para saber. Ler o atributo direto fazia um `request.state.usuario`
    # incompleto virar 500 em cima de um 403.
    return bool(getattr(usuario, "externo", True))


def _quem(requisicao: Request) -> dict[str, object]:
    """Identificação de quem pediu, para o log.

    Sem isto, "403 em rajada de um mesmo usuário" — a consulta que detecta
    alguém sondando permissões — é impossível de escrever: o log dizia que
    houve quarenta 403 e não dizia se foram quarenta pessoas ou uma.

    Ausente quando a falha acontece antes de a identidade ser resolvida. Isso
    também é informação: 403 sem usuário é tentativa de entrar, não de escalar.
    """
    usuario = getattr(requisicao.state, "usuario", None)
    if usuario is None:
        return {"usuario_id": "", "usuario_email": "", "externo": False}

    # `getattr` com padrão, e não acesso direto.
    #
    # Um tratador de erro que ESTOURA transforma todo erro de domínio em 500 —
    # e a falha aparece longe da causa, sem relação óbvia com quem a provocou.
    # É o único lugar do sistema onde vale ser paranoico com forma: qualquer
    # coisa colocada em `request.state.usuario` chega aqui.
    return {
        "usuario_id": str(getattr(usuario, "id", "") or ""),
        "usuario_email": str(getattr(usuario, "email", "") or ""),
        "externo": bool(getattr(usuario, "externo", False)),
    }


def _campo_e_faltas(erro: RegraViolada | NaoAutorizado) -> dict[str, object]:
    """Diz o campo da recusa e, com mais de uma falta, todas elas (422, 403, destaque, C.2).

    Sem campo, nada entra: o corpo fica `{detalhe, referencia}`, como antes.
    """
    extra: dict[str, object] = {}
    if erro.campo:
        extra["campo"] = erro.campo
    if len(getattr(erro, "faltas", ())) > 1:
        extra["faltas"] = [{"campo": f.campo, "detalhe": f.detalhe} for f in erro.faltas]
    return extra


def registrar_tratadores(app: FastAPI) -> None:
    async def tratar(requisicao: Request, erro: Exception) -> JSONResponse:
        status = 400
        for tipo, codigo in _STATUS_POR_ERRO:
            if isinstance(erro, tipo):
                status = codigo
                break

        referencia = _referencia()
        externo = _e_externo(requisicao)
        publica = erro.publica(externo=externo) if isinstance(erro, ErroDeDominio) else str(erro)

        # SEM ESTE LOG, o erro de domínio vira JSON e desaparece. Um 403
        # repetido é tentativa de acesso indevido; uma enxurrada de 422 é o
        # front mandando dado inválido. Nenhum dos dois se enxerga sem log.
        logger.warning(
            "%s em %s %s: %s",
            type(erro).__name__,
            requisicao.method,
            requisicao.url.path,
            # A mensagem COMPLETA, mesmo quando a resposta for genérica: é aqui
            # que ela serve, e é aqui que ninguém de fora lê.
            erro,
            extra={
                "erro": type(erro).__name__,
                "status": status,
                "metodo": requisicao.method,
                "rota": requisicao.url.path,
                "consulta": consulta_sanitizada(str(requisicao.url.query)),
                "referencia": referencia,
                # `true` marca as respostas em que o usuário viu menos do que o
                # log registra — é o filtro para investigar reclamação de
                # "erro sem explicação".
                "resposta_generica": publica != str(erro),
                **_quem(requisicao),
            },
        )
        return JSONResponse(
            status_code=status,
            content={
                **(erro.dados if isinstance(erro, Conflito) else {}),
                "detalhe": publica,
                **(
                    _campo_e_faltas(erro)
                    if isinstance(erro, RegraViolada | NaoAutorizado)
                    else {}
                ),
                "referencia": referencia,
            },
        )

    app.add_exception_handler(ErroDeDominio, tratar)

    async def tratar_excesso(requisicao: Request, erro: Exception) -> JSONResponse:
        """429 com `Retry-After`, e o registro de quem bateu no teto.

        Precisa de tratador próprio porque `tratar` não devolve cabeçalho, e sem
        `Retry-After` o cliente tenta de novo na hora — o que transforma o limite
        em amplificador em vez de freio.
        """
        assert isinstance(erro, ExcessoDeRequisicoes)
        logger.warning(
            "Limite de taxa atingido em %s %s",
            requisicao.method,
            requisicao.url.path,
            extra={
                "erro": "ExcessoDeRequisicoes",
                # `evento` e `camada` espelham o que o middleware por IP emite,
                # para uma consulta só enxergar as duas camadas.
                "evento": "limite_por_usuario",
                "camada": "usuario",
                "status": 429,
                "metodo": requisicao.method,
                "rota": requisicao.url.path,
                "espera_segundos": round(erro.espera_segundos, 2),
                **_quem(requisicao),
            },
        )
        return resposta_de_excesso(erro.espera_segundos)

    app.add_exception_handler(ExcessoDeRequisicoes, tratar_excesso)

    async def tratar_http(requisicao: Request, erro: Exception) -> JSONResponse:
        assert isinstance(erro, StarletteHTTPException)
        return JSONResponse(
            status_code=erro.status_code,
            content={"detalhe": _texto_http(erro), "referencia": _referencia()},
            headers=erro.headers,
        )

    app.add_exception_handler(StarletteHTTPException, tratar_http)

    async def tratar_validacao(requisicao: Request, erro: Exception) -> JSONResponse:
        assert isinstance(erro, RequestValidationError)
        primeiro = erro.errors()[0] if erro.errors() else {}
        if primeiro.get("type") == "json_invalid":
            # O `loc` do JSON malformado é a posição do erro no texto, não um campo.
            return resposta_de_entrada_invalida(JSON_INVALIDO, None)
        caminho = [str(p) for p in primeiro.get("loc", ()) if p not in ("body", "query", "path")]
        return resposta_de_entrada_invalida(frase_da_validacao(primeiro), ".".join(caminho) or None)

    app.add_exception_handler(RequestValidationError, tratar_validacao)

    async def tratar_pool_esgotado(requisicao: Request, erro: Exception) -> JSONResponse:
        logger.error(
            "Pool de conexões esgotado em %s",
            requisicao.url.path,
            extra={"evento": "pool_esgotado"},
        )
        return JSONResponse(
            status_code=503,
            content={
                "detalhe": "Muitos acessos neste momento. Tente de novo em instantes.",
                "referencia": _referencia(),
            },
            headers={"Retry-After": "5"},
        )

    app.add_exception_handler(TempoEsgotadoNoPool, tratar_pool_esgotado)

    # NÃO existe tratador para `CorpoGrandeDemais`, e a ausência é deliberada.
    #
    # A exceção nasce dentro de `receive()`, e o FastAPI embrulha toda falha na
    # leitura do corpo num `HTTPException(400)` antes que qualquer tratador
    # registrado aqui a veja. Um tratador para ela seria código morto que
    # parece cobertura — e alguém leria o 413 no código e concluiria que a
    # resposta sai com esse status.
    #
    # Quem corrige o status é o próprio `LimiteDeCorpoMiddleware`, no envio.

    # Não existe tratador global de `ValueError` de propósito.
    #
    # Um deles converteria QUALQUER ValueError do processo em 422 — inclusive
    # os que nascem de bug interno, que devem ser 500. O cliente receberia
    # "seu pedido está errado" quando o errado é o servidor, e a mensagem
    # interna vazaria junto. Entrada inválida levanta `RegraViolada`, que é
    # explícita e some daqui pelo tratador acima.
