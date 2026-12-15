"""Ponto de entrada da API: uvicorn main:app --reload"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    acesso,
    ativos,
    catalogo,
    classificacao,
    detalhes_da_varredura,
    diretorio,
    grafo,
    identificadores,
    importacao_da_varredura,
    inventario_ia,
    leituras,
    limite_por_pessoa,
    organizacao,
    qualidade,
    uso,
    varredura,
    vocabulario,
)
from app.api.entrada_sem_nulo import EntradaSemNuloMiddleware
from app.api.erros import registrar_tratadores
from app.api.invalidar_leituras import InvalidarLeiturasMiddleware
from app.api.sessao_antes_do_corpo import SessaoAntesDoCorpoMiddleware

# O SQLAlchemy só resolve chaves entre módulos depois de todas as tabelas importadas.
from app.banco import (  # noqa: F401
    tabelas_acesso,
    tabelas_ativos,
    tabelas_inventario_ia,
    tabelas_organizacao,
    tabelas_vocabulario,
)
from app.banco.sessao import PEDIDOS_SIMULTANEOS
from app.configuracao import obter_configuracao
from app.observabilidade import configurar_observabilidade
from app.seguranca.limite_de_concorrencia import LimiteDeConcorrenciaMiddleware
from app.seguranca.limite_de_taxa import LimiteDeTaxaMiddleware, RegistroDeBaldes
from app.seguranca.protecao_http import CabecalhosDeSegurancaMiddleware, LimiteDeCorpoMiddleware
from app.seguranca.verificacao_de_producao import conferir


def _preparar_o_banco(configuracao) -> None:  # noqa: ANN001
    """Migrations e segredo de sessão antes de atender (ver `app/banco/migrar.py`).

    Falhar aqui derruba a subida de propósito: API de pé com o banco atrás do código
    responderia 500 em toda tela, e a sonda a daria como saudável.
    """
    if not configuracao.migrar_ao_subir:
        return
    from app.banco.migrar import aplicar_migrations, obter_segredo_de_sessao, pasta_das_migrations
    from app.banco.sessao import obter_engine

    engine = obter_engine()
    aplicar_migrations(engine, pasta_das_migrations(configuracao.ambiente))
    # Um SESSAO_SECRETA explícito vence o guardado no banco.
    if "sessao_secreta" not in configuracao.model_fields_set:
        configuracao.sessao_secreta = obter_segredo_de_sessao(engine)


def criar_app() -> FastAPI:
    configuracao = obter_configuracao()
    _preparar_o_banco(configuracao)
    conferir(configuracao)

    docs = configuracao.docs_publicos and not configuracao.producao
    app = FastAPI(
        title="Portal de Tecnologia · Mapa de Tecnologia",
        version="0.1.0",
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        # O front gera o cliente daqui (`pnpm gen:api`). Passa pelo proxy só de `/api`.
        openapi_url="/api/openapi.json" if docs else None,
    )

    # `add_middleware` empilha: o último registrado é o mais externo. De fora para dentro:
    # cabeçalhos, CORS, observabilidade, limite de taxa, sessão antes do corpo, limite de corpo,
    # fila, invalidação, texto sem caractere nulo, rotas.
    app.add_middleware(EntradaSemNuloMiddleware, teto=configuracao.tamanho_maximo_do_corpo)
    app.add_middleware(InvalidarLeiturasMiddleware)
    app.add_middleware(LimiteDeConcorrenciaMiddleware, simultaneos=PEDIDOS_SIMULTANEOS)
    # Fora da fila de todos: quem espera a própria vez não ocupa vaga dos outros.
    app.add_middleware(limite_por_pessoa.LimitePorPessoaMiddleware)
    app.add_middleware(
    LimiteDeCorpoMiddleware,
    maximo=configuracao.tamanho_maximo_do_corpo,
    # A margem é o envelope do multipart; quem responde com a frase certa é a rota.
    maximo_de_upload=configuracao.blob_tamanho_maximo + configuracao.tamanho_maximo_do_corpo,
)
    # Fora do limite de corpo e da fila: rota de arquivo recusa sessão inválida antes de ler.
    app.add_middleware(SessaoAntesDoCorpoMiddleware)
    if configuracao.limite_de_taxa_ligado:
        app.add_middleware(
            LimiteDeTaxaMiddleware,
            registro=RegistroDeBaldes(
                capacidade=configuracao.limite_por_ip_capacidade,
                por_segundo=configuracao.limite_por_ip_por_segundo,
            ),
            proxies_confiaveis=configuracao.proxies_confiaveis,
        )
    configurar_observabilidade(app, configuracao)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=configuracao.origens_permitidas,
        allow_credentials=True,
        allow_methods=configuracao.metodos_permitidos,
        allow_headers=configuracao.cabecalhos_permitidos,
    )
    app.add_middleware(
        CabecalhosDeSegurancaMiddleware,
        hsts_ligado=configuracao.hsts_ligado,
        hsts_max_age=configuracao.hsts_max_age,
        hsts_incluir_subdominios=configuracao.hsts_incluir_subdominios,
    )

    registrar_tratadores(app)
    app.include_router(acesso.rotas)
    app.include_router(vocabulario.rotas)
    app.include_router(organizacao.rotas)
    app.include_router(ativos.rotas)
    app.include_router(grafo.rotas)
    app.include_router(catalogo.rotas)
    app.include_router(qualidade.rotas)
    app.include_router(classificacao.rotas)
    app.include_router(inventario_ia.rotas)
    app.include_router(leituras.rotas)
    app.include_router(diretorio.rotas)
    app.include_router(identificadores.rotas)
    app.include_router(varredura.rotas)
    app.include_router(uso.rotas)
    app.include_router(detalhes_da_varredura.rotas)
    app.include_router(importacao_da_varredura.rotas)

    # Dois caminhos, a mesma sonda: `/api/health` é o que o `app.yaml` da Aegea consulta.
    @app.get("/api/saude", tags=["plataforma"])
    @app.get("/api/health", tags=["plataforma"], include_in_schema=False)
    def saude() -> dict[str, str]:
        return {"situacao": "ok", "ambiente": configuracao.ambiente}

    return app


app = criar_app()
