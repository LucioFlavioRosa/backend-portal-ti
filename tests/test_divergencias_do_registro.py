"""A prévia das divergências na revisão do registro (P114): a mesma regra da ficha."""

from uuid import uuid4

from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

ROTA = "/api/registro/divergencias"
#: Pergunta 1 da triagem em "não" com criticidade Alta: a divergência do teste de 14/12/2026.
SEM_PROCESSO_CRITICO = ["nao", "sim", "nao", "nao"]
CAMPOS_DA_PREVIA = (
    "triagem",
    "criticidade",
    "tolerancia",
    "modelo_gestao",
    "hospedagens",
    "respostas_da_ficha",
    "ligacoes",
    "sem_dados",
)


def _previa(http, csrf, **corpo) -> list[dict]:
    r = http.post(ROTA, json=corpo, headers=csrf)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_previa_mostra_o_que_a_ficha_abre_depois_do_envio(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(
        triagem=SEM_PROCESSO_CRITICO, criticidade="Alta", tolerancia="Até 4 horas"
    )
    previa = _previa(cliente, csrf, **{k: corpo[k] for k in CAMPOS_DA_PREVIA if k in corpo})
    ficha = apoio.registrar(
        cliente, csrf, triagem=SEM_PROCESSO_CRITICO, criticidade="Alta", tolerancia="Até 4 horas"
    )

    assert [d["id"] for d in previa] == ["tri0"]
    assert previa[0]["descricao"] == (
        "A pergunta “Ele sustenta um processo crítico do negócio?” está como Não, "
        "mas a criticidade registrada é Alta."
    )
    assert [o["rotulo"] for o in previa[0]["opcoes_de_correcao"]] == [
        "Mudar a resposta da pergunta 1 da triagem para Sim",
        "Corrigir criticidade para Média",
    ]
    assert [(d["id"], d["descricao"]) for d in previa] == [
        (d["id"], d["descricao"]) for d in ficha["divergencias"]
    ]


def test_sem_conflito_a_previa_vem_vazia(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert (
        _previa(
            cliente,
            csrf,
            triagem=["sim", "nao", "nao", "nao"],
            criticidade="Alta",
            tolerancia="Até 4 horas",
        )
        == []
    )


def test_a_triagem_ainda_sem_resposta_nao_diverge(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _previa(cliente, csrf, triagem=[None, None, None, None], criticidade="Alta") == []


def test_criticidade_e_tolerancia_que_nao_combinam(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    previa = _previa(
        cliente,
        csrf,
        triagem=["sim", "nao", "nao", "nao"],
        criticidade="Alta",
        tolerancia="Até 3 dias",
    )
    assert [d["id"] for d in previa] == ["crit-tol"]


def test_o_mesmo_sistema_nos_dois_sentidos_conta_uma_vez(cliente, sessao):  # noqa: F811
    """A pergunta 4 da triagem diverge com 5 ou mais sistemas distintos (§8.1)."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    um = str(uuid4())
    ligacoes = [
        {"sentido": "envia", "destino_id": um},
        {"sentido": "recebe", "destino_id": um},
        *({"sentido": "envia", "destino_externo": f"Sistema {n}"} for n in range(3)),
        {"sentido": "recebe", "destino_externo": " sistema 0 "},
    ]
    corpo = {"triagem": ["nao", "nao", "nao", "nao"], "ligacoes": ligacoes}
    assert _previa(cliente, csrf, **corpo) == []
    corpo["ligacoes"].append({"sentido": "envia", "destino_externo": "Sistema 4"})
    assert [d["id"] for d in _previa(cliente, csrf, **corpo)] == ["tri3"]
    assert _previa(cliente, csrf, **corpo, sem_dados=True) == []
