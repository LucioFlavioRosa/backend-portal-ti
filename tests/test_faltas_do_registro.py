"""FN-1 pela rota: todas as faltas, o "Não sei" nos campos e a pré-checagem (CA-302 a CA-310).

`POST /api/registro/faltas` e `POST /api/ativos` chamam a mesma regra: para o mesmo corpo, as
mesmas faltas, e a pré-checagem não grava nada.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.banco.tabelas_ativos import Ativo
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_registro_unico import _dono_comum


def _ativos(sessao) -> int:  # noqa: F811
    return sessao.scalar(select(func.count()).select_from(Ativo))


def _sem(corpo: dict, *campos: str) -> dict:
    return {k: v for k, v in corpo.items() if k not in campos}


def _corpos(sessao) -> dict[str, dict]:  # noqa: F811
    """Uma tabela de corpos: nenhuma falta, uma, várias, e com "Não sei" no lugar do valor."""
    base = apoio.corpo_do_registro(_sessao=sessao)
    sem_quase_nada = {
        **_sem(
            base,
            "familia",
            "natureza_declarada",
            "torre_id",
            "n2_id",
            "lider_da_torre_id",
            "responsavel_tecnico_id",
            "criticidade",
            "tolerancia",
            "funcoes",
            "acesso_canal",
            "hospedagens",
        ),
        "bp_nao_se_aplica": False,
        "responsavel_negocio_nao_se_aplica": False,
        "modelo_gestao": None,
    }
    tudo_em_nao_sei = {
        **sem_quase_nada,
        "bp_nao_se_aplica": True,
        "responsavel_negocio_nao_se_aplica": True,
        "modelo_gestao": "ns",
        "campos_nao_sei": [
            "familia",
            "natureza_declarada",
            "torre",
            "responsavel_tecnico",
            "criticidade",
            "tolerancia",
            "funcoes",
            "acesso_canal",
            "onde_roda",
        ],
    }
    return {
        "completo": base,
        "sem-familia": {**base, "familia": None},
        "sem-quase-nada": sem_quase_nada,
        "tudo-em-nao-sei": tudo_em_nao_sei,
        # A régua e o produto digital também entram na lista, antes dos dados do modal.
        "regua-incompleta": {
            **base,
            "respostas_do_registro": {"campo": "nao", "fornecedor": "Fornecedor X"},
            "familia": None,
        },
        # Construído pela TI: a natureza pede o produto digital.
        "sem-produto": {
            **base,
            "respostas_do_registro": {
                **base["respostas_do_registro"],
                "uso": "e",
                "quem": "ti",
            },
            "produto": {},
        },
        "gestao-desconhecida": {**base, "modelo_gestao": "nao-existe"},
    }


FALTAS_ESPERADAS = {
    "completo": [],
    "sem-familia": ["familia"],
    "sem-quase-nada": [
        "familia",
        "natureza_declarada",
        "torre",
        "responsavel_tecnico",
        "bp",
        "responsavel_negocio",
        "criticidade",
        "tolerancia",
        "funcoes",
        "modelo_gestao",
        "acesso_canal",
        "onde_roda",
    ],
    "tudo-em-nao-sei": [],
    "regua-incompleta": ["respostas_do_registro", "familia"],
    "sem-produto": ["produto"],
    "gestao-desconhecida": ["modelo_gestao"],
}


@pytest.mark.parametrize("caso", list(FALTAS_ESPERADAS))
def test_ca310_ca302_a_pre_checagem_da_as_mesmas_faltas_do_envio_e_nao_grava(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    caso,
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = _corpos(sessao)[caso]
    antes = _ativos(sessao)

    previa = cliente.post("/api/registro/faltas", json=corpo, headers=csrf)

    assert previa.status_code == 200, previa.text
    faltas = previa.json()["faltas"]
    assert [f["campo"] for f in faltas] == FALTAS_ESPERADAS[caso]
    assert _ativos(sessao) == antes

    envio = cliente.post("/api/ativos", json=corpo, headers=csrf)
    if not faltas:
        assert envio.status_code == 201, envio.text
        return
    assert envio.status_code == 422, envio.text
    corpo_do_erro = envio.json()
    assert (corpo_do_erro["detalhe"], corpo_do_erro["campo"]) == (
        faltas[0]["detalhe"],
        faltas[0]["campo"],
    )
    assert corpo_do_erro.get("faltas", faltas) == faltas
    assert _ativos(sessao) == antes


def test_ca310_o_perfil_owner_nao_tem_falta_de_owner(cliente, sessao):  # noqa: F811
    dono = _dono_comum(cliente, sessao)
    corpo = {**apoio.corpo_do_registro(), "owner_id": None}
    r = cliente.post("/api/registro/faltas", json=corpo, headers=dono)
    assert r.status_code == 200, r.text
    assert r.json()["faltas"] == []


def test_ca303_valor_e_nao_sei_no_mesmo_campo_e_422_com_o_campo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(campos_nao_sei=["familia"])
    for rota in ("/api/registro/faltas", "/api/ativos"):
        r = cliente.post(rota, json=corpo, headers=csrf)
        assert r.status_code == 422, r.text
        assert r.json()["campo"] == "familia"
        assert "não os dois" in r.json()["detalhe"]


def test_ca303_codigo_fora_da_lista_e_422(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(campos_nao_sei=["cor_favorita"]),
        headers=csrf,
    )
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "campos_nao_sei"


@pytest.mark.parametrize("codigo", ["nome", "descricao", "situacao", "produto", "owner"])
def test_ca304_campo_que_nao_aceita_nao_sei_e_422_com_o_campo(cliente, sessao, codigo):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(campos_nao_sei=[codigo]), headers=csrf
    )
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == codigo


def test_ca303_o_registro_grava_as_marcas_e_a_ficha_conta_cada_uma(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = {
        **_sem(apoio.corpo_do_registro(), "familia", "criticidade", "hospedagens"),
        "campos_nao_sei": ["onde_roda", "familia", "criticidade"],
    }

    r = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert r.status_code == 201, r.text
    ficha = r.json()
    a = sessao.get(Ativo, ficha["id"])
    assert a.campos_nao_sei == ["familia", "criticidade", "onde_roda"]
    # A triagem não ocupa o lugar de quem disse "Não sei" na criticidade.
    assert a.criticidade is None
    assert ficha["paisagem"]["hospedagens"] == ["confirmar"]
    situacoes = {c["chave"]: c["situacao"] for c in ficha["camada_1"]}
    assert {situacoes[c] for c in ("familia", "criticidade", "onde_roda")} == {"nao_sei"}
    textos = {p["chave"]: p["texto"] for p in ficha["pendencias"] if p["tipo"] == "campo"}
    assert textos["familia"] == "Não sei: Família do produto"
    assert textos["onde_roda"] == "Não sei: Onde roda"


def test_ca303_a_heranca_de_onde_roda_vence_a_marca(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf, hospedagens=["azure"])
    respostas = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "mesmo"}
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(respostas_do_registro=respostas, campos_nao_sei=["onde_roda"]),
        headers=csrf,
    )
    assert r.status_code == 201, r.text
    assert r.json()["paisagem"]["hospedagens"] == ["azure"]
    assert sessao.get(Ativo, r.json()["id"]).campos_nao_sei == []


def test_ca306_torre_em_nao_sei_dispensa_lider_e_n2_e_conta_uma_pendencia(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = {
        **_sem(apoio.corpo_do_registro(), "torre_id", "n2_id", "lider_da_torre_id"),
        "campos_nao_sei": ["torre"],
    }
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert r.status_code == 201, r.text
    situacoes = {c["chave"]: c["situacao"] for c in r.json()["camada_1"]}
    assert (situacoes["torre"], situacoes["lider_da_torre"], situacoes["n2"]) == (
        "nao_sei",
        "na",
        "na",
    )
    campos = [p["chave"] for p in r.json()["pendencias"] if p["tipo"] == "campo"]
    assert "torre" in campos and "n2" not in campos and "lider_da_torre" not in campos


def test_ca309_o_banco_recusa_codigo_fora_da_lista_e_repetido(sessao):  # noqa: F811
    a = apoio.registrar_como_carga(sessao)
    assert sessao.get(Ativo, a["id"]).campos_nao_sei == []
    for marcas in ("{cor_favorita}", "{familia,familia}"):
        with pytest.raises(IntegrityError), sessao.begin_nested():
            sessao.execute(
                text("update ativo set campos_nao_sei = :m where id = :i"),
                {"m": marcas, "i": a["id"]},
            )


def test_ca308_responder_tira_a_marca_e_a_pendencia_e_o_selo_conta_igual(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = {
        **_sem(apoio.corpo_do_registro(), "familia", "funcoes"),
        "campos_nao_sei": ["familia", "funcoes"],
    }
    ficha = cliente.post("/api/ativos", json=corpo, headers=csrf).json()
    pendentes = {p["chave"]: p["texto"] for p in ficha["pendencias"]}
    assert pendentes["familia"] == "Não sei: Família do produto"
    assert pendentes["funcoes"].startswith("Não sei: ")
    # O selo fica bloqueado pelo mesmo número de pendências (§12.1).
    assert str(len(ficha["pendencias"])) in ficha["selo"]["bloqueio"]

    # Com a marca, a lista vazia de funções passa; com uma função, a marca sai.
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/funcoes",
        json={"versao": ficha["versao"], "funcoes": [], "funcoes_confirmadas": True},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/funcoes",
        json={"versao": r.json()["versao"], "funcoes": ["P001"], "funcoes_confirmadas": True},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": r.json()["versao"], "familia": "SAP"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    depois = r.json()
    assert {"familia", "funcoes"}.isdisjoint(p["chave"] for p in depois["pendencias"])
    assert sessao.get(Ativo, ficha["id"]).campos_nao_sei == []
    assert len(depois["pendencias"]) == len(ficha["pendencias"]) - 2


def test_ca308_pergunta_com_nao_sei_vira_nao_sei_na_pendencia(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(
        cliente, csrf, respostas_da_ficha=[{"pergunta_id": "o2", "nao_sei": True}]
    )
    [o2] = [p for p in ficha["pendencias"] if p["chave"] == "o2"]
    assert o2["texto"].startswith("Não sei: ")


def test_ca308_responder_a_empresa_terceira_tira_a_marca(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    suporte = {"pergunta_id": "o2", "valor": "Fornecedor do produto"}
    ficha = apoio.registrar(
        cliente, csrf, respostas_da_ficha=[suporte], campos_nao_sei=["empresa_terceira"]
    )
    assert sessao.get(Ativo, ficha["id"]).campos_nao_sei == ["empresa_terceira"]
    o2 = sessao.execute(
        text("select versao from resposta where ativo_id = :a and pergunta_id = 'o2'"),
        {"a": ficha["id"]},
    ).scalar_one()
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/respostas/o2",
        json={**suporte, "complemento": "Empresa X", "versao": o2},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    sessao.expire_all()
    assert sessao.get(Ativo, ficha["id"]).campos_nao_sei == []
    assert "empresa_terceira" not in {p["chave"] for p in r.json()["pendencias"]}
