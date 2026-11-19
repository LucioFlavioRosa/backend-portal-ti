"""I8: a matriz inteira de `API.md` × papéis.

Era a única falha do protótipo: qualquer pessoa aprovava selo, decidia
reclassificação e mudava datas. Três conferências:

1. toda rota do app está na matriz, e a matriz não tem rota que o app não tenha;
2. a bandeira que o código cobra na dependência é a da matriz;
3. cada papel chama as rotas de verdade e leva 403 exatamente onde a matriz diz.

O selo, a resolução e a correção de divergência e o pedido de reclassificação
precisam de estado próprio (aprovador, divergência aberta, pedido pendente) e
têm os testes HTTP de permissão em `test_selo.py` e `test_reclassificacao.py`. A
evidência, em `test_evidencia_no_blob.py`.
"""

# ruff: noqa: F401, F811

import inspect
import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.banco.sessao import obter_sessao
from app.banco.tabelas_acesso import Papel
from app.configuracao import obter_configuracao
from app.dominio.identidade import BANDEIRAS
from app.seguranca.cache_de_autorizacao import limpar_todos
from main import app
from tests import apoio_de_ativos as apoio
from tests.rotas_do_app import rotas_do_app
from tests.test_acesso_http import configuracao_real
from tests.test_camada_1 import _cache_limpo, sessao

# -- os papéis (PERFIS-E-PERMISSOES.md §3) --------------------------------------------

_RESPONSAVEL = {"le_inventario", "registra_ativo", "edita_ficha_propria", "resolve_divergencia"}
PAPEIS: dict[str, set[str]] = {
    "leitura": {"le_inventario"},
    "responsavel": _RESPONSAVEL,
    "gestor_torre": _RESPONSAVEL | {"edita_ficha_da_torre", "define_responsaveis"},
    "levantamento": _RESPONSAVEL
    | {"edita_qualquer_ficha", "classifica_fila", "define_responsaveis"},
    "arquitetura": {
        "le_inventario",
        "decide_reclassificacao",
        "define_radar",
        "aceita_excecao",
        "classifica_fila",
        "mantem_identificadores",
    },
    "catalogo": {"le_inventario", "cadastra_tecnologia"},
    "plataforma": set(BANDEIRAS),
}
#: `certifica_ficha` vale para todos, menos `levantamento` (§2): quem levanta não certifica.
for _codigo in PAPEIS:
    if _codigo != "levantamento":
        PAPEIS[_codigo].add("certifica_ficha")

# -- a matriz (API.md, coluna "Quem") --------------------------------------------------

PUBLICO = "publico"
LOGADO = "logado"
EDICAO = "edicao"
DEFINE_RESPONSAVEIS = "define_responsaveis+escopo"
APROVADOR = "aprovador"

MATRIZ: dict[tuple[str, str], str] = {
    ("GET", "/api/saude"): PUBLICO,
    ("GET", "/api/auth/login"): PUBLICO,
    ("GET", "/api/auth/callback"): PUBLICO,
    # Sem sessão, só apaga o cookie: não há o que proteger.
    ("POST", "/api/auth/logout"): PUBLICO,
    ("GET", "/api/eu"): LOGADO,
    ("GET", "/api/acessos"): "administra_acessos",
    ("GET", "/api/acessos/papeis"): "administra_acessos",
    ("PUT", "/api/acessos/{id}"): "administra_acessos",
    ("PATCH", "/api/acessos/{id}/situacao"): "administra_acessos",
    ("GET", "/api/acessos/{id}/historico"): "administra_acessos",
    ("GET", "/api/dicionarios"): "le_inventario",
    ("GET", "/api/perguntas"): "le_inventario",
    ("GET", "/api/funcoes"): "le_inventario",
    ("GET", "/api/organizacao"): "le_inventario",
    ("GET", "/api/pessoas"): "le_inventario",
    # Escrita aqui, e não importada do código: a matriz confere o código, não o repete.
    ("GET", "/api/organizacao/sugestoes-de-pessoa"): "alguma:"
    + "administra_dicionarios,define_responsaveis,edita_ficha_propria,"
    + "edita_ficha_da_torre,edita_qualquer_ficha",
    **{
        (metodo, f"/api/organizacao/{coisa}{sufixo}"): "administra_dicionarios"
        for coisa in ("torres", "n2", "areas", "pessoas")
        for metodo, sufixo in (("POST", ""), ("PUT", "/{id}"))
    },
    # O grupo do Entra ID: escolher responsáveis e conceder acesso antes do login.
    ("GET", "/api/diretorio/membros"): "administra_dicionarios",
    ("POST", "/api/organizacao/pessoas/do-diretorio"): "administra_dicionarios",
    ("GET", "/api/acessos/diretorio"): "administra_acessos",
    ("POST", "/api/acessos/do-diretorio"): "administra_acessos",
    # O organograma do Tech for Business, editado na página (etapa 12).
    ("PUT", "/api/organizacao/lider"): "administra_dicionarios",
    ("POST", "/api/organizacao/business-partners"): "administra_dicionarios",
    **{
        (metodo, f"/api/organizacao/{caixa}/{{id}}{sufixo}"): "administra_dicionarios"
        for caixa in ("torres", "n2")
        for metodo, sufixo in (("POST", "/mover"), ("DELETE", ""))
    },
    ("POST", "/api/registro/identificacao"): "registra_ativo",
    ("POST", "/api/registro/funil"): "registra_ativo",
    ("POST", "/api/registro/profundidade"): "registra_ativo",
    ("POST", "/api/ativos"): "registra_ativo",
    ("GET", "/api/ativos"): "le_inventario",
    ("GET", "/api/ativos/{id}"): "le_inventario",
    ("PATCH", "/api/ativos/{id}/paisagem"): EDICAO,
    ("PUT", "/api/ativos/{id}/respostas/{pergunta_id}"): EDICAO,
    ("PUT", "/api/ativos/{id}/funcoes"): EDICAO,
    ("PUT", "/api/ativos/{id}/hospedagem"): EDICAO,
    ("POST", "/api/ativos/{id}/desativacao"): DEFINE_RESPONSAVEIS,
    ("GET", "/api/ativos/{id}/historico"): "le_inventario",
    ("POST", "/api/ativos/{id}/evidencias"): EDICAO,
    ("GET", "/api/ativos/{id}/evidencias/{evidencia_id}"): "le_inventario",
    ("GET", "/api/fila-de-classificacao"): "le_inventario",
    ("POST", "/api/ativos/{id}/classificacao"): "classifica_fila",
    ("POST", "/api/ativos/{id}/reclassificacoes"): "registra_ativo+" + EDICAO,
    ("GET", "/api/reclassificacoes"): "le_inventario",
    ("POST", "/api/reclassificacoes/{pid}/decisao"): "decide_reclassificacao",
    ("GET", "/api/ativos/{id}/divergencias"): "le_inventario",
    ("POST", "/api/ativos/{id}/divergencias/{did}/resolucao"): "resolve_divergencia+" + EDICAO,
    ("POST", "/api/ativos/{id}/divergencias/{did}/correcao"): EDICAO,
    ("POST", "/api/ativos/{id}/varredura/confirmacao"): EDICAO,
    ("POST", "/api/ativos/{id}/varredura/descarte"): EDICAO,
    ("PUT", "/api/ativos/{id}/uso"): EDICAO,
    ("GET", "/api/ativos/{id}/detalhes-da-varredura"): "le_inventario",
    ("GET", "/api/ativos/{id}/detalhes-da-varredura/objetos"): "le_inventario",
    ("GET", "/api/ativos/{id}/detalhes-da-varredura/objetos.csv"): "le_inventario",
    ("GET", "/api/ativos/{id}/selo"): "le_inventario",
    ("POST", "/api/ativos/{id}/selo"): APROVADOR,
    ("GET", "/api/ativos/{id}/dependencias"): "le_inventario",
    ("PUT", "/api/ativos/{id}/dependencias"): EDICAO,
    ("GET", "/api/dependencias"): "le_inventario",
    ("GET", "/api/dependencias/mais-conectadas"): "le_inventario",
    ("GET", "/api/impacto/{id}"): "le_inventario",
    ("GET", "/api/tecnologias"): "le_inventario",
    ("GET", "/api/tecnologias/{tid}"): "le_inventario",
    ("POST", "/api/tecnologias/pre-checagem"): "cadastra_tecnologia",
    ("POST", "/api/tecnologias"): "cadastra_tecnologia",
    ("PATCH", "/api/tecnologias/{tid}"): "cadastra_tecnologia",
    ("DELETE", "/api/tecnologias/{tid}"): "cadastra_tecnologia",
    ("GET", "/api/ativos/{id}/identificadores"): "mantem_identificadores",
    ("POST", "/api/ativos/{id}/identificadores"): "mantem_identificadores",
    ("DELETE", "/api/ativos/{id}/identificadores/{iid}"): "mantem_identificadores",
    ("GET", "/api/identificadores"): "mantem_identificadores",
    ("GET", "/api/identificadores/tipos"): "mantem_identificadores",
    ("POST", "/api/importacoes-da-varredura"): "importa_varredura",
    ("GET", "/api/importacoes-da-varredura"): "importa_varredura",
    ("GET", "/api/importacoes-da-varredura/{iid}"): "importa_varredura",
    ("POST", "/api/importacoes-da-varredura/{iid}/aplicacao"): "importa_varredura",
    ("GET", "/api/importacoes-da-varredura/{iid}/relatorio"): "importa_varredura",
    ("PUT", "/api/tecnologias/{tid}/radar"): "define_radar",
    ("PUT", "/api/ativos/{id}/tecnologias"): EDICAO,
    ("POST", "/api/ativos/{id}/excecoes"): "aceita_excecao",
    ("DELETE", "/api/ativos/{id}/excecoes/{eid}"): "aceita_excecao",
    **{
        ("GET", f"/api/{tela}"): "le_inventario"
        for tela in (
            "inicio",
            "inicio/minhas-fichas",
            "capabilities",
            "tech-for-business",
            "tech-for-tech/onde-roda",
            "tech-for-tech/risco",
            "tech-for-tech/plataformas",
            "tech-for-tech/padroes",
            "avaliacao",
            "busca",
        )
    },
}

#: As de acesso conferem dentro da rota, e por isso precisam de corpo válido.
CORPOS: dict[tuple[str, str], dict] = {
    ("PUT", "/api/acessos/{id}"): {"papel": "leitura", "versao_vista": None},
    ("PATCH", "/api/acessos/{id}/situacao"): {"ativo": True},
    ("POST", "/api/acessos/do-diretorio"): {"oid": "fora-do-grupo"},
}


def _rotas() -> dict[tuple[str, str], object]:
    return {
        (metodo, r.caminho): r.dependant
        for r in rotas_do_app(app)
        if r.caminho.startswith("/api") and not r.caminho.startswith(("/api/docs", "/api/openapi"))
        for metodo in r.metodos - {"HEAD", "OPTIONS"}
    }


def _cobrado_pelo_codigo(dependant, achadas: set[str] | None = None) -> set[str]:
    """As bandeiras de `exigir_bandeira` na árvore de dependências, e `logado`."""
    achadas = set() if achadas is None else achadas
    for d in dependant.dependencies:
        nome = getattr(d.call, "__qualname__", "")
        if nome.endswith("exigir_bandeira.<locals>._exigir"):
            achadas.add(d.call.__closure__[0].cell_contents)
        elif nome.endswith("exigir_alguma_bandeira.<locals>._exigir"):
            bandeiras = inspect.getclosurevars(d.call).nonlocals["bandeiras"]
            achadas.add("alguma:" + ",".join(bandeiras))
        elif nome == "obter_usuario_atual":
            achadas.add(LOGADO)
        _cobrado_pelo_codigo(d, achadas)
    return achadas


def _esperado_na_dependencia(regra: str) -> set[str]:
    if regra == PUBLICO:
        return set()
    if regra.startswith("alguma:"):
        return {LOGADO, regra}
    # Junto com o escopo, que depende da torre do ativo: só dá para conferir na rota.
    if regra == DEFINE_RESPONSAVEIS:
        return {LOGADO}
    bandeira = regra.split("+")[0]
    # `administra_acessos` é conferida dentro de cada rota de acesso.
    if bandeira in BANDEIRAS and bandeira != "administra_acessos":
        return {LOGADO, bandeira}
    return {LOGADO}


# -- 1 e 2: a matriz e o código ------------------------------------------------------


def test_toda_rota_esta_na_matriz_e_nada_sobra():
    rotas = set(_rotas())
    assert sorted(rotas - MATRIZ.keys()) == [], "rota sem regra na matriz: declare quem pode"
    assert sorted(MATRIZ.keys() - rotas) == [], "regra de rota que não existe mais"


def test_a_bandeira_cobrada_pelo_codigo_e_a_da_matriz():
    divergentes = {
        chave: (MATRIZ[chave], sorted(_cobrado_pelo_codigo(dep)))
        for chave, dep in _rotas().items()
        if chave in MATRIZ and _cobrado_pelo_codigo(dep) != _esperado_na_dependencia(MATRIZ[chave])
    }
    assert divergentes == {}


def test_os_papeis_semeados_sao_os_da_documentacao(sessao):
    semeados = {
        p.codigo: {b for b in BANDEIRAS if getattr(p, b)}
        for p in sessao.scalars(select(Papel).where(Papel.codigo.in_(PAPEIS)))
    }
    assert semeados == PAPEIS


# -- 3: cada papel, de verdade -------------------------------------------------------


@pytest.fixture
def cliente(sessao):
    # Um papel chama todas as rotas: o limite por pessoa não é o assunto aqui.
    configuracao = configuracao_real().model_copy(update={"limite_de_taxa_ligado": False})
    app.dependency_overrides[obter_sessao] = lambda: sessao
    app.dependency_overrides[obter_configuracao] = lambda: configuracao
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _url(caminho: str) -> str:
    return re.sub(r"\{[^}]+\}", lambda _: str(uuid4()), caminho)


@pytest.mark.parametrize("papel", [*PAPEIS, None])
def test_cada_papel_leva_403_exatamente_onde_falta_a_bandeira(cliente, sessao, papel):
    csrf = apoio.entra(cliente, apoio.usuario_com_papel(sessao, papel))
    erradas = {}
    for (metodo, caminho), regra in sorted(MATRIZ.items()):
        bandeiras = _bandeiras_da_regra(regra)
        if not bandeiras:
            continue
        resposta = cliente.request(
            metodo, _url(caminho), json=CORPOS.get((metodo, caminho), {}), headers=csrf
        )
        pode = papel is not None and bool(bandeiras & PAPEIS[papel])
        # Para quem pode, a autorização roda antes de validar caminho e corpo: o 404 ou o
        # 422 que vier depois prova que ela deixou passar. Para quem não pode, o 403
        # precisa ser o da bandeira, e não de CSRF, conta ou escopo.
        motivo = _motivo_esperado(regra, papel)
        if pode == (resposta.status_code == 403) or (
            not pode and motivo not in resposta.json().get("detalhe", "")
        ):
            erradas[f"{metodo} {caminho}"] = (regra, resposta.status_code, resposta.text[:120])
    assert erradas == {}


def _bandeiras_da_regra(regra: str) -> set[str]:
    """Uma bandeira, ou qualquer uma de várias (`alguma:`). Vazio: a regra é de outro tipo."""
    if regra.startswith("alguma:"):
        return set(regra.removeprefix("alguma:").split(","))
    return {regra} if regra in BANDEIRAS else set()


def _motivo_esperado(regra: str, papel: str | None) -> str:
    if papel is None:
        return "ainda não foi liberado"
    if regra == "administra_acessos":
        return "não administra acessos"
    if regra.startswith("alguma:"):
        return "Seu perfil não tem permissão para"
    return f"permissão {regra}"


# -- 3: edição da ficha, com ativo e escopo de verdade ---------------------------------

PODE_EDITAR = {"responsavel_da_ficha", "gestor_da_torre", "levantamento", "plataforma"}
PODE_DEFINIR = {"gestor_da_torre", "levantamento", "plataforma"}
CASOS = [
    "leitura",
    "arquitetura",
    "catalogo",
    "responsavel_alheio",
    "responsavel_da_ficha",
    "gestor_da_torre",
    "gestor_de_outra_torre",
    "levantamento",
    "plataforma",
]
EDICOES = {
    "paisagem": ("PATCH", "paisagem", PODE_EDITAR),
    "respostas": ("PUT", "respostas/{q}", PODE_EDITAR),
    "funcoes": ("PUT", "funcoes", PODE_EDITAR),
    "hospedagem": ("PUT", "hospedagem", PODE_EDITAR),
    "dependencias": ("PUT", "dependencias", PODE_EDITAR),
    "tecnologias": ("PUT", "tecnologias", PODE_EDITAR),
    "desativacao": ("POST", "desativacao", PODE_DEFINIR),
}


def _corpo(rota: str, versao: int) -> dict:
    return {
        "paisagem": {"versao": versao, "descricao": "Descrição pela matriz de permissões"},
        "respostas": {"valor": None, "nao_sei": False, "versao": 0},
        "funcoes": {"versao": versao, "funcoes": [], "funcoes_confirmadas": False},
        "hospedagem": {"versao": versao, "hospedagens": ["saas"], "hospedagem_confirmada": False},
        "dependencias": {
            "versao": versao,
            "ligacoes": [],
            "funcoes_afetadas": [],
            "sem_dados": False,
            "sem_infra": False,
            "sem_impacto": False,
        },
        "tecnologias": {"versao": versao, "tecnologias": []},
        "desativacao": {"versao": versao},
    }[rota]


def _quem(sessao, caso: str, torre: str, outra: str, dono):
    if caso == "responsavel_da_ficha":
        return dono
    if caso.startswith("gestor"):
        u = apoio.usuario_com_papel(sessao, "gestor_torre", irrestrito=False)
        sessao.execute(
            text(
                "insert into usuario_escopo (usuario_id, dimensao, valor) values (:u, 'torre', :t)"
            ),
            {"u": u.id, "t": torre if caso == "gestor_da_torre" else outra},
        )
        return u
    papel = "responsavel" if caso == "responsavel_alheio" else caso
    return apoio.usuario_com_papel(sessao, papel, irrestrito=papel != "responsavel")


@pytest.mark.parametrize("caso", CASOS)
@pytest.mark.parametrize("rota", EDICOES)
def test_edicao_da_ficha_segue_dono_escopo_e_papel(cliente, sessao, rota, caso):
    torre, outra = apoio.torre(sessao), apoio.torre(sessao)
    dono = apoio.usuario_com_papel(sessao, "responsavel", irrestrito=False)
    pessoa = apoio.pessoa(sessao, usuario=dono)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, plataforma, apoio.area(sessao).id, torre_id=torre.id)
    ficha = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "responsavel_tecnico_id": str(pessoa.id)},
        headers=plataforma,
    ).json()
    livre = next(
        p["id"] for c in ficha["camadas"] for p in c["perguntas"] if not p["motivo_da_dispensa"]
    )

    limpar_todos()
    csrf = apoio.entra(cliente, _quem(sessao, caso, torre.id, outra.id, dono))
    metodo, sufixo, podem = EDICOES[rota]
    resposta = cliente.request(
        metodo,
        f"/api/ativos/{ficha['id']}/{sufixo.replace('{q}', livre)}",
        json=_corpo(rota, ficha["versao"]),
        headers=csrf,
    )
    if caso in podem:
        assert resposta.status_code != 403, resposta.text
    else:
        assert resposta.status_code == 403, resposta.text
