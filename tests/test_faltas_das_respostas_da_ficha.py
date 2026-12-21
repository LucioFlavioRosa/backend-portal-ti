"""A pré-checagem confere as respostas da ficha do corpo contra o ativo que vai nascer.

`POST /api/registro/faltas` e `POST /api/ativos` dão a mesma falta, com o campo da pergunta,
para a resposta que o envio recusaria ao gravar (CA-1 a CA-5 do plano da correção).
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from sqlalchemy import func, select

from app.banco.tabelas_ativos import Ativo, Resposta
from app.casos_de_uso import provisionar_usuario
from app.casos_de_uso.ler_ficha import contexto_lido, fonte_dos_derivados
from app.casos_de_uso.registrar_ativo import contexto_do_registro_novo
from app.casos_de_uso.registrar_ativo_completo import registrar_completo
from app.dominio.perguntas import SUPORTE_INTERNO
from app.esquemas.ativos import RegistroDeAtivo
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_registro_unico import _dono_comum

COMPONENTE = {"campo": "nao", "dentro": "nao", "uso": "b"}
REGUA_DESENVOLVIDA = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"}
NAO_SE_APLICA_AO_COMPONENTE = "Esta pergunta não se aplica a este ativo: componente técnico."
FORA_DAS_OPCOES = "Escolha uma das opções da pergunta."


def _ativos(sessao) -> int:  # noqa: F811
    return sessao.scalar(select(func.count()).select_from(Ativo))


def _componente(**ajustes) -> dict:
    return apoio.corpo_do_registro(
        respostas_do_registro=COMPONENTE, natureza_declarada="componente", **ajustes
    )


def _previa_e_envio(cliente, headers, corpo):  # noqa: F811
    previa = cliente.post("/api/registro/faltas", json=corpo, headers=headers)
    envio = cliente.post("/api/ativos", json=corpo, headers=headers)
    return previa, envio


def _assert_mesma_falta(previa, envio, campo: str, detalhe: str) -> None:
    """A pré-checagem lista a falta; o envio recusa com a mesma frase e o mesmo campo."""
    assert previa.status_code == 200, previa.text
    assert {"campo": campo, "detalhe": detalhe} in previa.json()["faltas"]
    assert envio.status_code == 422, envio.text
    assert (envio.json()["detalhe"], envio.json()["campo"]) == (detalhe, campo)


@pytest.mark.parametrize(
    "resposta",
    [
        {"pergunta_id": "i8", "valor": "Sim, testada"},
        {"pergunta_id": "s4", "valor": "SSO pelo Microsoft Entra ID"},
    ],
)
def test_ca1_ca2_componente_com_pergunta_dispensada_falta_nas_duas_vias(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    resposta,
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = _componente(respostas_da_ficha=[resposta])
    antes = _ativos(sessao)

    previa, envio = _previa_e_envio(cliente, csrf, corpo)

    _assert_mesma_falta(previa, envio, resposta["pergunta_id"], NAO_SE_APLICA_AO_COMPONENTE)
    assert _ativos(sessao) == antes


def test_ca1_cada_resposta_recusada_e_uma_falta(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = _componente(
        respostas_da_ficha=[
            {"pergunta_id": "i8", "valor": "Sim, testada"},
            {"pergunta_id": "o2", "valor": SUPORTE_INTERNO},
            {"pergunta_id": "s4", "nao_sei": True},
        ]
    )

    previa = cliente.post("/api/registro/faltas", json=corpo, headers=csrf)

    assert previa.status_code == 200, previa.text
    assert previa.json()["faltas"] == [
        {"campo": "i8", "detalhe": NAO_SE_APLICA_AO_COMPONENTE},
        {"campo": "s4", "detalhe": NAO_SE_APLICA_AO_COMPONENTE},
    ]


@pytest.mark.parametrize(
    ("resposta", "detalhe"),
    [
        ({"pergunta_id": "o2", "valor": "Opção que não existe"}, FORA_DAS_OPCOES),
        # A opção existe no catálogo, mas o modal de registro não a oferece.
        (
            {"pergunta_id": "o2", "valor": "Área de negócio + TI"},
            "Escolha quem dá suporte entre as opções do registro.",
        ),
        # Com a gestão da TI, o suporte pela própria área sai das opções (reaproveitar, §6.2).
        ({"pergunta_id": "o2", "valor": "A própria área de negócio"}, FORA_DAS_OPCOES),
        (
            {"pergunta_id": "o2", "valor": SUPORTE_INTERNO, "complemento": "Empresa X"},
            None,
        ),
        ({"pergunta_id": "o3", "valor": "março"}, "Informe o mês no formato aaaa-mm."),
        (
            {"pergunta_id": "i10", "valor": "Sim", "complemento": "Wiki"},
            "Esta pergunta não tem complemento: responda só Sim ou Não.",
        ),
        (
            {"pergunta_id": "o1", "valor": "x"},
            "Esta pergunta saiu da ficha e não recebe mais respostas.",
        ),
    ],
)
def test_ca3_opcao_recusada_falta_na_pre_checagem_e_no_envio(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    resposta,
    detalhe,
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(respostas_da_ficha=[resposta])
    antes = _ativos(sessao)

    previa, envio = _previa_e_envio(cliente, csrf, corpo)

    if detalhe is None:
        # O complemento do suporte interno não se grava, mas não recusa (CA-5).
        assert previa.json()["faltas"] == [], previa.text
        assert envio.status_code == 201, envio.text
        return
    _assert_mesma_falta(previa, envio, resposta["pergunta_id"], detalhe)
    assert _ativos(sessao) == antes


@pytest.mark.parametrize(
    ("hospedagens", "falta"),
    [(["ot"], True), (["saas"], False)],
)
def test_ca3_opcao_do_saas_fora_do_saas_falta(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    catalogo_antes_da_0042,
    hospedagens,
    falta,
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    resposta = {"pergunta_id": "i5", "valor": "Responsabilidade do fornecedor (SaaS)"}
    corpo = apoio.corpo_do_registro(hospedagens=hospedagens, respostas_da_ficha=[resposta])

    previa, envio = _previa_e_envio(cliente, csrf, corpo)

    if not falta:
        assert previa.json()["faltas"] == [], previa.text
        assert envio.status_code == 201, envio.text
        return
    _assert_mesma_falta(previa, envio, "i5", FORA_DAS_OPCOES)


def _assert_falta_e_recusa_do_acesso(previa, envio, campo: str, status: int) -> None:
    """A pré-checagem lista a falta com a frase que o envio dá no 403 ou no 404 (CA-208)."""
    assert previa.status_code == 200, previa.text
    assert envio.status_code == status, envio.text
    detalhe = envio.json()["detalhe"]
    assert {"campo": campo, "detalhe": detalhe} in previa.json()["faltas"]


def test_ca3_pergunta_restrita_falta_na_previa_e_o_envio_segue_403(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    catalogo_antes_da_0042,
):
    dono = _dono_comum(cliente, sessao)
    resposta = {"pergunta_id": "t2", "valor": "Parcialmente"}
    corpo = {**apoio.corpo_do_registro(respostas_da_ficha=[resposta]), "owner_id": None}
    antes = _ativos(sessao)

    previa, envio = _previa_e_envio(cliente, dono, corpo)

    _assert_falta_e_recusa_do_acesso(previa, envio, "t2", 403)
    assert envio.json()["detalhe"] == "Esta pergunta é restrita a quem decide sobre ela."
    assert _ativos(sessao) == antes


def test_ca3_pergunta_que_nao_existe_falta_na_previa_e_o_envio_segue_404(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    """A frase é a genérica do 404: a existência não ecoa o identificador."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(respostas_da_ficha=[{"pergunta_id": "zz9", "valor": "x"}])
    antes = _ativos(sessao)

    previa, envio = _previa_e_envio(cliente, csrf, corpo)

    _assert_falta_e_recusa_do_acesso(previa, envio, "zz9", 404)
    assert envio.json()["detalhe"] == "Registro não encontrado."
    assert _ativos(sessao) == antes


@pytest.mark.usefixtures("catalogo_antes_da_0042")
def test_ca3_restrita_com_outra_resposta_recusada_o_envio_segue_403(cliente, sessao):  # noqa: F811
    """A recusa de acesso vem antes das faltas no envio (CA-208); a prévia lista as duas."""
    dono = _dono_comum(cliente, sessao)
    respostas = [
        {"pergunta_id": "d4", "valor": "x"},
        {"pergunta_id": "o2", "valor": "Opção que não existe"},
    ]
    corpo = {**apoio.corpo_do_registro(respostas_da_ficha=respostas), "owner_id": None}
    antes = _ativos(sessao)

    previa, envio = _previa_e_envio(cliente, dono, corpo)

    assert [f["campo"] for f in previa.json()["faltas"]] == ["d4", "o2"], previa.text
    assert envio.status_code == 403, envio.text
    assert _ativos(sessao) == antes


def test_ca3_principal_que_nao_e_id_falta_na_regua_sem_erro(cliente, sessao):  # noqa: F811
    """A régua com principal malformado falta pela régua; as respostas esperam por ela."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    regua = {"campo": "nao", "dentro": "sim", "pai": "nao-e-um-id", "quemDentro": "mesmo"}
    corpo = apoio.corpo_do_registro(
        respostas_do_registro=regua,
        respostas_da_ficha=[{"pergunta_id": "o2", "valor": SUPORTE_INTERNO}],
    )

    previa, envio = _previa_e_envio(cliente, csrf, corpo)

    assert previa.status_code == 200, previa.text
    assert "respostas_do_registro" in [f["campo"] for f in previa.json()["faltas"]]
    assert envio.status_code == 422, envio.text


def test_ca5_componente_com_as_perguntas_que_valem_passa_e_grava(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = _componente(
        respostas_da_ficha=[
            {"pergunta_id": "o2", "valor": SUPORTE_INTERNO},
            {"pergunta_id": "i10", "valor": "Sim"},
        ],
        sem_dados=True,
    )

    previa, envio = _previa_e_envio(cliente, csrf, corpo)

    assert previa.json()["faltas"] == [], previa.text
    assert envio.status_code == 201, envio.text
    assert envio.json()["classificacao"]["natureza"] == "componente"
    gravadas = sessao.execute(
        select(Resposta.pergunta_id, Resposta.valor).where(Resposta.ativo_id == envio.json()["id"])
    ).all()
    assert set(gravadas) >= {("o2", SUPORTE_INTERNO), ("i10", "Sim")}


# -- CA-4: o contexto previsto é o que o ativo gravado lê ---------------------------------


def _autor(sessao):  # noqa: F811
    return provisionar_usuario.carregar(sessao, apoio.usuario_com_papel(sessao, "superusuario").id)


def _corpo_previsto(sessao, natureza: str) -> dict:  # noqa: F811
    """Um corpo de cada natureza, com a herança de onde roda quando a natureza herda."""
    if natureza == "modulo":
        pai = apoio.registrar_como_carga(sessao, hospedagens=["azure"])
        regua = {"campo": "nao", "dentro": "sim", "pai": pai["id"], "quemDentro": "mesmo"}
        return apoio.corpo_do_registro(_sessao=sessao, respostas_do_registro=regua)
    if natureza == "dados":
        plataforma = apoio.registrar_como_carga(
            sessao, respostas_do_registro=COMPONENTE, hospedagens=["azure"]
        )
        regua = {"campo": "nao", "dentro": "nao", "uso": "d", "quem": "ti"}
        return apoio.corpo_do_registro(
            _sessao=sessao, respostas_do_registro=regua, ferramenta_id=plataforma["id"]
        )
    if natureza == "componente":
        return apoio.corpo_do_registro(
            _sessao=sessao, respostas_do_registro=COMPONENTE, hospedagens=["saas"]
        )
    return apoio.corpo_do_registro(
        _sessao=sessao, respostas_do_registro=REGUA_DESENVOLVIDA, produto={"produto": "sim"}
    )


def _confere_a_previsao(sessao, dados, *, como_pendencia: bool = False):  # noqa: F811
    """Prevê, registra e compara com o que o ativo gravado lê; devolve o contexto previsto."""
    ctx, fonte = contexto_do_registro_novo(sessao, dados, como_pendencia=como_pendencia)
    ficha = registrar_completo(sessao, dados, _autor(sessao), como_pendencia=como_pendencia)

    a = sessao.get(Ativo, ficha.id)
    # Profundidade e criticidade ficam fora da previsão: nenhuma regra da resposta as lê.
    assert ctx == replace(contexto_lido(sessao, a), profundidade=None, criticidade=None)
    assert fonte == fonte_dos_derivados(sessao, a)
    return ctx


@pytest.mark.parametrize("natureza", ["modulo", "dados", "componente", "desenvolvida"])
def test_ca4_contexto_previsto_e_o_do_ativo_gravado(sessao, natureza):  # noqa: F811
    dados = RegistroDeAtivo.model_validate(_corpo_previsto(sessao, natureza))

    ctx = _confere_a_previsao(sessao, dados)

    assert ctx.natureza == natureza
    if natureza in ("modulo", "dados"):
        assert ctx.herda_de and ctx.hospedagens == ("azure",)


@pytest.mark.parametrize(
    ("ajustes", "esperado"),
    [
        # A natureza informada vale no lugar da das respostas.
        (
            {
                "respostas_do_registro": REGUA_DESENVOLVIDA,
                "natureza_declarada": "produto_mercado",
                "natureza_que_vale": "informado",
            },
            {"natureza": "produto_mercado"},
        ),
        ({"modelo_gestao": "ns"}, {"gestao": None}),
        ({"hospedagens": [], "campos_nao_sei": ["onde_roda"]}, {"hospedagens": ("confirmar",)}),
    ],
)
def test_ca4_contexto_previsto_com_escolha_e_nao_sei(sessao, ajustes, esperado):  # noqa: F811
    dados = RegistroDeAtivo.model_validate(apoio.corpo_do_registro(_sessao=sessao, **ajustes))

    ctx = _confere_a_previsao(sessao, dados)

    assert {k: getattr(ctx, k) for k in esperado} == esperado


def test_ca4_contexto_previsto_pela_planilha_com_a_proposta_do_saas(sessao):  # noqa: F811
    """Sem onde roda, o produto de mercado gerido pelo fornecedor nasce com a proposta SaaS."""
    corpo = apoio.corpo_do_registro(_sessao=sessao, hospedagens=[], modelo_gestao="fornecedor")
    dados = RegistroDeAtivo.model_validate(corpo)

    ctx = _confere_a_previsao(sessao, dados, como_pendencia=True)

    assert ctx.hospedagens == ("saas",)
