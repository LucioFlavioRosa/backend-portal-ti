"""Escolher o tipo ao gravar (CA-442 a CA-445).

Na edição (`PUT /api/ativos/{id}/registro` e a pré-checagem), a régua, a gestão, o produto
digital e a triagem são editáveis e a classificação é recalculada pela regra de sempre. Quando o
tipo das respostas diverge do informado (o tipo da ficha, na edição; o declarado, no registro
novo), o envio pede a escolha de qual vale; as pré-checagens mostram a divergência antes. O
histórico guarda a divergência, a escolha, quem e quando.
"""

from __future__ import annotations

import pytest
from sqlalchemy import delete, func, select

from app.banco.tabelas_ativos import Ativo, AtivoEvento, AtivoHospedagem, Triagem
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

MERCADO = {"codigo": "produto_mercado", "rotulo": "Produto de mercado"}
DESENVOLVIDA = {"codigo": "desenvolvida", "rotulo": "Solução desenvolvida"}
#: A régua do corpo padrão com "quem construiu" = a TI: o tipo das respostas vira desenvolvida.
REGUA_DESENVOLVIDA = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"}
REGUA_MERCADO = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "fornecedor"}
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
            select(AtivoEvento)
            .where(AtivoEvento.ativo_id == id_, AtivoEvento.tipo == tipo)
            .order_by(AtivoEvento.id)
        )
    )


def _corpo_divergente(**ajustes) -> dict:
    """Um registro novo em que as respostas dão produto de mercado e a pessoa deu desenvolvida."""
    return apoio.corpo_do_registro(
        natureza_declarada="desenvolvida", **{"natureza_que_vale": None, **ajustes}
    )


# Registro novo ------------------------------------------------------------------------------


def test_ca443_a_pre_checagem_do_registro_novo_mostra_a_divergencia(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)

    r = cliente.post("/api/registro/faltas", json=_corpo_divergente(), headers=csrf)

    assert r.status_code == 200, r.text
    assert r.json()["faltas"] == []
    divergencia = {"pelas_respostas": MERCADO, "informado": DESENVOLVIDA}
    assert r.json()["natureza_a_escolher"] == divergencia


def test_ca443_sem_divergencia_a_pre_checagem_devolve_nulo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)

    r = cliente.post("/api/registro/faltas", json=apoio.corpo_do_registro(), headers=csrf)

    assert r.status_code == 200, r.text
    assert r.json()["natureza_a_escolher"] is None


def test_ca443_registro_novo_com_divergencia_e_sem_escolha_e_recusado(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = _corpo_divergente()

    r = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert r.status_code == 422, r.text
    corpo_da_recusa = r.json()
    assert corpo_da_recusa["campo"] == "natureza_que_vale"
    assert corpo_da_recusa["detalhe"] == FRASE.format("Produto de mercado", "Solução desenvolvida")
    assert corpo_da_recusa["natureza_a_escolher"] == {
        "pelas_respostas": MERCADO,
        "informado": DESENVOLVIDA,
    }
    assert sessao.scalar(select(func.count()).where(Ativo.nome == corpo["nome"])) == 0


@pytest.mark.parametrize(
    ("escolha", "natureza"), [("respostas", "produto_mercado"), ("informado", "desenvolvida")]
)
def test_ca443_ca444_registro_novo_grava_o_tipo_escolhido_e_o_historico_guarda_a_escolha(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    escolha,
    natureza,
):
    csrf = apoio.entra_com_papel(cliente, sessao)

    r = cliente.post("/api/ativos", json=_corpo_divergente(natureza_que_vale=escolha), headers=csrf)

    assert r.status_code == 201, r.text
    ficha = r.json()
    assert ficha["classificacao"]["natureza"] == natureza
    a = _ativo(sessao, ficha["id"])
    assert a.natureza_declarada == "desenvolvida"
    # As respostas ficam como vieram, com qualquer escolha.
    assert a.respostas_do_registro["quem"] == "fornecedor"
    (evento,) = _eventos(sessao, ficha["id"], "natureza_escolhida")
    assert evento.dados == {
        "pelas_respostas": "produto_mercado",
        "informado": "desenvolvida",
        "escolha": escolha,
        "natureza_que_vale": natureza,
    }
    assert evento.por is not None and evento.ocorrido_em is not None
    historico = cliente.get(f"/api/ativos/{ficha['id']}/historico", headers=csrf).json()
    item = next(i for i in historico if i["tipo"] == "natureza_escolhida")
    assert "Produto de mercado" in item["texto"] and "Solução desenvolvida" in item["texto"]
    assert item["por"]


def test_ca443_o_tipo_informado_sem_o_que_ele_precisa_e_recusado_dizendo_o_que_falta(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(natureza_declarada="extensao", natureza_que_vale="informado")

    previa = cliente.post("/api/registro/faltas", json=corpo, headers=csrf).json()
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "natureza_que_vale"
    assert "sistema principal" in r.json()["detalhe"]
    assert [f["campo"] for f in previa["faltas"]] == ["natureza_que_vale"]


def test_ca443_extensao_informada_com_o_principal_da_regua_grava_coerente(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf)
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "mesmo"}
    corpo = apoio.corpo_do_registro(
        respostas_do_registro=regua, natureza_declarada="extensao", natureza_que_vale="informado"
    )

    r = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert r.status_code == 422, r.text
    assert "quem fez esta parte" in r.json()["detalhe"]

    corpo["respostas_do_registro"] |= {"quemDentro": "outro"}
    corpo["natureza_declarada"] = "modulo"
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert r.status_code == 201, r.text
    c = r.json()["classificacao"]
    assert (c["natureza"], c["pai_id"], c["subtipo_extensao"]) == ("modulo", principal["id"], None)


def test_ca443_o_informado_sem_principal_nao_herda_do_principal_da_regua(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf)
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "mesmo"}
    corpo = apoio.corpo_do_registro(
        respostas_do_registro=regua,
        natureza_declarada="produto_mercado",
        natureza_que_vale="informado",
        hospedagens=apoio.ONDE_RODA_DOS_TESTES,
    )

    previa = cliente.post("/api/registro/faltas", json=corpo, headers=csrf)
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert previa.json()["faltas"] == []
    assert r.status_code == 201, r.text
    c = r.json()["classificacao"]
    assert (c["natureza"], c["pai_id"]) == ("produto_mercado", None)
    assert _ativo(sessao, r.json()["id"]).respostas_do_registro["pai"] == principal["id"]


def test_ca443_a_planilha_nao_pergunta_e_vale_a_natureza_das_respostas(sessao):  # noqa: F811
    from app.casos_de_uso import provisionar_usuario, registrar_ativo
    from app.esquemas.ativos import RegistroDeAtivo

    autor = provisionar_usuario.carregar(sessao, apoio.usuario_com_papel(sessao, "superusuario").id)
    corpo = RegistroDeAtivo.model_validate(_corpo_divergente(natureza_que_vale="informado"))

    ficha = registrar_ativo.registrar(sessao, corpo, autor, como_pendencia=True)

    assert ficha.classificacao.natureza == "produto_mercado"
    assert _eventos(sessao, ficha.id, "natureza_escolhida") == []


def test_ca443_sem_divergencia_a_escolha_e_ignorada_e_nada_vai_ao_historico(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)

    ficha = apoio.registrar(cliente, csrf, natureza_que_vale="informado")

    assert ficha["classificacao"]["natureza"] == "produto_mercado"
    assert _eventos(sessao, ficha["id"], "natureza_escolhida") == []


# Edição ------------------------------------------------------------------------------------


def test_ca442_ca443_a_edicao_da_regua_que_muda_o_tipo_pede_a_escolha(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    previa = _previa(cliente, csrf, ficha, respostas_do_registro=REGUA_DESENVOLVIDA)
    r = _put(cliente, csrf, ficha, respostas_do_registro=REGUA_DESENVOLVIDA)

    assert previa.status_code == 200, previa.text
    divergencia = {"pelas_respostas": DESENVOLVIDA, "informado": MERCADO}
    assert previa.json()["natureza_a_escolher"] == divergencia
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "natureza_que_vale"
    assert r.json()["detalhe"] == FRASE.format("Solução desenvolvida", "Produto de mercado")
    assert r.json()["natureza_a_escolher"] == divergencia
    a = _ativo(sessao, ficha["id"])
    assert (a.versao, a.natureza, a.respostas_do_registro["quem"]) == (
        ficha["versao"],
        "produto_mercado",
        "fornecedor",
    )


def test_ca442_ca444_escolher_as_respostas_aplica_a_classificacao_inteira(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(
        cliente,
        csrf,
        ficha,
        respostas_do_registro=REGUA_DESENVOLVIDA,
        produto={"produto": "sim"},
        natureza_que_vale="respostas",
    )

    assert r.status_code == 200, r.text
    c = r.json()["classificacao"]
    assert (c["natureza"], c["produto_digital"]) == ("desenvolvida", True)
    a = _ativo(sessao, ficha["id"])
    # As respostas ficam como vieram; o fornecedor gravado fica.
    assert a.respostas_do_registro == {
        **REGUA_DESENVOLVIDA,
        "produto": {"produto": "sim"},
        "fornecedor": "Fornecedor de teste",
    }
    assert a.classificacao_origem == "reclassificada"
    (evento,) = _eventos(sessao, ficha["id"], "natureza_escolhida")
    assert evento.dados == {
        "pelas_respostas": "desenvolvida",
        "informado": "produto_mercado",
        "escolha": "respostas",
        "natureza_que_vale": "desenvolvida",
    }
    assert len(_eventos(sessao, ficha["id"], "reclassificacao_feita")) == 1


def test_ca442_ca443_escolher_o_informado_mantem_o_natureza_da_ficha(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    antes = _ativo(sessao, ficha["id"])
    camada = antes.camada_arquitetura

    r = _put(
        cliente,
        csrf,
        ficha,
        respostas_do_registro=REGUA_DESENVOLVIDA,
        modelo_gestao="compartilhada",
        triagem=["nao", "nao", "nao", "nao"],
        natureza_que_vale="informado",
    )

    assert r.status_code == 200, r.text
    a = _ativo(sessao, ficha["id"])
    assert (a.natureza, a.pai_id, a.subtipo_extensao, a.camada_arquitetura) == (
        "produto_mercado",
        None,
        None,
        camada,
    )
    # A gestão, a triagem e as respostas seguem o pedido.
    assert a.modelo_gestao == "compartilhada"
    assert a.respostas_do_registro["quem"] == "ti"
    vigente = sessao.scalar(select(Triagem).where(Triagem.ativo_id == a.id, Triagem.vigente))
    assert vigente.respostas == ["nao", "nao", "nao", "nao"]
    (evento,) = _eventos(sessao, ficha["id"], "natureza_escolhida")
    assert (evento.dados["escolha"], evento.dados["natureza_que_vale"]) == (
        "informado",
        "produto_mercado",
    )


def test_ca443_depois_de_escolher_o_informado_editar_a_gestao_nao_pergunta_de_novo(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    escolha = {"respostas_do_registro": REGUA_DESENVOLVIDA, "natureza_que_vale": "informado"}
    ficha = _put(cliente, csrf, ficha, **escolha).json()

    previa = _previa(cliente, csrf, ficha, modelo_gestao="compartilhada")
    r = _put(cliente, csrf, ficha, modelo_gestao="compartilhada")

    assert previa.json()["natureza_a_escolher"] is None
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"
    assert r.json()["classificacao"]["modelo_gestao"] == "compartilhada"
    de_novo = _put(cliente, csrf, r.json(), **escolha)
    assert de_novo.status_code == 200, de_novo.text
    assert len(_eventos(sessao, ficha["id"], "natureza_escolhida")) == 1


def _modulo(cliente, csrf) -> dict:  # noqa: F811
    principal = apoio.registrar(cliente, csrf)
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "mesmo"}
    ficha = apoio.registrar(cliente, csrf, respostas_do_registro=regua, natureza_declarada="modulo")
    assert ficha["classificacao"]["natureza"] == "modulo"
    return ficha


def test_ca443_o_modulo_mantido_pelo_informado_segue_com_o_principal_e_a_heranca(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _modulo(cliente, csrf)
    corpo = {"respostas_do_registro": REGUA_MERCADO, "natureza_que_vale": "informado"}
    # Sem onde roda gravado, a gravação volta a copiá-lo do principal que a natureza mantém.
    sessao.execute(delete(AtivoHospedagem).where(AtivoHospedagem.ativo_id == ficha["id"]))
    sessao.commit()

    previa = _previa(cliente, csrf, ficha, **corpo)
    r = _put(cliente, csrf, ficha, **corpo)

    assert previa.json()["faltas"] == []
    assert r.status_code == 200, r.text
    c = r.json()["classificacao"]
    assert (c["natureza"], c["pai_id"]) == ("modulo", ficha["classificacao"]["pai_id"])
    onde_roda = select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == ficha["id"])
    assert list(sessao.scalars(onde_roda)) == apoio.ONDE_RODA_DOS_TESTES


def test_ca442_o_modulo_que_vira_independente_passa_a_pedir_onde_roda_mesmo_com_outra_falta(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _modulo(cliente, csrf)
    corpo = {
        "respostas_do_registro": REGUA_MERCADO,
        "natureza_que_vale": "respostas",
        "triagem": ["sim"],
    }

    previa = _previa(cliente, csrf, ficha, **corpo)
    r = _put(cliente, csrf, ficha, **corpo)

    assert {"onde_roda", "triagem"} <= {f["campo"] for f in previa.json()["faltas"]}
    assert r.status_code == 422, r.text


def test_ca442_principal_desativado_escolhido_agora_na_regua_e_recusado_mesmo_com_o_informado(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf)
    ficha = apoio.registrar(cliente, csrf)
    _ativo(sessao, principal["id"]).situacao = "desativado"
    sessao.commit()
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "mesmo"}

    r = _put(cliente, csrf, ficha, respostas_do_registro=regua, natureza_que_vale="informado")

    assert r.status_code == 422, r.text
    assert "desativado" in r.json()["detalhe"]
    assert _ativo(sessao, ficha["id"]).versao == ficha["versao"]


def test_ca442_gestao_fora_da_lista_e_falta_tambem_no_componente(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    componente = {"campo": "nao", "dentro": "nao", "uso": "b"}
    ficha = apoio.registrar(
        cliente, csrf, respostas_do_registro=componente, natureza_declarada="componente"
    )
    assert ficha["classificacao"]["natureza"] == "componente"

    r = _put(cliente, csrf, ficha, modelo_gestao="nao-existe")

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "modelo_gestao"


def test_ca442_a_desenvolvida_sem_produto_antigo_edita_so_a_gestao(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(
        cliente,
        csrf,
        respostas_do_registro=REGUA_DESENVOLVIDA,
        natureza_declarada="desenvolvida",
        produto={"produto": "nao"},
    )
    a = _ativo(sessao, ficha["id"])
    # A pendência antiga: o registro gravado antes de o produto digital ser perguntado.
    a.respostas_do_registro = {**a.respostas_do_registro, "produto": {}}
    sessao.commit()

    r = _put(cliente, csrf, ficha, modelo_gestao="compartilhada")

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["modelo_gestao"] == "compartilhada"


def test_ca442_editar_so_a_gestao_recalcula_sem_divergencia(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    previa = _previa(cliente, csrf, ficha, modelo_gestao="compartilhada")
    r = _put(cliente, csrf, ficha, modelo_gestao="compartilhada")

    assert previa.json()["natureza_a_escolher"] is None
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["modelo_gestao"] == "compartilhada"
    assert _eventos(sessao, ficha["id"], "natureza_escolhida") == []
    assert len(_eventos(sessao, ficha["id"], "reclassificacao_feita")) == 1


def test_ca442_mandar_a_classificacao_que_ja_esta_gravada_nao_muda_nada(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(
        cliente,
        csrf,
        ficha,
        respostas_do_registro=REGUA_MERCADO,
        modelo_gestao="ti",
        produto={"produto": "nao"},
        triagem=["sim", "nao", "nao_sei", "nao"],
    )

    assert r.status_code == 200, r.text
    assert _eventos(sessao, ficha["id"], "reclassificacao_feita") == []
    triagens = sessao.scalar(select(func.count()).where(Triagem.ativo_id == ficha["id"]))
    assert triagens == 1


def test_ca442_mudar_a_classificacao_quebra_o_selo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    apoio.deixar_aprovavel(cliente, ficha["id"], sessao)
    assert cliente.post(f"/api/ativos/{ficha['id']}/selo", headers=csrf).status_code == 200
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()

    r = _put(cliente, csrf, ficha, modelo_gestao="compartilhada")

    assert r.status_code == 200, r.text
    assert r.json()["selo"]["estado"] != "aprovado"
    assert "Classificação alterada (reclassificação)" in r.json()["selo"]["motivos"]


_REGUA_DESENVOLVIDA_SEM_PRODUTO = {
    "respostas_do_registro": REGUA_DESENVOLVIDA,
    "natureza_que_vale": "respostas",
}


@pytest.mark.parametrize(
    ("corpo", "campo"),
    [
        ({"respostas_do_registro": {"campo": "nao"}}, "respostas_do_registro"),
        ({"respostas_do_registro": {**REGUA_MERCADO, "fornecedor": "X"}}, "fornecedor"),
        ({"modelo_gestao": "nao-existe"}, "modelo_gestao"),
        ({"triagem": ["sim"]}, "triagem"),
        (_REGUA_DESENVOLVIDA_SEM_PRODUTO, "produto"),
        # Fora de sim/não, a recusa é a do registro novo (sem campo).
        ({"produto": {"produto": "talvez"}}, None),
    ],
)
def test_ca442_regua_incompleta_ou_invalida_na_edicao_e_422_e_nada_grava(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    corpo,
    campo,
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf, produto={})

    r = _put(cliente, csrf, ficha, **corpo)

    assert r.status_code == 422, r.text
    assert r.json().get("campo") == campo
    assert _ativo(sessao, ficha["id"]).versao == ficha["versao"]


@pytest.mark.parametrize("derivado", ["natureza", "pai_id", "profundidade", "camada_arquitetura"])
def test_ca442_os_derivados_seguem_fora_da_edicao(cliente, sessao, derivado):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(cliente, csrf, ficha, **{derivado: "x"})

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == derivado
    assert "saem das respostas" in r.json()["detalhe"]


def test_ca445_o_ativo_na_fila_sai_dela_quando_a_edicao_grava_tipo_e_gestao(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar_como_carga(sessao, modelo_gestao="ns")
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    assert ficha["na_fila"]

    r = _put(cliente, csrf, ficha, modelo_gestao="ti")

    assert r.status_code == 200, r.text
    assert not r.json()["na_fila"]
    a = _ativo(sessao, ficha["id"])
    classificacao = (a.natureza, a.modelo_gestao, a.classificacao_origem)
    assert classificacao == ("produto_mercado", "ti", "fila")
    assert len(_eventos(sessao, ficha["id"], "classificacao_concluida")) == 1


def test_ca445_o_ativo_sem_tipo_ganha_o_das_respostas_sem_pergunta(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar_como_carga(sessao, respostas_do_registro={"campo": "ns"})
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    assert ficha["na_fila"] and ficha["classificacao"]["natureza"] is None

    previa = _previa(cliente, csrf, ficha, respostas_do_registro=REGUA_MERCADO)
    r = _put(cliente, csrf, ficha, respostas_do_registro=REGUA_MERCADO)

    assert previa.json()["natureza_a_escolher"] is None
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "produto_mercado"
    assert not r.json()["na_fila"]


def test_ca445_gestao_em_nao_sei_deixa_o_ativo_na_fila_sem_concluir(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar_como_carga(sessao, modelo_gestao="ns")
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()

    r = _put(cliente, csrf, ficha, triagem=["nao", "nao", "nao", "nao"])

    assert r.status_code == 200, r.text
    assert r.json()["na_fila"]
    a = _ativo(sessao, ficha["id"])
    assert (a.modelo_gestao, a.gestao_confirmada) == (None, False)
    assert _eventos(sessao, ficha["id"], "classificacao_concluida") == []
    assert len(_eventos(sessao, ficha["id"], "classificacao_atualizada_na_fila")) == 1


def test_ca442_o_ativo_de_carga_sem_regua_edita_a_gestao_e_mantem_a_natureza(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar_como_carga(sessao)
    # O ativo da carga antiga tem natureza e nenhuma resposta da régua gravada.
    _ativo(sessao, ficha["id"]).respostas_do_registro = {}
    sessao.commit()
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    natureza = ficha["classificacao"]["natureza"]
    assert natureza

    r = _put(cliente, csrf, ficha, modelo_gestao="compartilhada")

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == natureza
    assert r.json()["classificacao"]["modelo_gestao"] == "compartilhada"


def test_ca442_o_owner_do_ativo_edita_a_classificacao(cliente, sessao):  # noqa: F811
    admin = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, admin)
    csrf = apoio.entra(cliente, apoio.owner(sessao, ficha["id"]))

    r = _put(
        cliente,
        csrf,
        ficha,
        respostas_do_registro=REGUA_DESENVOLVIDA,
        produto={"produto": "nao"},
        natureza_que_vale="respostas",
    )

    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["natureza"] == "desenvolvida"


@pytest.mark.parametrize("papel", ["owner", "comum"])
def test_ca442_owner_de_outro_ativo_e_comum_levam_403_ao_editar_a_classificacao(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    papel,
):
    admin = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, admin)
    csrf = apoio.entra_com_papel(cliente, sessao, papel)
    corpo = {"respostas_do_registro": REGUA_DESENVOLVIDA, "natureza_que_vale": "respostas"}

    assert _put(cliente, csrf, ficha, **corpo).status_code == 403
    assert _previa(cliente, csrf, ficha, **corpo).status_code == 403
    assert _ativo(sessao, ficha["id"]).natureza == "produto_mercado"
