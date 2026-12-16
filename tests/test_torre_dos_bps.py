"""A torre dos BPs pela API: a marca, a prévia da troca, o BP no lugar do N2 (CA-353 a CA-362).

Qualquer torre cadastrada pode receber a marca, uma só por vez; os itens dela são lidos como
BPs e ela recebe ativos. Nenhum dado migra: a marca muda de torre e o valor gravado fica.
"""

# ruff: noqa: F811

from __future__ import annotations

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.banco.tabelas_ativos import Ativo
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

TROCA = "/api/organizacao/torres/{}/troca-da-torre-dos-bps"


@pytest.fixture
def adm(cliente, sessao):  # noqa: F811
    return apoio.entra_com_papel(cliente, sessao)


def _torres(cliente) -> dict[str, dict]:  # noqa: F811
    return {t["id"]: t for t in cliente.get("/api/organizacao").json()["torres"]}


def _torre(cliente, adm) -> dict:  # noqa: F811
    r = cliente.post(
        "/api/organizacao/torres", json={"nome": f"Torre {apoio.sufixo()}"}, headers=adm
    )
    assert r.status_code == 201, r.text
    return r.json()


def _item(cliente, adm, torre_id: str) -> dict:  # noqa: F811
    r = cliente.post(
        "/api/organizacao/n2",
        json={"torre_id": torre_id, "nome": f"Item {apoio.sufixo()}", "owner": None},
        headers=adm,
    )
    assert r.status_code == 201, r.text
    return r.json()


def _marcar(cliente, adm, torre_id: str, valor: bool = True, **extra):  # noqa: F811
    """PUT da torre com a marca; lê a versão de agora, como a tela faz."""
    atual = _torres(cliente)[torre_id]
    corpo = {
        "nome": atual["nome"],
        "ativo": atual["ativo"],
        "versao": atual["versao"],
        "business_partners": valor,
    }
    return cliente.put(f"/api/organizacao/torres/{torre_id}", json=corpo | extra, headers=adm)


def _lider(cliente, adm, sessao, torre_id: str) -> str:  # noqa: F811
    atual = _torres(cliente)[torre_id]
    r = cliente.put(
        f"/api/organizacao/torres/{torre_id}/lider",
        json={"pessoa_id": str(apoio.pessoa(sessao).id), "versao": atual["versao"]},
        headers=adm,
    )
    assert r.status_code == 200, r.text
    return r.json()["lideres"][0]["id"]


def _ativo_em(cliente, adm, torre_id, n2_id, lider_id, **ajustes) -> dict:  # noqa: F811
    return apoio.registrar(
        cliente, adm, torre_id=torre_id, n2_id=n2_id, lider_da_torre_id=lider_id, **ajustes
    )


def _torre_com_lider_e_item(cliente, sessao, adm) -> tuple[dict, str, dict]:  # noqa: F811
    torre = _torre(cliente, adm)
    return torre, _lider(cliente, adm, sessao, torre["id"]), _item(cliente, adm, torre["id"])


def _faltas(cliente, adm, **ajustes) -> list[dict]:  # noqa: F811
    r = cliente.post("/api/registro/faltas", json=apoio.corpo_do_registro(**ajustes), headers=adm)
    assert r.status_code == 200, r.text
    return r.json()["faltas"]


def _ficha(cliente, id) -> dict:  # noqa: F811
    r = cliente.get(f"/api/ativos/{id}")
    assert r.status_code == 200, r.text
    return r.json()


# -- CA-353: o banco não barra a torre marcada -----------------------------------------------


def test_ca353_o_banco_aceita_lider_e_ativo_na_torre_marcada_e_so_uma_marca(sessao):
    marcada = apoio.torre_dos_bps(sessao)
    apoio.lider(sessao, marcada.id)
    ativo = apoio.registrar_como_carga(
        sessao, torre_id=marcada.id, n2_id=apoio.n2(sessao, marcada.id).id
    )
    assert sessao.get(Ativo, ativo["id"]).torre_id == marcada.id
    outra = apoio.torre(sessao)
    outra.business_partners = True
    with pytest.raises(IntegrityError):
        sessao.flush()
    sessao.rollback()


def test_ca353_a_coluna_da_marca_diz_que_a_torre_recebe_ativos_e_lider(sessao):
    comentario = sessao.scalar(
        text(
            "select col_description('torre'::regclass, attnum) from pg_attribute "
            "where attrelid = 'torre'::regclass and attname = 'business_partners'"
        )
    )
    assert "recebe ativos e líder" in comentario

# -- CA-355: a marca ----------------------------------------------------------------------


def test_ca355_qualquer_torre_recebe_a_marca_e_so_uma_por_vez(cliente, adm):
    a, b = _torre(cliente, adm), _torre(cliente, adm)
    assert a["business_partners"] is False

    r = _marcar(cliente, adm, a["id"])
    assert r.status_code == 200, r.text
    assert r.json()["business_partners"] is True
    assert r.json()["versao"] == a["versao"] + 1

    r = _marcar(cliente, adm, b["id"])
    assert r.status_code == 200, r.text
    torres = _torres(cliente)
    assert torres[b["id"]]["business_partners"] is True
    assert torres[a["id"]]["business_partners"] is False
    assert sum(t["business_partners"] for t in torres.values()) == 1
    # A torre que perdeu a marca também mudou: quem a tinha aberta vê 409 e recarrega.
    assert torres[a["id"]]["versao"] == a["versao"] + 2


def test_ca355_versao_desatualizada_e_409_e_a_marca_nao_muda(cliente, adm):
    a, b = _torre(cliente, adm), _torre(cliente, adm)
    _marcar(cliente, adm, a["id"])
    editada = cliente.put(
        f"/api/organizacao/torres/{b['id']}",
        json={"nome": f"Outro nome {apoio.sufixo()}", "ativo": True, "versao": b["versao"]},
        headers=adm,
    )
    assert editada.status_code == 200, editada.text
    r = cliente.put(
        f"/api/organizacao/torres/{b['id']}",
        json={"nome": b["nome"], "ativo": True, "versao": b["versao"], "business_partners": True},
        headers=adm,
    )
    assert r.status_code == 409
    assert _torres(cliente)[a["id"]]["business_partners"] is True
    assert _torres(cliente)[b["id"]]["business_partners"] is False


def test_ca355_editar_sem_dizer_a_marca_nao_a_muda(cliente, adm):
    a = _torre(cliente, adm)
    _marcar(cliente, adm, a["id"])
    atual = _torres(cliente)[a["id"]]
    r = cliente.put(
        f"/api/organizacao/torres/{a['id']}",
        json={"nome": f"Novo nome {apoio.sufixo()}", "ativo": True, "versao": atual["versao"]},
        headers=adm,
    )
    assert r.status_code == 200, r.text
    assert r.json()["business_partners"] is True


def test_ca355_tirar_a_marca_deixa_o_portal_sem_torre_dos_bps(cliente, adm):
    a = _torre(cliente, adm)
    _marcar(cliente, adm, a["id"])
    r = _marcar(cliente, adm, a["id"], False)
    assert r.status_code == 200, r.text
    assert not any(t["business_partners"] for t in _torres(cliente).values())


def test_ca355_a_torre_marcada_se_renomeia_e_se_remove_vazia(cliente, adm):
    a = _torre(cliente, adm)
    _marcar(cliente, adm, a["id"])
    r = _marcar(cliente, adm, a["id"], True, nome="Projetos e Transformação")
    assert r.status_code == 200, r.text
    assert r.json()["nome"] == "Projetos e Transformação"
    assert cliente.delete(f"/api/organizacao/torres/{a['id']}", headers=adm).status_code == 204


# -- CA-356: a torre dos BPs tem líder e recebe ativos -------------------------------------


def test_ca356_a_torre_marcada_pode_ter_lider(cliente, sessao, adm):
    a = _torre(cliente, adm)
    _marcar(cliente, adm, a["id"])
    _lider(cliente, adm, sessao, a["id"])
    assert _torres(cliente)[a["id"]]["lideres"]


def test_ca356_marcar_uma_torre_com_lider_nao_o_tira(cliente, sessao, adm):
    a = _torre(cliente, adm)
    _lider(cliente, adm, sessao, a["id"])
    assert _marcar(cliente, adm, a["id"]).status_code == 200
    assert len(_torres(cliente)[a["id"]]["lideres"]) == 1


def test_ca356_a_torre_dos_bps_recebe_ativo_com_o_bp_no_lugar_do_n2(cliente, sessao, adm):
    torre, lider, bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])

    ficha = _ativo_em(cliente, adm, torre["id"], bp["id"], lider)

    assert ficha["paisagem"]["torre_id"] == torre["id"]
    assert ficha["paisagem"]["n2_id"] == bp["id"]
    guardado = sessao.get(Ativo, ficha["id"])
    assert guardado.n2_id == bp["id"] and guardado.bp_n2_id is None


def test_ca356_na_torre_dos_bps_o_bp_e_exigido_como_o_n2_com_texto_de_bp(cliente, sessao, adm):
    torre, lider, _bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])

    faltas = _faltas(cliente, adm, torre_id=torre["id"], lider_da_torre_id=lider)

    assert [f["campo"] for f in faltas] == ["n2"]
    assert "BP" in faltas[0]["detalhe"] and "N2" not in faltas[0]["detalhe"]
    corpo = apoio.corpo_do_registro(torre_id=torre["id"], lider_da_torre_id=lider)
    r = cliente.post("/api/ativos", json=corpo, headers=adm)
    assert (r.status_code, r.json()["campo"]) == (422, "n2")
    assert r.json()["detalhe"] == faltas[0]["detalhe"]


def test_ca356_na_torre_dos_bps_o_bp_pode_ser_nao_sei(cliente, sessao, adm):
    torre, lider, _bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])
    assert (
        _faltas(
            cliente, adm, torre_id=torre["id"], lider_da_torre_id=lider, campos_nao_sei=["n2"]
        )
        == []
    )


def test_ca356_o_bp_tem_de_ser_item_da_torre_do_ativo_e_o_texto_diz_bp(cliente, sessao, adm):
    torre, lider, _bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])
    de_fora = _item(cliente, adm, _torre(cliente, adm)["id"])
    corpo = apoio.corpo_do_registro(
        torre_id=torre["id"], lider_da_torre_id=lider, n2_id=de_fora["id"]
    )

    r = cliente.post("/api/ativos", json=corpo, headers=adm)

    assert (r.status_code, r.json()["campo"]) == (422, "n2")
    assert "BP" in r.json()["detalhe"]


def test_ca362_na_torre_dos_bps_o_bp_de_negocio_e_aceito_e_aparece_na_ficha(
    cliente, sessao, adm
):
    """CA-362 (era CA-356: o registro com `bp_n2_id` na torre dos BPs dava 422 `bp`)."""
    torre, lider, bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])

    ficha = _ativo_em(
        cliente, adm, torre["id"], bp["id"], lider, bp_n2_id=bp["id"], bp_nao_se_aplica=False
    )

    lida = _ficha(cliente, ficha["id"])
    assert lida["paisagem"]["n2_id"] == bp["id"]
    assert lida["paisagem"]["bp_n2_id"] == bp["id"]
    assert lida["paisagem"]["bp_nome"] == bp["nome"]
    sessao.expire_all()
    assert sessao.get(Ativo, ficha["id"]).bp_n2_id == bp["id"]


def test_ca362_na_torre_dos_bps_o_bp_de_negocio_de_item_de_fora_segue_422(cliente, sessao, adm):
    """CA-362: o valor tem de ser item da torre marcada, na torre dos BPs também."""
    torre, lider, bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])
    de_fora = _item(cliente, adm, _torre(cliente, adm)["id"])
    corpo = apoio.corpo_do_registro(
        torre_id=torre["id"],
        lider_da_torre_id=lider,
        n2_id=bp["id"],
        bp_n2_id=de_fora["id"],
        bp_nao_se_aplica=False,
    )

    r = cliente.post("/api/ativos", json=corpo, headers=adm)

    assert (r.status_code, r.json()["campo"]) == (422, "bp")


def test_ca362_editar_o_registro_na_torre_dos_bps_aceita_o_bp_de_negocio(cliente, sessao, adm):
    """CA-362: `PUT /registro` e a pré-checagem aceitam `bp_n2_id` na torre dos BPs."""
    torre, lider, bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])
    ficha = _ativo_em(cliente, adm, torre["id"], bp["id"], lider)
    corpo = {"versao": ficha["versao"], "bp_n2_id": bp["id"]}

    previa = cliente.post(f"/api/ativos/{ficha['id']}/registro/faltas", json=corpo, headers=adm)
    assert [f["campo"] for f in previa.json()["faltas"]] == []
    r = cliente.put(f"/api/ativos/{ficha['id']}/registro", json=corpo, headers=adm)

    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["bp_n2_id"] == bp["id"]


def test_ca362_o_ativo_que_vai_para_a_torre_dos_bps_mantem_o_bp_de_negocio(
    cliente, sessao, adm
):
    """CA-362: mover o ativo para a torre dos BPs não apaga nem esconde o `bp_n2_id`."""
    torre, lider, bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])
    outro = _item(cliente, adm, torre["id"])
    ficha = apoio.registrar(cliente, adm, bp_n2_id=bp["id"], bp_nao_se_aplica=False)

    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={
            "versao": ficha["versao"],
            "torre_id": torre["id"],
            "n2_id": outro["id"],
            "lider_da_torre_id": lider,
        },
        headers=adm,
    )

    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["torre_id"] == torre["id"]
    sessao.expire_all()
    assert sessao.get(Ativo, ficha["id"]).bp_n2_id == bp["id"]
    assert _ficha(cliente, ficha["id"])["paisagem"]["bp_n2_id"] == bp["id"]


def test_ca356_editar_o_registro_de_ativo_da_torre_dos_bps_pede_item_da_torre(
    cliente, sessao, adm
):
    torre, lider, bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])
    ficha = _ativo_em(cliente, adm, torre["id"], bp["id"], lider)
    de_fora = _item(cliente, adm, _torre(cliente, adm)["id"])

    r = cliente.put(
        f"/api/ativos/{ficha['id']}/registro",
        json={"versao": ficha["versao"], "n2_id": de_fora["id"]},
        headers=adm,
    )

    assert (r.status_code, r.json()["campo"]) == (422, "n2")
    assert "BP" in r.json()["detalhe"]


def test_ca356_a_previa_do_registro_editado_pede_o_bp_com_texto_de_bp(cliente, sessao, adm):
    torre, lider, bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])
    ficha = _ativo_em(cliente, adm, torre["id"], bp["id"], lider)

    r = cliente.post(
        f"/api/ativos/{ficha['id']}/registro/faltas",
        json={"versao": ficha["versao"], "n2_id": None},
        headers=adm,
    )

    [falta] = r.json()["faltas"]
    assert falta["campo"] == "n2" and "BP" in falta["detalhe"]


def test_ca362_a_ficha_do_ativo_da_torre_dos_bps_trata_o_bp_de_negocio_como_nas_outras(
    cliente, sessao, adm
):
    """CA-362 (era CA-356: `camada_1.bp` era "na" e não gerava pendência na torre dos BPs)."""
    torre, lider, bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])
    sem = _ativo_em(
        cliente, adm, torre["id"], bp["id"], lider, bp_n2_id=None, bp_nao_se_aplica=False
    )
    com = _ativo_em(
        cliente, adm, torre["id"], bp["id"], lider, bp_n2_id=bp["id"], bp_nao_se_aplica=False
    )
    nao_se_aplica = _ativo_em(cliente, adm, torre["id"], bp["id"], lider, bp_nao_se_aplica=True)

    def situacao(ficha) -> str:
        return {c["chave"]: c["situacao"] for c in _ficha(cliente, ficha["id"])["camada_1"]}["bp"]

    assert situacao(sem) != "na"
    assert "bp" in {p["campo"] for p in _ficha(cliente, sem["id"])["pendencias"]}
    assert situacao(com) == "ok"
    assert situacao(nao_se_aplica) == "ok"


def test_ca356_sem_o_bp_a_pendencia_da_ficha_diz_bp_e_o_campo_segue_n2(cliente, sessao, adm):
    torre, lider, bp = _torre_com_lider_e_item(cliente, sessao, adm)
    _marcar(cliente, adm, torre["id"])
    ficha = _ativo_em(cliente, adm, torre["id"], bp["id"], lider)
    sessao.get(Ativo, ficha["id"]).n2_id = None
    sessao.flush()

    pendencia = next(p for p in _ficha(cliente, ficha["id"])["pendencias"] if p["campo"] == "n2")

    assert "BP" in pendencia["texto"] and "N2" not in pendencia["texto"]


def test_ca362_em_outra_torre_o_registro_sem_bp_de_negocio_salva_e_deixa_pendencia(
    cliente, sessao, adm
):
    """CA-362: o BP de negócio vazio, sem "não se aplica", não dá 422 no registro novo."""
    _marcar(cliente, adm, _torre(cliente, adm)["id"])

    assert _faltas(cliente, adm, bp_n2_id=None, bp_nao_se_aplica=False) == []
    ficha = apoio.registrar(cliente, adm, bp_n2_id=None, bp_nao_se_aplica=False)

    assert "bp" in {p["campo"] for p in _ficha(cliente, ficha["id"])["pendencias"]}


# -- CA-357: as outras torres seguem com N2 e o BP de negócio opcional ----------------------


def test_ca357_o_bp_de_negocio_lista_os_itens_da_torre_marcada(cliente, sessao, adm):
    torre_bps = _torre(cliente, adm)
    bp = _item(cliente, adm, torre_bps["id"])
    _marcar(cliente, adm, torre_bps["id"])

    ficha = apoio.registrar(cliente, adm, bp_n2_id=bp["id"], bp_nao_se_aplica=False)

    assert ficha["paisagem"]["bp_n2_id"] == bp["id"]
    assert ficha["paisagem"]["bp_nome"] == bp["nome"]


def test_ca357_em_outra_torre_o_n2_segue_pedido_com_texto_de_n2(cliente, adm):
    _marcar(cliente, adm, _torre(cliente, adm)["id"])
    corpo = apoio.corpo_do_registro()
    corpo.pop("n2_id")
    r = cliente.post("/api/registro/faltas", json=corpo, headers=adm)
    [falta] = r.json()["faltas"]
    assert falta["campo"] == "n2" and "N2" in falta["detalhe"]


def test_ca357_o_bp_de_negocio_de_item_fora_da_torre_marcada_e_422(cliente, sessao, adm):
    _marcar(cliente, adm, _torre(cliente, adm)["id"])
    de_fora = _item(cliente, adm, _torre(cliente, adm)["id"])
    corpo = apoio.corpo_do_registro(bp_n2_id=de_fora["id"], bp_nao_se_aplica=False)

    r = cliente.post("/api/ativos", json=corpo, headers=adm)

    assert (r.status_code, r.json()["campo"]) == (422, "bp")
    assert "torre dos BPs" in r.json()["detalhe"]


def test_ca357_sem_torre_marcada_nenhum_item_serve_de_bp_de_negocio(cliente, sessao, adm):
    qualquer = _item(cliente, adm, _torre(cliente, adm)["id"])
    corpo = apoio.corpo_do_registro(bp_n2_id=qualquer["id"], bp_nao_se_aplica=False)
    r = cliente.post("/api/ativos", json=corpo, headers=adm)
    assert (r.status_code, r.json()["campo"]) == (422, "bp")


def test_ca357_o_bp_de_negocio_segue_opcional_com_nao_se_aplica(cliente, sessao, adm):
    _marcar(cliente, adm, _torre(cliente, adm)["id"])
    ficha = apoio.registrar(cliente, adm)
    assert ficha["paisagem"]["bp_nao_se_aplica"] is True


def test_ca357_editar_pela_paisagem_confere_o_bp_de_negocio_na_torre_marcada(
    cliente, sessao, adm
):
    torre_bps = _torre(cliente, adm)
    bp = _item(cliente, adm, torre_bps["id"])
    _marcar(cliente, adm, torre_bps["id"])
    ficha = apoio.registrar(cliente, adm)
    de_fora = _item(cliente, adm, _torre(cliente, adm)["id"])

    url = f"/api/ativos/{ficha['id']}/paisagem"
    ruim = cliente.patch(
        url, json={"versao": ficha["versao"], "bp_n2_id": de_fora["id"]}, headers=adm
    )
    assert ruim.status_code == 422, ruim.text
    bom = cliente.patch(url, json={"versao": ficha["versao"], "bp_n2_id": bp["id"]}, headers=adm)
    assert bom.status_code == 200, bom.text
    assert bom.json()["paisagem"]["bp_n2_id"] == bp["id"]


# -- CA-358: a marca muda e o dado fica ----------------------------------------------------


def test_ca358_marcar_outra_torre_nao_mexe_no_n2_gravado_dos_ativos(cliente, sessao, adm):
    torre, lider, item = _torre_com_lider_e_item(cliente, sessao, adm)
    ficha = _ativo_em(cliente, adm, torre["id"], item["id"], lider)

    outra = _torre(cliente, adm)
    assert _marcar(cliente, adm, torre["id"]).status_code == 200
    assert _marcar(cliente, adm, outra["id"]).status_code == 200
    assert [i for i, t in _torres(cliente).items() if t["business_partners"]] == [outra["id"]]

    sessao.expire_all()
    assert sessao.get(Ativo, ficha["id"]).n2_id == item["id"]
    assert _ficha(cliente, ficha["id"])["paisagem"]["n2_id"] == item["id"]


def test_ca358_bp_de_negocio_de_torre_que_perdeu_a_marca_vira_sem_resposta_e_o_valor_fica(
    cliente, sessao, adm
):
    antiga = _torre(cliente, adm)
    bp = _item(cliente, adm, antiga["id"])
    _marcar(cliente, adm, antiga["id"])
    ficha = apoio.registrar(cliente, adm, bp_n2_id=bp["id"], bp_nao_se_aplica=False)

    assert _marcar(cliente, adm, _torre(cliente, adm)["id"]).status_code == 200

    lida = _ficha(cliente, ficha["id"])
    assert lida["paisagem"]["bp_n2_id"] is None and lida["paisagem"]["bp_nome"] is None
    assert "bp" in {p["campo"] for p in lida["pendencias"]}
    sessao.expire_all()
    assert sessao.get(Ativo, ficha["id"]).bp_n2_id == bp["id"]


def test_ca358_a_marca_de_volta_faz_o_bp_de_negocio_gravado_valer_de_novo(cliente, sessao, adm):
    antiga = _torre(cliente, adm)
    bp = _item(cliente, adm, antiga["id"])
    _marcar(cliente, adm, antiga["id"])
    ficha = apoio.registrar(cliente, adm, bp_n2_id=bp["id"], bp_nao_se_aplica=False)
    _marcar(cliente, adm, _torre(cliente, adm)["id"])

    _marcar(cliente, adm, antiga["id"])

    lida = _ficha(cliente, ficha["id"])
    assert lida["paisagem"]["bp_n2_id"] == bp["id"]
    assert "bp" not in {p["campo"] for p in lida["pendencias"]}


def test_ca362_o_bp_de_negocio_sem_resposta_nao_barra_o_registro_editado(
    cliente, sessao, adm
):
    antiga = _torre(cliente, adm)
    bp = _item(cliente, adm, antiga["id"])
    _marcar(cliente, adm, antiga["id"])
    ficha = apoio.registrar(cliente, adm, bp_n2_id=bp["id"], bp_nao_se_aplica=False)
    _marcar(cliente, adm, _torre(cliente, adm)["id"])

    r = cliente.post(
        f"/api/ativos/{ficha['id']}/registro/faltas",
        json={"versao": ficha["versao"]},
        headers=adm,
    )

    assert r.json()["faltas"] == []
    salvo = cliente.put(
        f"/api/ativos/{ficha['id']}/registro", json={"versao": ficha["versao"]}, headers=adm
    )
    assert salvo.status_code == 200, salvo.text
    assert "bp" in {p["campo"] for p in _ficha(cliente, ficha["id"])["pendencias"]}


def _pendencias_na_base(sessao, ativo_id) -> int:
    """As pendências do ativo na base do inventário, lidas pela mesma função da base."""
    from app.casos_de_uso import base_do_inventario

    sessao.flush()
    return next(a.pendencias for a in base_do_inventario.carregar(sessao) if str(a.id) == ativo_id)


def test_ca358_a_base_do_inventario_conta_a_pendencia_do_bp_de_negocio(cliente, sessao, adm):
    antiga = _torre(cliente, adm)
    bp = _item(cliente, adm, antiga["id"])
    _marcar(cliente, adm, antiga["id"])
    ficha = apoio.registrar(cliente, adm, bp_n2_id=bp["id"], bp_nao_se_aplica=False)
    antes = _pendencias_na_base(sessao, ficha["id"])

    assert _marcar(cliente, adm, _torre(cliente, adm)["id"]).status_code == 200

    assert _pendencias_na_base(sessao, ficha["id"]) == antes + 1


# -- CA-359: a prévia da troca ----------------------------------------------------------


def test_ca359_sem_torre_marcada_a_previa_diz_zero_e_nenhuma(cliente, adm):
    r = cliente.get(TROCA.format(_torre(cliente, adm)["id"]), headers=adm)
    assert r.status_code == 200, r.text
    assert r.json() == {"ativos_afetados": 0, "torre_atual": None}


def test_ca359_a_previa_conta_os_ativos_que_ficam_sem_o_bp_de_negocio(cliente, sessao, adm):
    antiga = _torre(cliente, adm)
    bp = _item(cliente, adm, antiga["id"])
    _marcar(cliente, adm, antiga["id"])
    for _ in range(2):
        apoio.registrar(cliente, adm, bp_n2_id=bp["id"], bp_nao_se_aplica=False)
    apoio.registrar(cliente, adm)
    nova = _torre(cliente, adm)

    r = cliente.get(TROCA.format(nova["id"]), headers=adm)

    assert r.json() == {
        "ativos_afetados": 2,
        "torre_atual": {"id": antiga["id"], "nome": antiga["nome"]},
    }


def test_ca359_a_previa_nao_conta_ativo_desativado(cliente, sessao, adm):
    antiga = _torre(cliente, adm)
    bp = _item(cliente, adm, antiga["id"])
    _marcar(cliente, adm, antiga["id"])
    ficha = apoio.registrar(cliente, adm, bp_n2_id=bp["id"], bp_nao_se_aplica=False)
    cliente.post(
        f"/api/ativos/{ficha['id']}/desativacao", json={"versao": ficha["versao"]}, headers=adm
    )

    r = cliente.get(TROCA.format(_torre(cliente, adm)["id"]), headers=adm)

    assert r.json()["ativos_afetados"] == 0


def test_ca359_na_torre_que_ja_tem_a_marca_a_previa_e_a_de_tirar_a_marca(cliente, sessao, adm):
    antiga = _torre(cliente, adm)
    bp = _item(cliente, adm, antiga["id"])
    _marcar(cliente, adm, antiga["id"])
    apoio.registrar(cliente, adm, bp_n2_id=bp["id"], bp_nao_se_aplica=False)

    r = cliente.get(TROCA.format(antiga["id"]), headers=adm)

    assert r.json() == {
        "ativos_afetados": 1,
        "torre_atual": {"id": antiga["id"], "nome": antiga["nome"]},
    }


def test_ca362_a_previa_da_troca_conta_tambem_os_ativos_da_torre_de_destino(cliente, sessao, adm):
    """CA-362 (era CA-359: a prévia não contava os ativos da torre de destino)."""
    antiga = _torre(cliente, adm)
    bp = _item(cliente, adm, antiga["id"])
    _marcar(cliente, adm, antiga["id"])
    destino, lider, item = _torre_com_lider_e_item(cliente, sessao, adm)
    # Um ativo do destino com BP de negócio gravado: o item é da torre que perde a marca.
    ficha = _ativo_em(cliente, adm, destino["id"], item["id"], lider)
    sessao.get(Ativo, ficha["id"]).bp_n2_id = bp["id"]
    sessao.flush()

    r = cliente.get(TROCA.format(destino["id"]), headers=adm)

    assert r.json()["ativos_afetados"] == 1


def test_ca359_a_previa_nao_grava_nada(cliente, sessao, adm):
    antiga = _torre(cliente, adm)
    _marcar(cliente, adm, antiga["id"])
    nova = _torre(cliente, adm)
    cliente.get(TROCA.format(nova["id"]), headers=adm)
    assert _torres(cliente)[antiga["id"]]["business_partners"] is True
    assert _torres(cliente)[nova["id"]]["versao"] == nova["versao"]


def test_ca359_a_previa_de_torre_inexistente_e_404(cliente, adm):
    assert cliente.get(TROCA.format("nao-existe"), headers=adm).status_code == 404


# -- CA-360: cadastrar BP ------------------------------------------------------------------


def test_ca360_cadastrar_bp_entra_na_torre_marcada(cliente, adm):
    torre = _torre(cliente, adm)
    _marcar(cliente, adm, torre["id"])

    r = cliente.post(
        "/api/organizacao/business-partners",
        json={"nome": "BP - Canais", "owner": "Pessoa BP"},
        headers=adm,
    )

    assert r.status_code == 201, r.text
    assert r.json()["torre_id"] == torre["id"] and r.json()["owner"] == "Pessoa BP"
    assert [n["nome"] for n in _torres(cliente)[torre["id"]]["n2"]] == ["BP - Canais"]


def test_ca360_sem_torre_marcada_cadastrar_bp_e_409_e_manda_marcar_uma(cliente, adm):
    r = cliente.post(
        "/api/organizacao/business-partners",
        json={"nome": "BP - Canais", "owner": None},
        headers=adm,
    )
    assert r.status_code == 409
    assert "torre dos BPs" in r.json()["detalhe"] and "Marque" in r.json()["detalhe"]
    assert not any(t["business_partners"] for t in _torres(cliente).values())


def test_ca360_cadastrar_bp_e_trocar_a_marca_usam_a_mesma_trava_de_transacao(cliente, sessao, adm):
    """Sem a trava, o BP entraria na torre que acabou de perder a marca (P135 cobre a corrida)."""
    from sqlalchemy import event

    a, b = _torre(cliente, adm), _torre(cliente, adm)
    _marcar(cliente, adm, a["id"])
    consultas: list[str] = []
    conexao = sessao.connection()

    def anotar(_c, _cursor, statement, *_):
        consultas.append(statement)

    event.listen(conexao, "before_cursor_execute", anotar)
    try:
        cliente.post(
            "/api/organizacao/business-partners", json={"nome": "BP A", "owner": None}, headers=adm
        )
        com_trava_do_cadastro = [c for c in consultas if "pg_advisory_xact_lock" in c]
        consultas.clear()
        _marcar(cliente, adm, b["id"])
        com_trava_da_troca = [c for c in consultas if "pg_advisory_xact_lock" in c]
        consultas.clear()
        _marcar(cliente, adm, b["id"], False)
        com_trava_ao_tirar = [c for c in consultas if "pg_advisory_xact_lock" in c]
    finally:
        event.remove(conexao, "before_cursor_execute", anotar)
    assert com_trava_do_cadastro and com_trava_da_troca and com_trava_ao_tirar


def test_ca360_nome_repetido_na_torre_marcada_e_409(cliente, adm):
    _marcar(cliente, adm, _torre(cliente, adm)["id"])
    corpo = {"nome": "BP - Canais", "owner": None}
    cliente.post("/api/organizacao/business-partners", json=corpo, headers=adm)
    r = cliente.post("/api/organizacao/business-partners", json=corpo, headers=adm)
    assert r.status_code == 409


# -- CA-361: quem pode ---------------------------------------------------------------------


def _rotas_da_marca(torre_id: str) -> list[tuple[str, str, dict | None]]:
    return [
        (
            "put",
            f"/api/organizacao/torres/{torre_id}",
            {"nome": "Torre X", "ativo": True, "versao": 1, "business_partners": True},
        ),
        ("get", TROCA.format(torre_id), None),
        ("post", "/api/organizacao/business-partners", {"nome": "BP X", "owner": None}),
    ]


@pytest.mark.parametrize("indice", [0, 1, 2])
@pytest.mark.parametrize("papel", ["comum", "owner"])
def test_ca361_quem_nao_administra_a_estrutura_nao_marca_nem_cadastra_bp(
    cliente, sessao, indice, papel
):
    torre = apoio.torre(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao, papel)
    metodo, rota, corpo = _rotas_da_marca(torre.id)[indice]

    r = cliente.request(metodo.upper(), rota, json=corpo, headers=csrf)

    assert r.status_code == 403
    assert "administra_dicionarios" in r.json()["detalhe"]
    assert not apoio_marcada(sessao)


@pytest.mark.parametrize("indice", [0, 1, 2])
def test_ca361_quem_so_enxerga_uma_torre_nao_marca_nem_cadastra_bp(cliente, sessao, indice):
    torre = apoio.torre(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
    metodo, rota, corpo = _rotas_da_marca(torre.id)[indice]

    assert cliente.request(metodo.upper(), rota, json=corpo, headers=csrf).status_code == 403


@pytest.mark.parametrize("indice", [0, 1, 2])
def test_ca361_sem_sessao_e_401(cliente, sessao, indice):
    metodo, rota, corpo = _rotas_da_marca("qualquer")[indice]
    assert cliente.request(metodo.upper(), rota, json=corpo).status_code == 401


def test_ca361_o_superusuario_marca_e_cadastra_bp(cliente, sessao):
    torre = apoio.torre(sessao)
    csrf = apoio.entra_com_papel(cliente, sessao, "superusuario")
    marcada = cliente.put(
        f"/api/organizacao/torres/{torre.id}",
        json={"nome": torre.nome, "ativo": True, "versao": 1, "business_partners": True},
        headers=csrf,
    )
    assert marcada.status_code == 200, marcada.text
    bp = cliente.post(
        "/api/organizacao/business-partners", json={"nome": "BP X", "owner": None}, headers=csrf
    )
    assert bp.status_code == 201, bp.text


def apoio_marcada(sessao) -> list[str]:  # noqa: F811
    """Os ids das torres marcadas, vistos do banco (a marca não pode ter mudado)."""
    from app.banco.tabelas_organizacao import Torre

    return list(sessao.scalars(select(Torre.id).where(Torre.business_partners)))
