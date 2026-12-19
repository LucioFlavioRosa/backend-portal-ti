"""A natureza do campo vale na edição do registro (CA-446, CA-443).

No modal em modo edição, `natureza_declarada` diferente da natureza atual muda a
classificação: sem régua que dê uma natureza, vale direto; com a régua (a do pedido, ou a
gravada) dando outra, a edição pergunta qual vale, como no registro.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.banco.tabelas_ativos import Triagem
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_escolher_a_natureza import (
    DESENVOLVIDA,
    FRASE,
    MERCADO,
    REGUA_DESENVOLVIDA,
    REGUA_MERCADO,
)

_put = apoio.editar_o_registro
_previa = apoio.previa_da_edicao
_ativo = apoio.ativo_relido
_eventos = apoio.eventos_do_ativo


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

    corpo = {"natureza_declarada": "produto_mercado", "modelo_gestao": "ti"}
    r = _put(cliente, csrf, ficha, **corpo)
    # Repetir o mesmo envio, já sem a natureza em jogo, também não pede a triagem.
    de_novo = _put(cliente, csrf, r.json(), **corpo)

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"
    assert de_novo.status_code == 200, de_novo.text
    assert sessao.scalar(todas) == antes
    assert len(_eventos(sessao, ficha["id"], "classificacao_concluida")) == 1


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


def _modulo_de(cliente, csrf, principal) -> dict:  # noqa: F811
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "mesmo"}
    ficha = apoio.registrar(cliente, csrf, respostas_do_registro=regua, natureza_declarada="modulo")
    assert ficha["classificacao"]["natureza"] == "modulo"
    return ficha


def test_ca446_o_principal_da_regua_enviada_vale_no_lugar_do_ligado(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    antigo, novo = apoio.registrar(cliente, csrf), apoio.registrar(cliente, csrf)
    ficha = _modulo_de(cliente, csrf, antigo)
    regua = {"campo": "nao", "dentro": "sim", "pai": novo["id"], "quemDentro": "mesmo"}

    r = _put(
        cliente,
        csrf,
        ficha,
        natureza_declarada="extensao",
        respostas_do_registro=regua,
        natureza_que_vale="informado",
    )

    assert r.status_code == 200, r.text
    c = r.json()["classificacao"]
    assert (c["natureza"], c["pai_id"]) == ("extensao", novo["id"])
    (evento,) = _eventos(sessao, ficha["id"], "natureza_escolhida")
    assert (evento.dados["pelas_respostas"], evento.dados["informado"]) == ("modulo", "extensao")


@pytest.mark.parametrize(
    ("regua", "herda"),
    [
        # Disse que roda dentro de outro e não disse qual: o ligado não entra no lugar.
        ({"campo": "nao", "dentro": "sim"}, False),
        ({"campo": "nao", "dentro": "sim", "pai": "nao-e-um-id"}, False),
        # Disse que não roda dentro de outro: fica o principal que ele já tem.
        ({"campo": "nao", "dentro": "nao"}, True),
    ],
)
def test_ca446_a_regua_enviada_que_diz_dentro_pede_o_principal_dela(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    regua,
    herda,
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ligado = apoio.registrar(cliente, csrf)
    ficha = _modulo_de(cliente, csrf, ligado)
    corpo = {"natureza_declarada": "extensao", "respostas_do_registro": regua}

    faltas = _previa(cliente, csrf, ficha, **corpo).json()["faltas"]
    r = _put(cliente, csrf, ficha, **corpo)

    falta = {"campo": "respostas_do_registro", "detalhe": "Escolha o sistema principal."}
    assert (falta not in faltas) is herda
    if herda:
        assert r.status_code == 200, r.text
        assert r.json()["classificacao"]["pai_id"] == ligado["id"]
    else:
        assert r.status_code == 422, r.text


def test_ca443_sem_principal_a_pergunta_continua_e_as_respostas_gravam(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    corpo = {"natureza_declarada": "modulo", "natureza_que_vale": "informado"}

    previa = _previa(cliente, csrf, ficha, **corpo).json()
    r = _put(cliente, csrf, ficha, **{**corpo, "natureza_que_vale": "respostas"})

    assert previa["natureza_a_escolher"]["informado"]["codigo"] == "modulo"
    falta = {"campo": "respostas_do_registro", "detalhe": "Escolha o sistema principal."}
    assert falta in previa["faltas"]
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"


def test_ca444_cada_envio_que_responde_a_pergunta_vai_ao_historico(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    corpo = {"natureza_declarada": "desenvolvida", "natureza_que_vale": "respostas"}
    antiga = dict(ficha)

    ficha = _put(cliente, csrf, ficha, **corpo).json()
    r = _put(cliente, csrf, ficha, **corpo)
    reenvio = _put(cliente, csrf, antiga, **corpo)

    assert r.status_code == 200, r.text
    # O reenvio com a versão antiga é recusado: não vira uma escolha a mais.
    assert reenvio.status_code == 409, reenvio.text
    assert len(_eventos(sessao, ficha["id"], "natureza_escolhida")) == 2


def test_ca446_da_extensao_para_outra_natureza_sai_o_principal_e_o_subtipo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf)
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "outro"}
    ficha = apoio.registrar(
        cliente, csrf, respostas_do_registro=regua, natureza_declarada="extensao"
    )
    assert ficha["classificacao"]["subtipo_extensao"]

    # Sem o principal, ele deixa de herdar onde roda: a edição o pede (como na etapa 2).
    r = _put(
        cliente,
        csrf,
        ficha,
        natureza_declarada="produto_mercado",
        natureza_que_vale="informado",
        hospedagens=apoio.ONDE_RODA_DOS_TESTES,
    )

    assert r.status_code == 200, r.text
    a = _ativo(sessao, ficha["id"])
    assert (a.natureza, a.pai_id, a.subtipo_extensao, a.parte_de_id) == (
        "produto_mercado",
        None,
        None,
        None,
    )


def test_ca446_a_natureza_nova_que_pede_produto_digital_sem_resposta_e_falta(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf, produto={})
    corpo = {"natureza_declarada": "desenvolvida", "natureza_que_vale": "informado"}

    previa = _previa(cliente, csrf, ficha, **corpo)
    r = _put(cliente, csrf, ficha, **corpo)

    assert "produto" in [f["campo"] for f in previa.json()["faltas"]]
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "produto"


def test_ca446_o_principal_so_da_regua_gravada_vale_para_o_modulo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao, modelo_gestao="ns")
    # A régua incompleta da carga diz só que ele roda dentro do principal.
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"]}
    _ativo(sessao, ficha["id"]).respostas_do_registro = regua
    sessao.commit()
    antes = dict(_ativo(sessao, ficha["id"]).respostas_do_registro)

    r = _put(cliente, csrf, ficha, natureza_declarada="modulo")

    assert r.status_code == 200, r.text
    c = r.json()["classificacao"]
    assert (c["natureza"], c["pai_id"]) == ("modulo", principal["id"])
    # A régua fica como estava; a resposta de produto segue vazia, sem resposta inventada.
    depois = dict(_ativo(sessao, ficha["id"]).respostas_do_registro)
    assert depois.pop("produto", {}) == {}
    assert depois == antes


def test_ca446_a_extensao_do_campo_fica_com_o_principal_do_modulo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf)
    ficha = _modulo_de(cliente, csrf, principal)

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

def test_ca443_com_a_regua_enviada_o_campo_e_o_informado(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    corpo = {"natureza_declarada": "desenvolvida", "respostas_do_registro": REGUA_MERCADO}

    previa = _previa(cliente, csrf, ficha, **corpo)
    r = _put(cliente, csrf, ficha, **corpo, natureza_que_vale="informado")

    divergencia = {"pelas_respostas": MERCADO, "informado": DESENVOLVIDA}
    assert previa.json()["natureza_a_escolher"] == divergencia
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "desenvolvida"
    assert _ativo(sessao, ficha["id"]).respostas_do_registro["quem"] == "fornecedor"


def test_ca443_com_a_regua_enviada_escolher_as_respostas_grava_a_da_regua(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    corpo = {
        "natureza_declarada": "automacao",
        "respostas_do_registro": REGUA_DESENVOLVIDA,
        "natureza_que_vale": "respostas",
    }

    r = _put(cliente, csrf, ficha, **corpo)

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "desenvolvida"
    (evento,) = _eventos(sessao, ficha["id"], "natureza_escolhida")
    assert (evento.dados["informado"], evento.dados["natureza_que_vale"]) == (
        "automacao",
        "desenvolvida",
    )


def _sem_triagem(cliente, csrf, sessao) -> dict:  # noqa: F811
    ficha = apoio.registrar(cliente, csrf)
    sessao.scalars(select(Triagem).where(Triagem.ativo_id == ficha["id"])).one().vigente = False
    sessao.commit()
    return cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()


def test_ca446_ca447_escolher_o_campo_sem_triagem_nao_pede_a_triagem(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _sem_triagem(cliente, csrf, sessao)
    todas = select(func.count()).select_from(Triagem).where(Triagem.ativo_id == ficha["id"])
    antes = sessao.scalar(todas)

    r = _put(cliente, csrf, ficha, natureza_declarada="desenvolvida", natureza_que_vale="informado")

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "desenvolvida"
    assert sessao.scalar(todas) == antes


def test_ca446_sem_triagem_escolher_as_respostas_nao_muda_a_classificacao(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _sem_triagem(cliente, csrf, sessao)

    r = _put(cliente, csrf, ficha, natureza_declarada="desenvolvida", natureza_que_vale="respostas")

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"
    assert _eventos(sessao, ficha["id"], "reclassificacao_feita") == []
    assert len(_eventos(sessao, ficha["id"], "natureza_escolhida")) == 1


def test_ca443_a_primeira_pre_checagem_ja_mostra_o_principal_que_o_campo_pede(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    previa = _previa(cliente, csrf, ficha, natureza_declarada="modulo").json()
    r = _put(cliente, csrf, ficha, natureza_declarada="modulo")

    assert previa["natureza_a_escolher"]["informado"]["codigo"] == "modulo"
    falta = {"campo": "respostas_do_registro", "detalhe": "Escolha o sistema principal."}
    assert falta in previa["faltas"]
    # O envio sem escolha pergunta antes; a falta só vale se a pessoa escolher o campo.
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "natureza_que_vale"


def test_ca446_sem_principal_as_outras_faltas_da_classificacao_aparecem_juntas(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao)

    previa = _previa(cliente, csrf, ficha, natureza_declarada="modulo", modelo_gestao="nao-existe")

    campos = [f["campo"] for f in previa.json()["faltas"]]
    assert "respostas_do_registro" in campos and "modelo_gestao" in campos


def test_ca444_a_primeira_escolha_com_o_campo_ja_gravado_pela_planilha_vai_ao_historico(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    # A planilha grava o campo sem mudar a classificação nem anotar escolha.
    _ativo(sessao, ficha["id"]).natureza_declarada = "desenvolvida"
    sessao.commit()
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    corpo = {"natureza_declarada": "desenvolvida", "natureza_que_vale": "respostas"}

    r = _put(cliente, csrf, ficha, **corpo)

    assert r.status_code == 200, r.text
    assert len(_eventos(sessao, ficha["id"], "natureza_escolhida")) == 1


def test_ca446_salvar_o_modal_de_novo_depois_de_escolher_o_campo_nao_pergunta(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    escolha = {"natureza_declarada": "desenvolvida", "natureza_que_vale": "informado"}
    ficha = _put(cliente, csrf, ficha, **escolha).json()
    assert ficha["classificacao"]["natureza"] == "desenvolvida"
    a = _ativo(sessao, ficha["id"])
    # O modal reaberto manda o campo com a natureza atual e a classificação gravada.
    modal = {
        "natureza_declarada": "desenvolvida",
        "respostas_do_registro": {
            k: v for k, v in a.respostas_do_registro.items() if k not in ("produto", "fornecedor")
        },
        "produto": a.respostas_do_registro.get("produto") or {},
        "modelo_gestao": a.modelo_gestao,
        "triagem": ficha["triagem"]["respostas"],
    }
    eventos = len(_eventos(sessao, ficha["id"], "natureza_escolhida"))

    previa = _previa(cliente, csrf, ficha, **modal)
    r = _put(cliente, csrf, ficha, **modal)

    assert previa.json()["natureza_a_escolher"] is None
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "desenvolvida"
    assert len(_eventos(sessao, ficha["id"], "natureza_escolhida")) == eventos
    assert len(_eventos(sessao, ficha["id"], "reclassificacao_feita")) == 1

    # Mudar a régua de verdade volta a perguntar, como na etapa 2.
    principal = apoio.registrar(cliente, csrf)
    dentro = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "mesmo"}
    outra = _previa(cliente, csrf, r.json(), **{**modal, "respostas_do_registro": dentro})

    assert outra.json()["natureza_a_escolher"]["pelas_respostas"]["codigo"] == "modulo"


def test_ca444_escolher_de_novo_depois_de_voltar_o_campo_anota_de_novo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    escolha = {"natureza_declarada": "desenvolvida", "natureza_que_vale": "respostas"}

    ficha = _put(cliente, csrf, ficha, **escolha).json()
    ficha = _put(cliente, csrf, ficha, natureza_declarada="produto_mercado").json()
    r = _put(cliente, csrf, ficha, **escolha)

    assert r.status_code == 200, r.text
    assert len(_eventos(sessao, ficha["id"], "natureza_escolhida")) == 2


def test_ca447_reenviar_com_a_triagem_nula_nao_pede_a_triagem(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao)
    sessao.scalars(select(Triagem).where(Triagem.ativo_id == ficha["id"])).one().vigente = False
    sessao.commit()
    corpo = {"natureza_declarada": "produto_mercado", "modelo_gestao": "ti", "triagem": None}

    r = _put(cliente, csrf, ficha, **corpo)
    previa = _previa(cliente, csrf, r.json(), **corpo)
    de_novo = _put(cliente, csrf, r.json(), **corpo)

    assert r.status_code == 200, r.text
    assert "triagem" not in [f["campo"] for f in previa.json()["faltas"]]
    assert de_novo.status_code == 200, de_novo.text


def test_ca446_o_principal_que_nao_existe_na_regua_enviada_e_recusado(cliente, sessao):  # noqa: F811
    from uuid import uuid4

    csrf = apoio.entra_com_papel(cliente, sessao)
    ligado = apoio.registrar(cliente, csrf)
    ficha = _modulo_de(cliente, csrf, ligado)
    regua = {"campo": "nao", "dentro": "sim", "pai": str(uuid4()), "quemDentro": "mesmo"}
    corpo = {
        "natureza_declarada": "extensao",
        "respostas_do_registro": regua,
        "natureza_que_vale": "informado",
    }

    r = _put(cliente, csrf, ficha, **corpo)

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "respostas_do_registro"
    a = _ativo(sessao, ficha["id"])
    assert (a.versao, a.natureza, str(a.pai_id)) == (ficha["versao"], "modulo", ligado["id"])


def test_ca447_triagem_nula_com_o_campo_em_jogo_mantem_a_triagem_e_o_selo(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    apoio.deixar_aprovavel(cliente, ficha["id"], sessao)
    assert cliente.post(f"/api/ativos/{ficha['id']}/selo", headers=csrf).status_code == 200
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    corpo = {
        "natureza_declarada": "desenvolvida",
        "natureza_que_vale": "respostas",
        "triagem": None,
    }

    r = _put(cliente, csrf, ficha, **corpo)
    de_novo = _put(cliente, csrf, r.json(), **corpo)

    assert r.status_code == 200, r.text
    assert de_novo.status_code == 200, de_novo.text
    assert de_novo.json()["selo"]["estado"] == "aprovado"
    assert _eventos(sessao, ficha["id"], "reclassificacao_feita") == []
    assert len(_eventos(sessao, ficha["id"], "natureza_escolhida")) == 2


def test_ca446_reenviar_a_gestao_nula_gravada_nao_pede_nada(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao)
    _ativo(sessao, ficha["id"]).modelo_gestao = None
    sessao.scalars(select(Triagem).where(Triagem.ativo_id == ficha["id"])).one().vigente = False
    sessao.commit()
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    ficha = _put(cliente, csrf, ficha, natureza_declarada="produto_mercado").json()
    assert _ativo(sessao, ficha["id"]).modelo_gestao is None
    na_fila = "classificacao_atualizada_na_fila"
    eventos = len(_eventos(sessao, ficha["id"], na_fila))
    modal = {"natureza_declarada": "produto_mercado", "modelo_gestao": None, "triagem": None}

    previa = _previa(cliente, csrf, ficha, **modal)
    r = _put(cliente, csrf, ficha, **modal)

    campos = {f["campo"] for f in previa.json()["faltas"]}
    assert not campos & {"triagem", "modelo_gestao", "respostas_do_registro", "produto"}
    assert previa.json()["natureza_a_escolher"] is None
    assert r.status_code == 200, r.text
    assert len(_eventos(sessao, ficha["id"], na_fila)) == eventos == 1


@pytest.mark.parametrize("gestao", [{}, {"modelo_gestao": None}], ids=["omitida", "nula"])
def test_ca445_ca446_o_campo_sem_gestao_deixa_o_ativo_na_fila(cliente, sessao, gestao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao)
    _ativo(sessao, ficha["id"]).modelo_gestao = None
    sessao.commit()
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    regua_antes = dict(_ativo(sessao, ficha["id"]).respostas_do_registro)
    corpo = {"natureza_declarada": "produto_mercado", **gestao}

    previa = _previa(cliente, csrf, ficha, **corpo)
    r = _put(cliente, csrf, ficha, **corpo)

    campos = {f["campo"] for f in previa.json()["faltas"]}
    assert not campos & {"triagem", "modelo_gestao", "respostas_do_registro", "produto"}
    assert r.status_code == 200, r.text
    assert (r.json()["classificacao"]["natureza"], r.json()["na_fila"]) == ("produto_mercado", True)
    a = _ativo(sessao, ficha["id"])
    assert (a.modelo_gestao, a.respostas_do_registro) == (None, regua_antes)


def test_ca443_ca446_a_regua_gravada_vence_uma_escolha_anterior_pelas_respostas(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    original = _ativo(sessao, ficha["id"])
    regua, camada = dict(original.respostas_do_registro), original.camada_arquitetura
    escolha = {"natureza_declarada": "desenvolvida", "natureza_que_vale": "informado"}
    ficha = _put(cliente, csrf, ficha, **escolha).json()
    assert ficha["classificacao"]["natureza"] == "desenvolvida"

    previa = _previa(cliente, csrf, ficha, natureza_declarada="automacao")
    r = _put(cliente, csrf, ficha, natureza_declarada="automacao", natureza_que_vale="respostas")

    pergunta = previa.json()["natureza_a_escolher"]
    assert (pergunta["pelas_respostas"]["codigo"], pergunta["informado"]["codigo"]) == (
        "produto_mercado",
        "automacao",
    )
    assert r.status_code == 200, r.text
    a = _ativo(sessao, ficha["id"])
    assert (a.natureza, a.camada_arquitetura, a.natureza_declarada) == (
        "produto_mercado",
        camada,
        "automacao",
    )
    assert a.respostas_do_registro == regua
    assert len(_eventos(sessao, ficha["id"], "natureza_escolhida")) == 2


def test_ca443_ca446_a_pergunta_do_campo_vem_antes_das_faltas_que_dependem_dela(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    corpo = {
        "natureza_declarada": "modulo",
        "respostas_do_registro": REGUA_DESENVOLVIDA,
        "produto": {},
    }

    previa = _previa(cliente, csrf, ficha, **corpo)
    r = _put(cliente, csrf, ficha, **corpo)

    campos = {f["campo"] for f in previa.json()["faltas"]}
    assert {"respostas_do_registro", "produto"} <= campos
    assert previa.json()["natureza_a_escolher"]["informado"]["codigo"] == "modulo"
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "natureza_que_vale"
    assert _ativo(sessao, ficha["id"]).versao == ficha["versao"]


def test_ca445_ca446_completar_a_gestao_com_a_regua_de_volta_mantem_a_natureza(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _da_fila_sem_regua(cliente, csrf, sessao)
    _ativo(sessao, ficha["id"]).modelo_gestao = None
    sessao.commit()
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    regua = _regua_gravada(sessao, ficha["id"])
    ficha = _put(cliente, csrf, ficha, natureza_declarada="produto_mercado").json()
    assert ficha["na_fila"]

    modal = {
        "natureza_declarada": "produto_mercado",
        "respostas_do_registro": regua,
        "modelo_gestao": "ti",
    }
    r = _put(cliente, csrf, ficha, **modal)

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"
    assert not r.json()["na_fila"]
    assert len(_eventos(sessao, ficha["id"], "classificacao_concluida")) == 1


@pytest.mark.parametrize("triagem", [{}, {"triagem": None}], ids=["omitida", "nula"])
def test_ca446_ca447_o_campo_nao_regrava_a_triagem_vigente(cliente, sessao, triagem):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    vigente = sessao.scalars(
        select(Triagem).where(Triagem.ativo_id == ficha["id"], Triagem.vigente)
    ).one()
    antes = (vigente.id, vigente.respondida_por, _ativo(sessao, ficha["id"]).profundidade)
    todas = select(func.count()).select_from(Triagem).where(Triagem.ativo_id == ficha["id"])
    n = sessao.scalar(todas)

    r = _put(
        cliente,
        csrf,
        ficha,
        natureza_declarada="desenvolvida",
        natureza_que_vale="informado",
        **triagem,
    )

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "desenvolvida"
    depois = sessao.scalars(
        select(Triagem).where(Triagem.ativo_id == ficha["id"], Triagem.vigente)
    ).one()
    a = _ativo(sessao, ficha["id"])
    assert (depois.id, depois.respondida_por, a.profundidade) == antes
    assert sessao.scalar(todas) == n


def test_ca446_o_principal_desativado_da_regua_nao_esconde_a_pergunta_do_campo(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf)
    ficha = _modulo_de(cliente, csrf, principal)
    r0 = _put(
        cliente,
        csrf,
        ficha,
        natureza_declarada="produto_mercado",
        natureza_que_vale="informado",
        hospedagens=apoio.ONDE_RODA_DOS_TESTES,
    )
    assert r0.status_code == 200, r0.text
    ficha = r0.json()
    assert ficha["classificacao"]["natureza"] == "produto_mercado"
    _ativo(sessao, principal["id"]).situacao = "desativado"
    sessao.commit()
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()

    previa = _previa(cliente, csrf, ficha, natureza_declarada="automacao")
    r = _put(cliente, csrf, ficha, natureza_declarada="automacao")
    informado = _put(
        cliente, csrf, ficha, natureza_declarada="automacao", natureza_que_vale="informado"
    )

    assert previa.status_code == 200, previa.text
    assert previa.json()["natureza_a_escolher"]["informado"]["codigo"] == "automacao"
    assert (r.status_code, r.json()["campo"]) == (422, "natureza_que_vale")
    assert informado.status_code == 200, informado.text
    assert informado.json()["classificacao"]["natureza"] == "automacao"


def test_ca446_o_campo_para_componente_aceita_ficar_sem_funcoes(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    corpo = {"natureza_declarada": "componente", "natureza_que_vale": "informado", "funcoes": []}

    previa = _previa(cliente, csrf, ficha, **corpo)
    r = _put(cliente, csrf, ficha, **corpo)

    assert "funcoes" not in {f["campo"] for f in previa.json()["faltas"]}
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "componente"


def _regua_gravada(sessao, id_) -> dict:  # noqa: F811
    """A régua gravada como o modal a devolve: sem o produto e o fornecedor."""
    gravada = _ativo(sessao, id_).respostas_do_registro
    return {k: v for k, v in gravada.items() if k not in {"produto", "fornecedor"}}


def test_ca446_a_regua_igual_com_chave_desconhecida_e_recusada(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    regua = _regua_gravada(sessao, ficha["id"])
    assert _put(cliente, csrf, ficha, respostas_do_registro=regua).status_code == 200
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()

    r = _put(cliente, csrf, ficha, respostas_do_registro={**regua, "quemDenttro": "outro"})

    assert r.status_code == 422, r.text
    assert r.json()["detalhe"] == "Resposta desconhecida: quemDenttro."
    assert _ativo(sessao, ficha["id"]).versao == ficha["versao"]


def test_ca446_a_regua_igual_com_respostas_em_branco_nao_regrava_a_regua(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    antes = dict(_ativo(sessao, ficha["id"]).respostas_do_registro)
    regua = {**_regua_gravada(sessao, ficha["id"]), "pai": "", "quemDentro": ""}

    r = _put(cliente, csrf, ficha, respostas_do_registro=regua, modelo_gestao="compartilhada")

    assert r.status_code == 200, r.text
    a = _ativo(sessao, ficha["id"])
    assert (a.modelo_gestao, a.respostas_do_registro) == ("compartilhada", antes)


def test_ca446_o_produto_antigo_reenviado_na_forma_de_hoje_nao_recalcula(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    a = _ativo(sessao, ficha["id"])
    a.respostas_do_registro = {
        **a.respostas_do_registro,
        "produto": {"po": "sim", "backlog": "sim", "metrica": "sim"},
    }
    sessao.scalars(select(Triagem).where(Triagem.ativo_id == ficha["id"])).one().vigente = False
    sessao.commit()
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()

    previa = _previa(cliente, csrf, ficha, produto={"produto": "sim"})
    r = _put(cliente, csrf, ficha, produto={"produto": "sim"})

    assert "triagem" not in {f["campo"] for f in previa.json()["faltas"]}
    assert r.status_code == 200, r.text


def test_ca446_a_falta_do_principal_na_previa_fica_na_ordem_e_sem_repetir(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    corpo = {
        "natureza_declarada": "modulo",
        "respostas_do_registro": REGUA_DESENVOLVIDA,
        "produto": {},
    }

    faltas = _previa(cliente, csrf, ficha, **corpo).json()["faltas"]

    campos = [f["campo"] for f in faltas]
    assert campos.count("respostas_do_registro") == 1
    assert campos.index("respostas_do_registro") < campos.index("produto")
