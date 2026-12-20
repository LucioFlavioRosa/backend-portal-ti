"""I8: a matriz inteira de `API.md` × perfis (superusuário, Owner, comum e Owner do ativo).

Três conferências:

1. toda rota do app está na matriz, e a matriz não tem rota que o app não tenha;
2. a bandeira que o código cobra na dependência é a da matriz;
3. cada perfil chama as rotas de verdade e leva 403 exatamente onde a matriz diz; nas
   rotas de um ativo, o superusuário, o Owner daquele ativo, o Owner de outro ativo, os
   responsáveis com conta, o Owner do registro sem o perfil, o comum, o Owner sem conta e
   o homônimo (CA-279).

O selo tem o aprovador como regra e o teste fica no fim deste arquivo e em `test_selo.py`.
"""

# ruff: noqa: F401, F811

import inspect
import re
from datetime import date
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

# -- os perfis (PERFIS-E-PERMISSOES.md §3) --------------------------------------------

PERFIS: dict[str, set[str]] = {
    "superusuario": set(BANDEIRAS),
    # CA-278: o perfil da 0047.
    "owner": {"le_inventario", "registra_ativo", "edita_ficha_propria"},
    "comum": {"le_inventario"},
}
PAPEIS_ANTIGOS = {
    "leitura",
    "responsavel",
    "gestor_torre",
    "levantamento",
    "arquitetura",
    "catalogo",
    "plataforma",
}

# -- a matriz (API.md, coluna "Quem") --------------------------------------------------

PUBLICO = "publico"
LOGADO = "logado"
#: Superusuário ou o Owner daquele ativo (`politica.pode_editar_ficha`).
EDICAO = "edicao"
#: Superusuário ou perfil Owner (`registrar_ativo.pode_registrar`).
REGISTRA = "registra"
#: Lê o inventário e confere o alcance do painel dentro da rota: superusuário vê tudo, o
#: perfil Owner só os ativos dele, e o comum leva 403 (`test_painel_de_pendencias.py`).
PENDENCIAS = "le_inventario+pendencias"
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
    # CA-282: a transição para o perfil Owner.
    ("GET", "/api/acessos/sugestoes-de-owner"): "administra_acessos",
    ("PUT", "/api/acessos/{id}/ativos-do-owner"): "administra_acessos",
    # A lista de Owners do registro e da paisagem: quem registra.
    ("GET", "/api/pessoas/owners"): REGISTRA,
    ("GET", "/api/dicionarios"): "le_inventario",
    ("GET", "/api/perguntas"): "le_inventario",
    ("GET", "/api/funcoes"): "le_inventario",
    ("GET", "/api/organizacao"): "le_inventario",
    ("GET", "/api/pessoas"): "le_inventario",
    # Escrita aqui, e não importada do código: a matriz confere o código, não o repete.
    # Lista contas com acesso: só quem escolhe responsáveis (superusuário ou owner).
    ("GET", "/api/organizacao/sugestoes-de-pessoa"): REGISTRA,
    **{
        (metodo, f"/api/organizacao/{coisa}{sufixo}"): "administra_dicionarios"
        for coisa in ("torres", "n2", "pessoas", "lideres")
        for metodo, sufixo in (("POST", ""), ("PUT", "/{id}"))
    },
    # O grupo do Entra ID: escolher responsáveis e conceder acesso antes do login.
    ("GET", "/api/diretorio/membros"): "administra_dicionarios",
    ("POST", "/api/organizacao/pessoas/do-diretorio"): "administra_dicionarios",
    ("GET", "/api/acessos/diretorio"): "administra_acessos",
    ("POST", "/api/acessos/do-diretorio"): "administra_acessos",
    # O organograma do Tech for Business, editado na página (etapa 12).
    ("PUT", "/api/organizacao/lider"): "administra_dicionarios",
    # O líder único da torre, uma pessoa do cadastro (CA-284).
    ("PUT", "/api/organizacao/torres/{id}/lider"): "administra_dicionarios",
    ("POST", "/api/organizacao/business-partners"): "administra_dicionarios",
    # A prévia da troca da torre dos BPs (CA-359): quem marca a torre é quem vê o impacto.
    ("GET", "/api/organizacao/torres/{id}/troca-da-torre-dos-bps"): "administra_dicionarios",
    **{
        (metodo, f"/api/organizacao/{caixa}/{{id}}{sufixo}"): "administra_dicionarios"
        for caixa in ("torres", "n2", "lideres")
        for metodo, sufixo in (("POST", "/mover"), ("DELETE", ""))
    },
    # O Mapa de funções, editado na aba da Organização (CA-410 a CA-414).
    ("GET", "/api/funcoes/mapa"): "le_inventario",
    **{
        (metodo, f"/api/funcoes/{nivel}{sufixo}"): "administra_dicionarios"
        for nivel in ("divisoes", "subdivisoes")
        for metodo, sufixo in (("POST", ""), ("PUT", "/{id}"))
    },
    # `{nivel}`: `divisoes` ou `subdivisoes`.
    ("POST", "/api/funcoes/{nivel}/{id}/mover"): "administra_dicionarios",
    ("DELETE", "/api/funcoes/{nivel}/{id}"): "administra_dicionarios",
    ("GET", "/api/funcoes/subdivisoes/{id}/ativos"): "administra_dicionarios",
    ("POST", "/api/funcoes/subdivisoes/{id}/transferencias"): "administra_dicionarios",
    ("POST", "/api/registro/identificacao"): REGISTRA,
    ("POST", "/api/registro/funil"): REGISTRA,
    ("POST", "/api/registro/profundidade"): REGISTRA,
    ("POST", "/api/registro/divergencias"): REGISTRA,
    # CA-310: a pré-checagem das faltas, como o envio.
    ("POST", "/api/registro/faltas"): REGISTRA,
    ("GET", "/api/registro/limites"): REGISTRA,
    ("POST", "/api/ativos"): REGISTRA,
    ("GET", "/api/ativos"): "le_inventario",
    ("GET", "/api/ativos/{id}"): "le_inventario",
    ("PATCH", "/api/ativos/{id}/paisagem"): EDICAO,
    # CA-340 a CA-347: a edição pelo registro e a pré-checagem dela.
    ("PUT", "/api/ativos/{id}/registro"): EDICAO,
    ("POST", "/api/ativos/{id}/registro/faltas"): EDICAO,
    ("PUT", "/api/ativos/{id}/respostas/{pergunta_id}"): EDICAO,
    ("PUT", "/api/ativos/{id}/funcoes"): EDICAO,
    ("PUT", "/api/ativos/{id}/hospedagem"): EDICAO,
    ("POST", "/api/ativos/{id}/desativacao"): EDICAO,
    ("GET", "/api/ativos/{id}/historico"): "le_inventario",
    ("POST", "/api/ativos/{id}/evidencias"): EDICAO,
    ("GET", "/api/ativos/{id}/evidencias/{evidencia_id}"): "le_inventario",
    ("POST", "/api/ativos/{id}/documentacao"): EDICAO,
    ("POST", "/api/ativos/{id}/documentacao/arquivo"): EDICAO,
    ("GET", "/api/fila-de-classificacao"): "le_inventario",
    ("POST", "/api/ativos/{id}/classificacao"): EDICAO,
    ("POST", "/api/ativos/{id}/reclassificacoes"): EDICAO,
    ("GET", "/api/reclassificacoes"): "le_inventario",
    ("GET", "/api/ativos/{id}/divergencias"): "le_inventario",
    ("POST", "/api/ativos/{id}/divergencias/{did}/resolucao"): EDICAO,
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
    # CA-422: a tela "Ligações sem cadastro" é só do superusuário.
    ("GET", "/api/dependencias/nao-cadastradas"): "administra_acessos",
    # CA-424, CA-425: juntar e separar nomes, também só do superusuário.
    ("POST", "/api/dependencias/nao-cadastradas/juncoes"): "administra_acessos",
    ("DELETE", "/api/dependencias/nao-cadastradas/juncoes/{id}"): "administra_acessos",
    ("GET", "/api/impacto/{id}"): "le_inventario",
    ("GET", "/api/tecnologias"): "le_inventario",
    ("GET", "/api/tecnologias/{tid}"): "le_inventario",
    ("POST", "/api/tecnologias/pre-checagem"): "cadastra_tecnologia",
    ("POST", "/api/tecnologias"): "cadastra_tecnologia",
    ("PATCH", "/api/tecnologias/{tid}"): "cadastra_tecnologia",
    ("DELETE", "/api/tecnologias/{tid}"): "cadastra_tecnologia",
    ("GET", "/api/ativos/{id}/identificadores"): EDICAO,
    ("POST", "/api/ativos/{id}/identificadores"): EDICAO,
    ("DELETE", "/api/ativos/{id}/identificadores/{iid}"): EDICAO,
    # O mapa de todos os ativos é global: só o superusuário.
    ("GET", "/api/identificadores"): "mantem_identificadores",
    # Só serve a quem edita identificadores: o superusuário e o perfil Owner.
    ("GET", "/api/identificadores/tipos"): REGISTRA,
    ("GET", "/api/ativos/planilha"): "le_inventario",
    ("POST", "/api/ativos/planilha/simulacao"): "importa_varredura",
    ("POST", "/api/ativos/planilha/{iid}/aplicacao"): "importa_varredura",
    ("GET", "/api/ativos/planilha/importacoes"): "importa_varredura",
    ("GET", "/api/ativos/planilha/{iid}/relatorio"): "importa_varredura",
    ("POST", "/api/importacoes-da-varredura"): "importa_varredura",
    ("GET", "/api/importacoes-da-varredura"): "importa_varredura",
    ("GET", "/api/importacoes-da-varredura/{iid}"): "importa_varredura",
    ("POST", "/api/importacoes-da-varredura/{iid}/aplicacao"): "importa_varredura",
    ("GET", "/api/importacoes-da-varredura/{iid}/relatorio"): "importa_varredura",
    ("POST", "/api/importacoes-da-varredura/brutas"): "importa_varredura",
    ("GET", "/api/importacoes-da-varredura/brutas/{iid}"): "importa_varredura",
    (
        "PUT",
        "/api/importacoes-da-varredura/brutas/{iid}/arquivos/{aid}/partes/{numero}",
    ): "importa_varredura",
    ("POST", "/api/importacoes-da-varredura/brutas/{iid}/aplicacao"): "importa_varredura",
    ("GET", "/api/inventario-ia/importacoes/tipos"): "importa_agentes_ia",
    ("POST", "/api/inventario-ia/importacoes"): "importa_agentes_ia",
    ("GET", "/api/inventario-ia/importacoes"): "importa_agentes_ia",
    ("GET", "/api/inventario-ia/painel"): "le_inventario",
    ("GET", "/api/inventario-ia/painel/temas/{tema}"): "le_inventario",
    ("GET", "/api/inventario-ia/consumo/detalhe"): "le_inventario",
    ("GET", "/api/inventario-ia/itens"): "le_inventario",
    ("GET", "/api/inventario-ia/itens/filtros"): "le_inventario",
    ("GET", "/api/inventario-ia/itens/exportacao"): "le_inventario",
    ("GET", "/api/inventario-ia/itens/{chave}"): "le_inventario",
    ("GET", "/api/inventario-ia/alertas"): "le_inventario",
    ("PUT", "/api/inventario-ia/itens/{chave}/responsavel"): "governa_agentes_ia",
    ("POST", "/api/inventario-ia/itens/{chave}/revisoes"): "governa_agentes_ia",
    ("PUT", "/api/inventario-ia/itens/{chave}/desativacao"): "governa_agentes_ia",
    ("GET", "/api/inventario-ia/importacoes/{iid}"): "importa_agentes_ia",
    ("POST", "/api/inventario-ia/importacoes/{iid}/confirmacao"): "importa_agentes_ia",
    ("POST", "/api/inventario-ia/importacoes/{iid}/cancelamento"): "importa_agentes_ia",
    ("POST", "/api/inventario-ia/importacoes/{iid}/ativacao"): "importa_agentes_ia",
    ("PUT", "/api/tecnologias/{tid}/radar"): "define_radar",
    ("PUT", "/api/ativos/{id}/tecnologias"): EDICAO,
    ("POST", "/api/ativos/{id}/excecoes"): EDICAO,
    ("DELETE", "/api/ativos/{id}/excecoes/{eid}"): EDICAO,
    ("GET", "/api/inicio"): PENDENCIAS,
    ("GET", "/api/inicio/minhas-fichas"): PENDENCIAS,
    **{
        ("GET", f"/api/{tela}"): "le_inventario"
        for tela in (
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
    ("PUT", "/api/acessos/{id}"): {"papel": "comum", "versao_vista": None},
    ("PATCH", "/api/acessos/{id}/situacao"): {"ativo": True},
    ("PUT", "/api/acessos/{id}/ativos-do-owner"): {"ativo_ids": [str(uuid4())]},
    ("POST", "/api/acessos/do-diretorio"): {"oid": "fora-do-grupo"},
    ("POST", "/api/dependencias/nao-cadastradas/juncoes"): {
        "nome": "Nome da matriz",
        "principal": "Principal da matriz",
    },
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


def test_os_perfis_semeados_sao_os_da_documentacao(sessao):
    semeados = {
        p.codigo: {b for b in BANDEIRAS if getattr(p, b)}
        for p in sessao.scalars(select(Papel).where(Papel.ativo))
    }
    assert semeados == PERFIS


def test_os_papeis_antigos_ficam_inativos_sem_sumir(sessao):
    antigos = {
        p.codigo: p.ativo
        for p in sessao.scalars(select(Papel).where(Papel.codigo.in_(PAPEIS_ANTIGOS)))
    }
    assert antigos == dict.fromkeys(PAPEIS_ANTIGOS, False)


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


@pytest.mark.parametrize("papel", [*PERFIS, None])
def test_cada_perfil_leva_403_exatamente_onde_falta_a_bandeira(cliente, sessao, papel):
    csrf = apoio.entra(cliente, apoio.usuario_com_papel(sessao, papel))
    erradas = {}
    for (metodo, caminho), regra in sorted(MATRIZ.items()):
        bandeiras = _bandeiras_da_regra(regra)
        if not bandeiras:
            continue
        resposta = cliente.request(
            metodo, _url(caminho), json=CORPOS.get((metodo, caminho), {}), headers=csrf
        )
        pode = papel is not None and bool(bandeiras & PERFIS[papel])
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


# -- 3: as rotas de um ativo, com Owner de verdade (CA-279) ----------------------------

#: Quem altera o ativo: o superusuário e o Owner do ativo, com ou sem o perfil Owner (CA-366),
#: pela conta ligada ou pelo e-mail de login igual ao da pessoa.
PODEM = {"superusuario", "owner_do_ativo", "owner_sem_perfil", "owner_so_pelo_email"}
#: Quem pede sem o perfil Owner; os outros casos pedem com ele.
SEM_PERFIL_DE_OWNER = {"comum", "owner_sem_perfil", "owner_so_pelo_email"}
CASOS = [
    *sorted(PODEM),
    "owner_de_outro_ativo",
    # Os responsáveis são só informação, mesmo com o perfil Owner.
    "tecnico_com_conta",
    "negocio_com_conta",
    "comum",
    "owner_sem_conta",
    "owner_sem_email_nem_conta",
    "homonimo",
]
#: rota -> (método, sufixo). Corpos válidos: a autorização do caso de uso vem depois do
#: corpo, e um 422 de corpo esconderia o 403.
ROTAS_DO_ATIVO = {
    "paisagem": ("PATCH", "paisagem"),
    "registro": ("PUT", "registro"),
    "faltas_da_edicao": ("POST", "registro/faltas"),
    "responsaveis": ("PATCH", "paisagem"),
    "respostas": ("PUT", "respostas/{q}"),
    "funcoes": ("PUT", "funcoes"),
    "hospedagem": ("PUT", "hospedagem"),
    "dependencias": ("PUT", "dependencias"),
    "tecnologias": ("PUT", "tecnologias"),
    "desativacao": ("POST", "desativacao"),
    "classificacao": ("POST", "classificacao"),
    "reclassificacoes": ("POST", "reclassificacoes"),
    "excecoes": ("POST", "excecoes"),
    "revogar_excecao": ("DELETE", "excecoes/{uuid}"),
    "identificadores": ("POST", "identificadores"),
    "ler_identificadores": ("GET", "identificadores"),
    "remover_identificador": ("DELETE", "identificadores/{uuid}"),
    "resolucao": ("POST", "divergencias/x/resolucao"),
    "correcao": ("POST", "divergencias/x/correcao"),
    "uso": ("PUT", "uso"),
    "confirmacao": ("POST", "varredura/confirmacao"),
    "descarte": ("POST", "varredura/descarte"),
    # CA-274: a versão nova da documentação por link.
    "documentacao": ("POST", "documentacao"),
}
#: O que quem pode recebe em cada rota com o corpo de `_corpo`: o caso de uso roda até o fim,
#: ou para no que o corpo não acha (id inventado), nunca na permissão.
ESPERADO_DE_QUEM_PODE: dict[str, int] = {
    "reclassificacoes": 201,
    "identificadores": 201,
    "documentacao": 201,
    # O ativo registrado já saiu da fila: concluir a classificação é conflito.
    "classificacao": 409,
    # Ids inventados pelo corpo: a tecnologia, a exceção e o identificador não existem.
    "excecoes": 404,
    "revogar_excecao": 404,
    "remover_identificador": 404,
    # A divergência `x` não está aberta.
    "resolucao": 409,
    "correcao": 409,
    # Sem sugestão da varredura para confirmar ou descartar.
    "confirmacao": 422,
    "descarte": 422,
}
CLASSIFICACAO = {
    "respostas_do_registro": {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"},
    "modelo_gestao": "ti",
    "produto": {"produto": "nao"},
    "triagem": ["sim", "nao", "nao_sei", "nao"],
}


def _corpo(rota: str, versao: int, quem: str) -> dict | None:
    item = [{"alvo": "resposta", "ref": "s4"}]
    return {
        "paisagem": {"versao": versao, "descricao": "Descrição pela matriz de permissões"},
        "registro": {"versao": versao, "descricao": "Descrição pela matriz de permissões"},
        "faltas_da_edicao": {"versao": versao},
        "responsaveis": {"versao": versao, "responsavel_negocio_id": None},
        "respostas": {"valor": None, "nao_sei": False, "versao": 0},
        "funcoes": {"versao": versao, "funcoes": ["P001"], "funcoes_confirmadas": True},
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
        "classificacao": CLASSIFICACAO,
        "reclassificacoes": CLASSIFICACAO,
        "excecoes": {
            "tecnologia_id": str(uuid4()),
            "valida_ate": date(2030, 1, 1).isoformat(),
            "justificativa": "Exceção pedida pela matriz de permissões",
        },
        "identificadores": {"tipo": "azure_tag_aplicacao", "valor": f"MATRIZ-{quem}"},
        "resolucao": {"assinatura": "x", "justificativa": "Justificativa pela matriz"},
        "correcao": {"opcao": "x"},
        "uso": {"sem_uso_90d": False, "versao": 0},
        "confirmacao": {"versao": versao, "todos": True},
        "descarte": {"versao": versao, "itens": item},
        "documentacao": {"url": "https://wiki.exemplo/manual", "versao_atual": 0},
    }.get(rota)


def _cenario(cliente, sessao, caso: str):
    """Um ativo com Owner e responsáveis, e quem pede, conforme o caso. Devolve a ficha e quem."""
    from app.banco.tabelas_ativos import Ativo

    su = apoio.usuario_com_papel(sessao, "superusuario")
    admin = apoio.entra(cliente, su)
    dono = apoio.usuario_com_papel(sessao, "owner")
    tecnico = apoio.usuario_com_papel(sessao, "owner")
    negocio = apoio.usuario_com_papel(sessao, "owner")
    quem = apoio.usuario_com_papel(
        sessao, "comum" if caso in SEM_PERFIL_DE_OWNER else "owner"
    )
    quem.nome = f"Fulano {uuid4().hex[:6]}"
    sessao.flush()
    p_dono = apoio.pessoa(sessao, usuario=dono)
    if caso == "owner_sem_perfil":
        # O campo Owner aponta para quem pede, que não tem o perfil Owner e edita mesmo assim.
        p_dono = apoio.pessoa(sessao, usuario=quem)
    if caso == "owner_so_pelo_email":
        # A pessoa do Owner tem o e-mail de login de quem pede, sem conta ligada a ela.
        p_dono = apoio.pessoa(sessao, email=quem.email.upper())
    if caso == "owner_sem_email_nem_conta":
        # O Owner tem o nome de quem pede, sem e-mail e sem conta: só o superusuário edita.
        p_dono = apoio.pessoa(sessao, nome=quem.nome, email=None)
    if caso == "owner_sem_conta":
        # O Owner tem o nome de quem pede, mas nenhuma conta ligada.
        p_dono = apoio.pessoa(sessao, nome=quem.nome)
    if caso == "homonimo":
        # O Owner tem o mesmo nome de quem pede, mas é outra conta.
        dono.nome = quem.nome
        p_dono.nome = quem.nome
    ficha = apoio.registrar(cliente, admin)
    a = sessao.get(Ativo, ficha["id"])
    a.owner_id = p_dono.id
    a.responsavel_tecnico_id = apoio.pessoa(sessao, usuario=tecnico).id
    a.responsavel_negocio_id = apoio.pessoa(sessao, usuario=negocio).id
    if caso == "owner_de_outro_ativo":
        outro = apoio.registrar(cliente, admin)
        sessao.get(Ativo, outro["id"]).owner_id = apoio.pessoa(sessao, usuario=quem).id
    sessao.flush()
    ficha = cliente.get(f"/api/ativos/{ficha['id']}").json()
    pede = {
        "superusuario": su,
        "owner_do_ativo": dono,
        "tecnico_com_conta": tecnico,
        "negocio_com_conta": negocio,
    }.get(caso, quem)
    return ficha, pede


@pytest.mark.parametrize("caso", CASOS)
@pytest.mark.parametrize("rota", ROTAS_DO_ATIVO)
def test_rota_do_ativo_so_para_superusuario_e_owner(cliente, sessao, rota, caso):
    ficha, pede = _cenario(cliente, sessao, caso)
    livre = next(
        p["id"] for c in ficha["camadas"] for p in c["perguntas"] if not p["motivo_da_dispensa"]
    )
    limpar_todos()
    csrf = apoio.entra(cliente, pede)
    metodo, sufixo = ROTAS_DO_ATIVO[rota]
    caminho = sufixo.replace("{q}", livre).replace("{uuid}", str(uuid4()))
    resposta = cliente.request(
        metodo,
        f"/api/ativos/{ficha['id']}/{caminho}",
        json=_corpo(rota, ficha["versao"], caso),
        headers=csrf,
    )
    if caso in PODEM:
        assert resposta.status_code == ESPERADO_DE_QUEM_PODE.get(rota, 200), resposta.text
    else:
        assert resposta.status_code == 403, resposta.text
        assert "Só o Owner deste ativo" in resposta.json()["detalhe"]


@pytest.mark.parametrize("caso", CASOS)
def test_evidencia_so_para_superusuario_e_owner(cliente, sessao, caso):
    ficha, pede = _cenario(cliente, sessao, caso)
    limpar_todos()
    csrf = apoio.entra(cliente, pede)
    resposta = cliente.post(
        f"/api/ativos/{ficha['id']}/evidencias",
        data={"pergunta_id": "i10"},
        files={"arquivo": ("x.txt", b"conteudo", "text/plain")},
        headers=csrf,
    )
    assert (resposta.status_code == 403) == (caso not in PODEM), resposta.text


@pytest.mark.parametrize("caso", CASOS)
def test_arquivo_da_documentacao_so_para_superusuario_e_owner(cliente, sessao, caso):
    """CA-274: a permissão vem antes do tipo do arquivo e da versão."""
    ficha, pede = _cenario(cliente, sessao, caso)
    limpar_todos()
    csrf = apoio.entra(cliente, pede)
    resposta = cliente.post(
        f"/api/ativos/{ficha['id']}/documentacao/arquivo",
        data={"versao_atual": "0"},
        files={"arquivo": ("x.txt", b"conteudo", "text/plain")},
        headers=csrf,
    )
    assert (resposta.status_code == 403) == (caso not in PODEM), resposta.text


@pytest.mark.parametrize("caso", CASOS)
def test_ca280_registrar_e_escolher_so_superusuario_e_perfil_owner(cliente, sessao, caso):
    _ficha, pede = _cenario(cliente, sessao, caso)
    limpar_todos()
    csrf = apoio.entra(cliente, pede)
    # Registra quem tem a bandeira `registra_ativo`, sem olhar os ativos de que é Owner.
    registra = caso not in SEM_PERFIL_DE_OWNER
    corpo = apoio.corpo_do_registro()
    if caso != "superusuario":
        # Quem tem o perfil Owner registra em nome próprio: o Owner vem da conta.
        corpo.pop("owner_id")
    registro = cliente.post("/api/ativos", json=corpo, headers=csrf)
    sugestoes = cliente.get("/api/organizacao/sugestoes-de-pessoa", headers=csrf)
    tipos = cliente.get("/api/identificadores/tipos", headers=csrf)
    owners = cliente.get("/api/pessoas/owners", headers=csrf)
    eu = cliente.get("/api/eu").json()
    assert (registro.status_code == 201) == registra, registro.text
    assert (sugestoes.status_code == 200) == registra, sugestoes.text
    assert (tipos.status_code == 200) == registra, tipos.text
    assert (owners.status_code == 200) == registra, owners.text
    assert eu["bandeiras"]["registra_ativo"] == registra
