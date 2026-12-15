"""O ativo tem só o que o modal de registro pergunta: catálogo, ficha, selo e Impacto."""

from datetime import date

import pytest
from sqlalchemy import select

from app.banco.tabelas_ativos import Dependencia
from app.banco.tabelas_vocabulario import Pergunta
from app.dominio.perguntas import (
    PERGUNTAS_DO_REGISTRO,
    ContextoDoAtivo,
    Dispensa,
    obrigatorias,
    opcionais,
)
from app.dominio.perguntas import Pergunta as PerguntaDoCatalogo
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

#: Perguntas com destino `ficha` que o modal não grava, aprovadas pelo dono do produto.
#: Vazia: entrar uma pergunta aqui pede decisão registrada em PENDENCIAS.md.
EXCECOES_APROVADAS: frozenset[str] = frozenset()


def test_ca1_toda_pergunta_da_ficha_e_gravada_pelo_registro(sessao):  # noqa: F811
    da_ficha = set(sessao.scalars(select(Pergunta.id).where(Pergunta.destino == "ficha")))

    fora_do_registro = da_ficha - set(PERGUNTAS_DO_REGISTRO) - EXCECOES_APROVADAS

    assert not fora_do_registro, (
        f"Perguntas na ficha que o modal de registro não grava: {sorted(fora_do_registro)}. "
        "Retire-as (destino 'retirada') ou aprove a exceção."
    )


def test_ca1_a_lista_do_registro_so_tem_pergunta_da_ficha(sessao):  # noqa: F811
    destinos = dict(sessao.execute(select(Pergunta.id, Pergunta.destino)).all())

    assert {p: destinos.get(p) for p in PERGUNTAS_DO_REGISTRO} == dict.fromkeys(
        PERGUNTAS_DO_REGISTRO, "ficha"
    )


def test_ca1_nenhuma_pergunta_fica_restrita(sessao):  # noqa: F811
    """As restritas saem com o resto: só o superusuário as via, e o modal não as faz."""
    restritas = set(sessao.scalars(select(Pergunta.id).where(Pergunta.destino == "restrita")))

    assert restritas == set()


def _do_catalogo(pid: str, nivel: str, destino: str = "ficha", **extra) -> PerguntaDoCatalogo:
    return PerguntaDoCatalogo(
        id=pid, camada=3, secao="donos", texto=pid, nivel=nivel, destino=destino, **extra
    )


#: Os níveis antigos de propósito: a profundidade não decide mais nada.
CATALOGO = (
    _do_catalogo("d1", "intermediaria", opcional_na_basica=True),
    _do_catalogo("o2", "intermediaria"),
    _do_catalogo("o3", "intermediaria"),
    _do_catalogo("i10", "profunda"),
    _do_catalogo("i8", "profunda", dispensas=(Dispensa("natureza", "componente", "componente"),)),
    _do_catalogo(
        "s4", "intermediaria", dispensas=(Dispensa("natureza", "componente", "componente"),)
    ),
    _do_catalogo("i5", "profunda", destino="retirada"),
    _do_catalogo("d2", "profunda", destino="retirada", opcional_na_basica=True),
)

_ids = lambda perguntas: {p.id for p in perguntas}  # noqa: E731


@pytest.mark.parametrize("profundidade", ["basica", "intermediaria", "profunda", None])
@pytest.mark.parametrize("criticidade", ["Baixa", "Alta", "Crítica", None])
def test_ca4_o_que_se_pede_e_o_do_modal_em_qualquer_profundidade(profundidade, criticidade):
    ctx = ContextoDoAtivo(
        natureza="desenvolvida", profundidade=profundidade, criticidade=criticidade
    )

    assert _ids(obrigatorias(CATALOGO, ctx)) == {"d1", "o2", "s4"}
    assert _ids(opcionais(CATALOGO, ctx)) == {"o3", "i8", "i10"}


def test_ca4_a_dispensa_continua_valendo():
    ctx = ContextoDoAtivo(natureza="componente", profundidade="profunda", criticidade="Alta")

    assert _ids(obrigatorias(CATALOGO, ctx)) == {"d1", "o2"}
    assert _ids(opcionais(CATALOGO, ctx)) == {"o3", "i10"}


#: Triagens que dão cada profundidade (§6.2), da Básica à Profunda.
TRIAGENS = {
    "basica": ["nao", "sim", "nao", "nao"],
    "intermediaria": ["nao", "sim", "sim", "nao"],
    "profunda": ["sim", "sim", "sim", "nao"],
}
RESPOSTAS_DO_MODAL = [
    {"pergunta_id": "o2", "valor": "Equipe interna da Aegea"},
    {"pergunta_id": "i10", "valor": "Sim"},
    {"pergunta_id": "s4", "valor": "SSO pelo Microsoft Entra ID"},
]


def _pendentes(ficha) -> set[str]:
    return {p["chave"] for p in ficha["pendencias"] if p["tipo"] == "pergunta"}


def _relida(http, ficha) -> dict:
    """A ficha lida de novo depois do registro: a pendência não pode ser só da resposta do POST."""
    r = http.get(f"/api/ativos/{ficha['id']}")
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("profundidade", TRIAGENS)
@pytest.mark.parametrize("criticidade", ["Baixa", "Crítica"])
def test_ca2_o_registro_completo_nao_deixa_pergunta_pendente(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    profundidade,
    criticidade,
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    f = apoio.registrar(
        cliente,
        csrf,
        triagem=TRIAGENS[profundidade],
        criticidade=criticidade,
        respostas_da_ficha=RESPOSTAS_DO_MODAL,
        sem_dados=True,
    )

    # A criticidade ainda eleva a profundidade gravada (até a rodada 2); o que se pede não muda.
    assert _pendentes(f) == set()
    assert _pendentes(_relida(cliente, f)) == set()


@pytest.mark.parametrize("falta", ["o2", "s4"])
def test_ca2_sem_a_obrigatoria_do_modal_a_pendencia_aparece(cliente, sessao, falta):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    f = apoio.registrar(
        cliente,
        csrf,
        respostas_da_ficha=[r for r in RESPOSTAS_DO_MODAL if r["pergunta_id"] != falta],
        sem_dados=True,
    )

    assert falta in _pendentes(f)
    assert falta in _pendentes(_relida(cliente, f))


def test_p113_sem_a_documentacao_nao_ha_pendencia(cliente, sessao):  # noqa: F811
    """A i10 é opcional do registro (P113): sem ela, a ficha fica sem pendência."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    f = apoio.registrar(
        cliente,
        csrf,
        respostas_da_ficha=[r for r in RESPOSTAS_DO_MODAL if r["pergunta_id"] != "i10"],
        sem_dados=True,
    )

    assert _pendentes(f) == set()
    assert _pendentes(_relida(cliente, f)) == set()


def test_ca3_tecnologias_de_base_ficam_fora_da_completude(cliente, sessao):  # noqa: F811
    """O modal não pergunta tecnologias: por padrão elas não viram pendência nem contam."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    f = apoio.registrar(
        cliente, csrf, hospedagens=["azure"], respostas_da_ficha=RESPOSTAS_DO_MODAL, sem_dados=True
    )

    for ficha in (f, _relida(cliente, f)):
        assert "tecnologias" not in {p["chave"] for p in ficha["pendencias"]}
        assert {c["chave"]: c["situacao"] for c in ficha["camada_1"]}["tecnologias"] == "na"


def _impacto(http, ativo_id) -> dict:
    r = http.get(f"/api/impacto/{ativo_id}")
    assert r.status_code == 200, r.text
    return r.json()


def _afetados(impacto) -> set[str]:
    return {x["id"] for chave in ("param", "degradam", "possiveis") for x in impacto[chave]}


@pytest.mark.parametrize("tipo", ["infra", "para"])
def test_ca5_o_impacto_ignora_o_declarado_nas_secoes_d2_e_d3(cliente, sessao, tipo):  # noqa: F811
    """A d2 e a d3 saíram: a ligação ainda é aceita e guardada, mas não derruba ninguém."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf)
    b = apoio.registrar(cliente, csrf)
    # infra: a depende de b (fonte ficha:d2); para: b para junto com a... declarado em a (ficha:d3).
    origem, destino = (b, a) if tipo == "infra" else (a, b)
    r = cliente.put(
        f"/api/ativos/{a['id']}/dependencias",
        json={
            "versao": a["versao"],
            "ligacoes": [{"tipo": tipo, "origem_id": origem["id"], "destino_id": destino["id"]}],
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text

    assert destino["id"] not in _afetados(_impacto(cliente, origem["id"]))


def test_ca5_o_impacto_conta_a_ferramenta_do_registro(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    plataforma = apoio.registrar(cliente, csrf, hospedagens=["saas"])
    painel = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "d"},
            ferramenta_id=plataforma["id"],
            produto={},
        ),
        headers=csrf,
    )
    assert painel.status_code == 201, painel.text

    assert [x["id"] for x in _impacto(cliente, plataforma["id"])["param"]] == [painel.json()["id"]]


def test_ca5_a_infra_da_varredura_confirmada_continua_no_impacto(cliente, sessao):  # noqa: F811
    """Confirmar não apaga de onde veio: a ligação segue com a fonte da varredura."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf)
    b = apoio.registrar(cliente, csrf)
    sugerida = Dependencia(
        origem_id=b["id"],
        destino_id=a["id"],
        tipo="infra",
        situacao="ativa",
        fonte="varredura:databricks",
        declarada_no_ativo=a["id"],
        a_confirmar=True,
        varredura_em=date(2026, 12, 1),
    )
    sessao.add(sugerida)
    sessao.flush()
    ficha = cliente.get(f"/api/ativos/{a['id']}").json()

    r = cliente.post(
        f"/api/ativos/{a['id']}/varredura/confirmacao",
        json={
            "versao": ficha["versao"],
            "itens": [{"alvo": "dependencia", "ref": str(sugerida.id)}],
        },
        headers=csrf,
    )

    assert r.status_code == 200, r.text
    sessao.refresh(sugerida)
    assert (sugerida.a_confirmar, sugerida.fonte) == (False, "varredura:databricks")
    assert a["id"] in {x["id"] for x in _impacto(cliente, b["id"])["param"]}
