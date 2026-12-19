"""A natureza do campo vale na edição do registro (CA-446, CA-443; decisão de 19/12/2026).

No modal em modo edição, `natureza_declarada` diferente da natureza atual muda a
classificação: sem régua que dê uma natureza, vale direto; com a régua (a do pedido, ou a
gravada) dando outra, a edição pergunta qual vale, como na etapa 2.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.banco.tabelas_ativos import Ativo, AtivoEvento, Triagem
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

MERCADO = {"codigo": "produto_mercado", "rotulo": "Produto de mercado"}
DESENVOLVIDA = {"codigo": "desenvolvida", "rotulo": "Solução desenvolvida"}
REGUA_DESENVOLVIDA = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"}
FRASE = "Pelas respostas o tipo é {}; você deu {}. Qual vale?"


def _put(cliente, csrf, ficha: dict, **corpo):  # noqa: F811
    return cliente.put(
        f"/api/ativos/{ficha['id']}/registro",
        json={"versao": ficha["versao"], **corpo},
        headers=csrf,
    )


def _previa(cliente, csrf, ficha: dict, **corpo):  # noqa: F811
    return cliente.post(
        f"/api/ativos/{ficha['id']}/registro/faltas",
        json={"versao": ficha["versao"], **corpo},
        headers=csrf,
    )


def _ativo(sessao, id_) -> Ativo:  # noqa: F811
    sessao.expire_all()
    return sessao.get(Ativo, id_)


def _eventos(sessao, id_, tipo: str) -> list[AtivoEvento]:  # noqa: F811
    return list(
        sessao.scalars(
            select(AtivoEvento).where(AtivoEvento.ativo_id == id_, AtivoEvento.tipo == tipo)
        )
    )


def _da_fila_sem_regua(cliente, csrf, sessao, **ajustes) -> dict:  # noqa: F811
    ficha = apoio.registrar_como_carga(
        sessao, respostas_do_registro={"campo": "ns"}, **ajustes
    )
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    assert ficha["na_fila"] and ficha["classificacao"]["natureza"] is None
    return ficha


def test_ca446_o_campo_igual_a_natureza_atual_nao_muda_nem_pergunta(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    previa = _previa(cliente, csrf, ficha, natureza_declarada="produto_mercado")
    r = _put(cliente, csrf, ficha, natureza_declarada="produto_mercado")

    assert previa.json()["natureza_a_escolher"] is None
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"
    assert _eventos(sessao, ficha["id"], "reclassificacao_feita") == []
    assert _eventos(sessao, ficha["id"], "natureza_escolhida") == []


def test_ca443_o_campo_diferente_da_regua_gravada_pergunta_qual_vale(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    previa = _previa(cliente, csrf, ficha, natureza_declarada="desenvolvida")
    r = _put(cliente, csrf, ficha, natureza_declarada="desenvolvida")

    divergencia = {"pelas_respostas": MERCADO, "informado": DESENVOLVIDA}
    assert previa.status_code == 200, previa.text
    assert previa.json()["natureza_a_escolher"] == divergencia
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "natureza_que_vale"
    assert r.json()["detalhe"] == FRASE.format("Produto de mercado", "Solução desenvolvida")
    assert r.json()["natureza_a_escolher"] == divergencia
    a = _ativo(sessao, ficha["id"])
    assert (a.versao, a.natureza, a.natureza_declarada) == (
        ficha["versao"],
        "produto_mercado",
        "produto_mercado",
    )


def test_ca443_ca446_escolher_o_campo_grava_a_natureza_dele_e_quebra_o_selo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    apoio.deixar_aprovavel(cliente, ficha["id"], sessao)
    assert cliente.post(f"/api/ativos/{ficha['id']}/selo", headers=csrf).status_code == 200
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    regua_antes = dict(_ativo(sessao, ficha["id"]).respostas_do_registro)

    r = _put(cliente, csrf, ficha, natureza_declarada="desenvolvida", natureza_que_vale="informado")

    assert r.status_code == 200, r.text
    f = r.json()
    assert f["classificacao"]["natureza"] == "desenvolvida"
    assert f["selo"]["estado"] != "aprovado"
    assert "Classificação alterada (reclassificação)" in f["selo"]["motivos"]
    a = _ativo(sessao, ficha["id"])
    assert (a.natureza_declarada, a.pai_id, a.classificacao_origem) == (
        "desenvolvida",
        None,
        "reclassificada",
    )
    # A régua gravada não é reescrita com respostas inventadas.
    assert a.respostas_do_registro == regua_antes
    (evento,) = _eventos(sessao, ficha["id"], "natureza_escolhida")
    assert evento.dados == {
        "pelas_respostas": "produto_mercado",
        "informado": "desenvolvida",
        "escolha": "informado",
        "natureza_que_vale": "desenvolvida",
    }
    assert len(_eventos(sessao, ficha["id"], "reclassificacao_feita")) == 1


def test_ca443_escolher_as_respostas_mantem_a_natureza_e_grava_o_campo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(
        cliente, csrf, ficha, natureza_declarada="desenvolvida", natureza_que_vale="respostas"
    )

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"
    a = _ativo(sessao, ficha["id"])
    assert a.natureza_declarada == "desenvolvida"
    assert _eventos(sessao, ficha["id"], "reclassificacao_feita") == []
    (evento,) = _eventos(sessao, ficha["id"], "natureza_escolhida")
    assert (evento.dados["escolha"], evento.dados["natureza_que_vale"]) == (
        "respostas",
        "produto_mercado",
    )


def test_ca446_o_campo_igual_a_regua_enviada_vale_sem_perguntar(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    corpo = {"natureza_declarada": "desenvolvida", "respostas_do_registro": REGUA_DESENVOLVIDA}

    previa = _previa(cliente, csrf, ficha, **corpo)
    r = _put(cliente, csrf, ficha, **corpo)

    assert previa.json()["natureza_a_escolher"] is None
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "desenvolvida"
    assert _eventos(sessao, ficha["id"], "natureza_escolhida") == []


def test_ca446_ca445_sem_regua_o_campo_vale_direto_e_o_ativo_sai_da_fila(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao, modelo_gestao="ns")
    corpo = {"natureza_declarada": "produto_mercado", "modelo_gestao": "ti"}

    previa = _previa(cliente, csrf, ficha, **corpo)
    r = _put(cliente, csrf, ficha, **corpo)

    assert previa.json()["natureza_a_escolher"] is None
    # As pendências antigas da carga seguem; a classificação não falta nada.
    da_classificacao = {"respostas_do_registro", "modelo_gestao", "produto", "triagem"}
    assert not [f for f in previa.json()["faltas"] if f["campo"] in da_classificacao]
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"
    assert not r.json()["na_fila"]
    assert len(_eventos(sessao, ficha["id"], "classificacao_concluida")) == 1
    assert _eventos(sessao, ficha["id"], "natureza_escolhida") == []
    # A régua incompleta fica como estava: nada é inventado.
    assert _ativo(sessao, ficha["id"]).respostas_do_registro.get("campo") == "ns"


def test_ca445_sem_gestao_o_campo_vale_e_o_ativo_segue_na_fila(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao, modelo_gestao="ns")

    r = _put(cliente, csrf, ficha, natureza_declarada="produto_mercado")

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"
    assert r.json()["na_fila"]
    assert len(_eventos(sessao, ficha["id"], "classificacao_atualizada_na_fila")) == 1


def test_ca446_ca447_o_campo_nao_pede_a_triagem(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao)
    sessao.scalars(select(Triagem).where(Triagem.ativo_id == ficha["id"])).one().vigente = False
    sessao.commit()
    todas = select(func.count()).select_from(Triagem).where(Triagem.ativo_id == ficha["id"])
    antes = sessao.scalar(todas)

    r = _put(cliente, csrf, ficha, natureza_declarada="produto_mercado", modelo_gestao="ti")

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"
    assert sessao.scalar(todas) == antes


@pytest.mark.parametrize("natureza", ["extensao", "modulo"])
def test_ca446_modulo_ou_extensao_sem_principal_pede_o_principal(cliente, sessao, natureza):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao)

    previa = _previa(cliente, csrf, ficha, natureza_declarada=natureza)
    r = _put(cliente, csrf, ficha, natureza_declarada=natureza)

    falta = {"campo": "respostas_do_registro", "detalhe": "Escolha o sistema principal."}
    assert falta in previa.json()["faltas"]
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "respostas_do_registro"
    a = _ativo(sessao, ficha["id"])
    assert (a.versao, a.natureza) == (ficha["versao"], None)


def test_ca446_o_principal_da_regua_enviada_vale_para_o_modulo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao, modelo_gestao="ns")
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "mesmo"}

    r = _put(
        cliente,
        csrf,
        ficha,
        natureza_declarada="modulo",
        respostas_do_registro=regua,
        natureza_que_vale="informado",
    )

    assert r.status_code == 200, r.text
    c = r.json()["classificacao"]
    assert (c["natureza"], c["pai_id"]) == ("modulo", principal["id"])


def test_ca446_a_extensao_do_campo_fica_com_o_principal_do_modulo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf)
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "mesmo"}
    ficha = apoio.registrar(
        cliente, csrf, respostas_do_registro=regua, natureza_declarada="modulo"
    )
    assert ficha["classificacao"]["natureza"] == "modulo"

    r = _put(cliente, csrf, ficha, natureza_declarada="extensao", natureza_que_vale="informado")

    assert r.status_code == 200, r.text
    c = r.json()["classificacao"]
    # O subtipo sai de quem fez a parte; "mesmo" não dá subtipo, e nada é adivinhado.
    assert (c["natureza"], c["pai_id"], c["subtipo_extensao"]) == (
        "extensao",
        principal["id"],
        None,
    )


def test_ca446_a_planilha_so_grava_o_campo(sessao):  # noqa: F811
    from app.casos_de_uso import editar_registro, provisionar_usuario
    from app.esquemas.ativos import RegistroEdicao

    autor = provisionar_usuario.carregar(sessao, apoio.usuario_com_papel(sessao, "superusuario").id)
    ficha = apoio.registrar_como_carga(sessao, natureza_declarada="produto_mercado")
    dados = RegistroEdicao(versao=ficha["versao"], natureza_declarada="desenvolvida")

    f = editar_registro.editar_registro(sessao, ficha["id"], dados, autor, como_pendencia=True)

    assert f.classificacao.natureza == "produto_mercado"
    assert _ativo(sessao, ficha["id"]).natureza_declarada == "desenvolvida"
    assert _eventos(sessao, ficha["id"], "natureza_escolhida") == []


def test_ca448_o_owner_do_ativo_muda_a_natureza_pelo_campo(cliente, sessao):  # noqa: F811
    admin = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, admin)
    csrf = apoio.entra(cliente, apoio.owner(sessao, ficha["id"]))

    r = _put(cliente, csrf, ficha, natureza_declarada="desenvolvida", natureza_que_vale="informado")

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "desenvolvida"


@pytest.mark.parametrize("papel", ["owner", "comum"])
def test_ca448_owner_de_outro_ativo_e_comum_levam_403(cliente, sessao, papel):  # noqa: F811
    admin = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, admin)
    csrf = apoio.entra_com_papel(cliente, sessao, papel)
    corpo = {"natureza_declarada": "desenvolvida", "natureza_que_vale": "informado"}

    assert _put(cliente, csrf, ficha, **corpo).status_code == 403
    assert _previa(cliente, csrf, ficha, **corpo).status_code == 403
    assert _ativo(sessao, ficha["id"]).natureza == "produto_mercado"
