"""Telas do README de refinamento de campos, PR 8 (seção 9.2)."""

# ruff: noqa: F401, F811

from sqlalchemy import select

from app.banco.tabelas_vocabulario import Funcao
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao


def _ids(r) -> set[str]:
    return {x["id"] for x in r.json()["resultados"]}


def test_busca_acha_pela_funcao_e_nao_pela_area(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    funcao = sessao.scalars(select(Funcao).order_by(Funcao.ordem)).first()
    pela_funcao = apoio.registrar(cliente, csrf, funcoes=[funcao.id])
    r = cliente.get("/api/busca", params={"q": funcao.nome})
    assert pela_funcao["id"] in _ids(r)
    assert all("area" not in x for x in r.json()["resultados"])


def test_plataforma_mostra_o_painel_e_o_app_low_code_da_ferramenta(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    area = apoio.area(sessao).id
    plataforma = apoio.registrar(cliente, csrf, area)
    painel = apoio.registrar(
        cliente,
        csrf,
        area,
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "d"},
        ferramenta_id=plataforma["id"],
        produto={},
    )
    app = apoio.registrar(
        cliente,
        csrf,
        area,
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "e", "quem": "area"},
        ferramenta_id=plataforma["id"],
    )
    d = cliente.get("/api/tech-for-tech/plataformas").json()
    [p] = [x for x in d["plataformas"] if x["id"] == plataforma["id"]]
    itens = {i["id"] for g in p["grupos"] for i in g["itens"]}
    assert {painel["id"], app["id"]} <= itens


def test_componente_fica_fora_da_sobreposicao_e_da_lacuna(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    funcao = sessao.scalars(select(Funcao).order_by(Funcao.ordem)).first()
    componente = apoio.registrar(
        cliente,
        csrf,
        apoio.area(sessao).id,
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "g"},
        areas=[],
        produto={},
    )
    from app.banco.tabelas_ativos import AtivoFuncao

    sessao.add(AtivoFuncao(ativo_id=componente["id"], funcao_id=funcao.id))
    sessao.flush()
    d = cliente.get("/api/capabilities").json()
    no_mapa = [
        f for b in d["blocos"] for g in b["grupos"] for f in g["funcoes"] if f["id"] == funcao.id
    ]
    assert componente["id"] not in no_mapa[0]["ativos"]
    assert componente["id"] in d["componentes"]


def test_descontinuar_com_motivo_e_substituto_vai_ao_historico(cliente, sessao):
    from app.banco.tabelas_ativos import AtivoEvento

    csrf = apoio.entra_com_papel(cliente, sessao)
    area = apoio.area(sessao).id
    velho = apoio.registrar(cliente, csrf, area)
    novo = apoio.registrar(cliente, csrf, area)
    r = cliente.post(
        f"/api/ativos/{velho['id']}/desativacao",
        json={
            "versao": velho["versao"],
            "motivo": "Contrato encerrado",
            "substituido_por": novo["id"],
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    [e] = sessao.scalars(
        select(AtivoEvento).where(
            AtivoEvento.ativo_id == velho["id"], AtivoEvento.tipo == "desativado"
        )
    ).all()
    assert "Contrato encerrado" in e.texto and novo["nome"] in e.texto
    assert e.dados["substituido_por"] == novo["id"]


def test_substituto_precisa_estar_em_uso_e_ser_outro(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf, apoio.area(sessao).id)
    r = cliente.post(
        f"/api/ativos/{a['id']}/desativacao",
        json={"versao": a["versao"], "substituido_por": a["id"]},
        headers=csrf,
    )
    assert r.status_code == 422


def test_substituto_a_confirmar_nao_vale(cliente, sessao):
    """Revisão do Codex: a tela oferece só a base em uso, e o back recusa o resto."""
    from app.banco.tabelas_ativos import Ativo

    csrf = apoio.entra_com_papel(cliente, sessao)
    area = apoio.area(sessao).id
    velho = apoio.registrar(cliente, csrf, area)
    incerto = apoio.registrar(cliente, csrf, area)
    sessao.get(Ativo, incerto["id"]).situacao = "confirmar"
    sessao.flush()
    r = cliente.post(
        f"/api/ativos/{velho['id']}/desativacao",
        json={"versao": velho["versao"], "substituido_por": incerto["id"]},
        headers=csrf,
    )
    assert r.status_code == 422, r.text


def test_responsavel_precisa_de_email(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf, apoio.area(sessao).id)
    so_nome = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": a["versao"], "responsavel_tecnico_informado": {"nome": "Equipe Externa"}},
        headers=csrf,
    )
    assert so_nome.status_code == 422
    assert "e-mail" in so_nome.json()["detalhe"]
    sem_email = apoio.pessoa(sessao, email=None)
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": a["versao"], "responsavel_negocio_id": str(sem_email.id)},
        headers=csrf,
    )
    assert r.status_code == 422
    # D20: nem o superusuário grava pessoa por nome e e-mail digitados (lista ou diretório).
    digitada = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={
            "versao": a["versao"],
            "responsavel_tecnico_informado": {
                "nome": "Pessoa Nova",
                "email": "pessoa.nova@exemplo.invalid",
            },
        },
        headers=csrf,
    )
    assert digitada.status_code == 422, digitada.text
    assert digitada.json()["campo"] == "responsavel_tecnico"
    da_lista = apoio.pessoa(sessao)
    com_email = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={
            "versao": a["versao"],
            "responsavel_tecnico_informado": {"nome": da_lista.nome, "email": da_lista.email},
        },
        headers=csrf,
    )
    assert com_email.status_code == 200, com_email.text
