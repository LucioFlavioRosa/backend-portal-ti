"""Juntar e separar nomes na tela "Ligações sem cadastro", pela API (CA-424 a CA-426)."""

# ruff: noqa: F811

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.banco.tabelas_ativos import Dependencia, MesmoSistema
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_ligacoes_fora_do_inventario import ROTA, _citar, _lista

JUNCOES = f"{ROTA}/juncoes"


@pytest.fixture
def adm(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao)


def _juntar(cliente, adm, nome: str, principal: str):
    return cliente.post(JUNCOES, json={"nome": nome, "principal": principal}, headers=adm)


def _linhas(cliente, s: str) -> list[dict]:
    """As linhas da tela com os nomes deste teste (o sufixo `s`)."""
    return [x for x in _lista(cliente) if x["chave"].endswith(s)]


@pytest.fixture
def dois_nomes(cliente, sessao, adm):
    """Três ativos: `a` cita os dois nomes, `b` só o antigo e `c` só o velho."""
    s = apoio.sufixo()
    a, b, c = (apoio.registrar(cliente, adm) for _ in range(3))
    _citar(sessao, a, f"Folha Antiga {s}", "recebe")
    _citar(sessao, a, f"Folha Velha {s}", "envia")
    _citar(sessao, b, f"Folha Antiga {s}", "recebe")
    _citar(sessao, c, f"folha velha {s}", "envia")
    return s, (a, b, c)


def test_ca424_juntar_mostra_uma_linha_so_com_ativos_distintos(cliente, adm, dois_nomes):
    s, (a, _, _) = dois_nomes
    assert len(_linhas(cliente, s)) == 2

    r = _juntar(cliente, adm, f"FOLHA  VELHA {s}", f"Folha Antiga {s}")
    assert r.status_code == 201, r.text
    juncao = r.json()
    assert (juncao["nome"], juncao["principal"]) == (f"folha velha {s}", f"folha antiga {s}")

    (linha,) = _linhas(cliente, s)
    assert (linha["chave"], linha["nome"]) == (f"folha antiga {s}", f"Folha Antiga {s}")
    assert linha["n_ativos"] == 3
    assert len(linha["ativos"]) == 3
    assert next(x for x in linha["ativos"] if x["id"] == a["id"])["sentidos"] == [
        "envia",
        "recebe",
    ]
    assert linha["juntados"] == [
        {"id": juncao["id"], "chave": f"folha velha {s}", "nome": f"Folha Velha {s}"}
    ]


def test_ca424_ca425_guarda_quem_juntou_e_quem_separou(cliente, sessao, dois_nomes):
    s, _ = dois_nomes
    quem_junta = apoio.usuario_com_papel(sessao, "superusuario")
    juncao = _juntar(
        cliente, apoio.entra(cliente, quem_junta), f"Folha Velha {s}", f"Folha Antiga {s}"
    ).json()
    registro = sessao.get(MesmoSistema, UUID(juncao["id"]))
    assert (registro.decidido_por, registro.desfeito_em) == (quem_junta.id, None)
    assert registro.decidido_em is not None

    quem_separa = apoio.usuario_com_papel(sessao, "superusuario")
    r = cliente.delete(f"{JUNCOES}/{juncao['id']}", headers=apoio.entra(cliente, quem_separa))
    assert r.status_code == 204, r.text
    sessao.refresh(registro)
    assert (registro.decidido_por, registro.desfeito_por) == (quem_junta.id, quem_separa.id)
    assert registro.desfeito_em is not None


def test_juntar_ao_nome_juntado_cujo_principal_sumiu_orienta_separar(
    cliente, sessao, adm, dois_nomes
):
    s, (a, _, _) = dois_nomes
    _citar(sessao, a, f"Folha Nova {s}")
    _juntar(cliente, adm, f"Folha Velha {s}", f"Folha Antiga {s}")
    for d in sessao.scalars(
        select(Dependencia).where(Dependencia.destino_externo.ilike(f"folha antiga {s}"))
    ):
        sessao.delete(d)
    sessao.flush()
    r = _juntar(cliente, adm, f"Folha Nova {s}", f"Folha Velha {s}")
    assert r.status_code == 409, r.text
    assert "separe essa junção" in r.json()["detalhe"]


def test_ca425_separar_desfaz_sem_apagar_a_decisao(cliente, sessao, adm, dois_nomes):
    s, _ = dois_nomes
    juncao = _juntar(cliente, adm, f"Folha Velha {s}", f"Folha Antiga {s}").json()

    r = cliente.delete(f"{JUNCOES}/{juncao['id']}", headers=adm)
    assert r.status_code == 204, r.text
    assert len(_linhas(cliente, s)) == 2
    registro = sessao.get(MesmoSistema, UUID(juncao["id"]))
    sessao.refresh(registro)
    assert registro.desfeito_por is not None and registro.desfeito_em is not None

    # Desfeito uma vez, não se desfaz de novo; e o nome pode voltar a um grupo.
    assert cliente.delete(f"{JUNCOES}/{juncao['id']}", headers=adm).status_code == 409
    assert _juntar(cliente, adm, f"Folha Velha {s}", f"Folha Antiga {s}").status_code == 201


def test_ca425_separar_o_que_nao_existe_e_404(cliente, adm):
    assert cliente.delete(f"{JUNCOES}/{uuid4()}", headers=adm).status_code == 404


def test_ca426_o_texto_das_fichas_nao_muda(cliente, sessao, adm, dois_nomes):
    s, (_, _, c) = dois_nomes
    assert _juntar(cliente, adm, f"Folha Velha {s}", f"Folha Antiga {s}").status_code == 201
    textos = sessao.scalars(
        select(Dependencia.destino_externo).where(Dependencia.origem_id == UUID(c["id"]))
    ).all()
    assert textos == [f"folha velha {s}"]


def test_ca426_nome_ja_em_grupo_vigente_recebe_409(cliente, sessao, adm, dois_nomes):
    s, (a, _, _) = dois_nomes
    _citar(sessao, a, f"Folha Nova {s}")
    assert _juntar(cliente, adm, f"Folha Velha {s}", f"Folha Antiga {s}").status_code == 201
    # O nome já está num grupo.
    r = _juntar(cliente, adm, f"Folha Velha {s}", f"Folha Nova {s}")
    assert r.status_code == 409, r.text
    # O principal de um grupo também está nele.
    assert _juntar(cliente, adm, f"Folha Antiga {s}", f"Folha Nova {s}").status_code == 409
    # Juntar ao nome juntado faria cadeia: junte ao principal dele.
    assert _juntar(cliente, adm, f"Folha Nova {s}", f"Folha Velha {s}").status_code == 409
    # Ao principal, pode.
    assert _juntar(cliente, adm, f"Folha Nova {s}", f"Folha Antiga {s}").status_code == 201


def test_ca426_juntar_um_nome_a_ele_mesmo_e_422(cliente, adm):
    assert _juntar(cliente, adm, "Folha Antiga", " folha  antiga ").status_code == 422
    assert _juntar(cliente, adm, "  ", "Folha Antiga").status_code == 422


def test_juntar_nome_que_nenhuma_ligacao_cita_e_422(cliente, adm, dois_nomes):
    s, _ = dois_nomes
    r = _juntar(cliente, adm, f"Folha Velha {s}", f"Sem Citação {s}")
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("registrado", ["nome", "principal"])
def test_juntar_nome_que_ja_e_de_um_ativo_e_422(cliente, adm, dois_nomes, registrado):
    s, _ = dois_nomes
    nomes = {"nome": f"Folha Velha {s}", "principal": f"Folha Antiga {s}"}
    apoio.registrar(cliente, adm, nome=nomes[registrado])
    r = _juntar(cliente, adm, nomes["nome"], nomes["principal"])
    assert r.status_code == 422, r.text


def test_ca425_juncao_segue_visivel_quando_ninguem_cita_mais_o_nome(
    cliente, sessao, adm, dois_nomes
):
    s, (a, _, c) = dois_nomes
    juncao = _juntar(cliente, adm, f"Folha Velha {s}", f"Folha Antiga {s}").json()
    for d in sessao.scalars(
        select(Dependencia).where(Dependencia.destino_externo.ilike(f"folha velha {s}"))
    ):
        sessao.delete(d)
    sessao.flush()
    (linha,) = _linhas(cliente, s)
    assert linha["juntados"] == [
        {"id": juncao["id"], "chave": f"folha velha {s}", "nome": f"folha velha {s}"}
    ]
    assert cliente.delete(f"{JUNCOES}/{juncao['id']}", headers=adm).status_code == 204


def test_ca426_juntado_registrado_segue_visivel_para_separar(cliente, adm, dois_nomes):
    s, _ = dois_nomes
    juncao = _juntar(cliente, adm, f"Folha Velha {s}", f"Folha Antiga {s}").json()
    apoio.registrar(cliente, adm, nome=f"Folha Velha {s}")
    (linha,) = _linhas(cliente, s)
    # Só os ativos `a` e `b`, que citam o principal; `c` citava o nome agora registrado.
    assert linha["n_ativos"] == 2
    assert [j["id"] for j in linha["juntados"]] == [juncao["id"]]


def test_ca426_principal_registrado_tira_o_grupo_todo(cliente, adm, dois_nomes):
    s, _ = dois_nomes
    _juntar(cliente, adm, f"Folha Velha {s}", f"Folha Antiga {s}")
    apoio.registrar(cliente, adm, nome=f"Folha Antiga {s}")
    assert _linhas(cliente, s) == []


@pytest.mark.parametrize("perfil", ["owner", "comum"])
def test_ca424_owner_e_comum_nao_juntam_nem_separam(cliente, sessao, perfil):
    csrf = apoio.entra_com_papel(cliente, sessao, perfil)
    r = _juntar(cliente, csrf, "Folha Velha", "Folha Antiga")
    assert r.status_code == 403, r.text
    assert "não administra acessos" in r.json()["detalhe"]
    r = cliente.delete(f"{JUNCOES}/{uuid4()}", headers=csrf)
    assert r.status_code == 403, r.text
