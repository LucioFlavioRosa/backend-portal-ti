"""Governança dos itens do Inventário de Agentes de IA (IA-6): responsável, revisão, desativação.

As nove fixtures entram pela rota de importação; as ações vão pela API (CA-20 a CA-25).
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.dominio import governanca_do_inventario_ia as regra
from tests import apoio_de_ativos as apoio
from tests.test_painel_inventario_ia import (  # noqa: F401 - fixtures da suíte
    URL,
    _cache_limpo,
    _engine,
    _get,
    _importar,
    carregado,
    cliente,
    csrf,
    guardados,
    limite,
    sessao,
)

RESPONSAVEL = "responsavel.teste@exemplo.invalid"


def _um(cliente, csrf, **filtro):  # noqa: F811
    """A chave do primeiro item do filtro."""
    return _get(cliente, csrf, "/itens", **filtro)["itens"][0]["chave_item"]


def _totais(cliente, csrf):  # noqa: F811
    return {a["codigo"]: a["total"] for a in _get(cliente, csrf, "/alertas")}


def _responsavel(cliente, csrf, chave, versao, email=RESPONSAVEL, **extra):  # noqa: F811
    corpo = {"email": email, "versao": versao, **extra}
    return cliente.put(f"{URL}/itens/{chave}/responsavel", json=corpo, headers=csrf)


def _desativacao(cliente, csrf, chave, marcado, versao):  # noqa: F811
    corpo = {"marcado": marcado, "versao": versao}
    return cliente.put(f"{URL}/itens/{chave}/desativacao", json=corpo, headers=csrf)


# -- CA-20 ----------------------------------------------------------------------------------------


def test_atribuir_responsavel_tira_os_alertas_de_sem_dono(carregado, csrf):  # noqa: F811
    chave = _um(carregado, csrf, alerta="sp_sem_dono")
    antes = _totais(carregado, csrf)
    resposta = _responsavel(carregado, csrf, chave, 0, observacao="dono combinado")
    assert resposta.status_code == 200, resposta.text
    ficha = resposta.json()
    assert ficha["responsavel_email"] == RESPONSAVEL and ficha["responsavel_origem"] == "portal"
    assert ficha["tem_dono"] and ficha["versao"] == 1
    assert not {"sem_dono", "sp_sem_dono"} & {a["codigo"] for a in ficha["alertas"]}
    depois = _totais(carregado, csrf)
    assert depois["sem_dono"] == antes["sem_dono"] - 1
    assert depois["sp_sem_dono"] == antes["sp_sem_dono"] - 1
    assert ficha["empresa"] == "exemplo.invalid"


def test_versao_desatualizada_e_409_e_nao_grava(carregado, csrf):  # noqa: F811
    chave = _um(carregado, csrf, alerta="sem_dono")
    assert _responsavel(carregado, csrf, chave, 0).status_code == 200
    velha = _responsavel(carregado, csrf, chave, 0, email="outro@exemplo.invalid")
    assert velha.status_code == 409 and "Recarregue" in velha.json()["detalhe"]
    ficha = _get(carregado, csrf, f"/itens/{chave}")
    assert ficha["responsavel_email"] == RESPONSAVEL and len(ficha["historico"]) == 1
    assert _desativacao(carregado, csrf, chave, True, 0).status_code == 409


@pytest.mark.parametrize("email", ["sem-arroba", "", "a@b", "x" * 250 + "@exemplo.invalid"])
def test_e_mail_invalido_e_422(carregado, csrf, email):  # noqa: F811
    chave = _um(carregado, csrf)
    assert _responsavel(carregado, csrf, chave, 0, email=email).status_code == 422


def test_observacao_acima_de_500_caracteres_e_422(carregado, csrf):  # noqa: F811
    chave = _um(carregado, csrf)
    resposta = _responsavel(carregado, csrf, chave, 0, observacao="x" * 501)
    assert resposta.status_code == 422


# -- CA-21 ----------------------------------------------------------------------------------------


def test_pedir_revisao_sem_responsavel_e_recusado_com_orientacao(carregado, csrf):  # noqa: F811
    chave = _um(carregado, csrf, alerta="sem_dono")
    resposta = carregado.post(f"{URL}/itens/{chave}/revisoes", headers=csrf)
    assert resposta.status_code == 409
    assert "Atribua um responsável" in resposta.json()["detalhe"]
    assert _get(carregado, csrf, f"/itens/{chave}")["historico"] == []


def test_pedir_revisao_com_responsavel_registra_o_evento(carregado, csrf):  # noqa: F811
    chave = _um(carregado, csrf, alerta="sem_dono")
    _responsavel(carregado, csrf, chave, 0)
    resposta = carregado.post(
        f"{URL}/itens/{chave}/revisoes", json={"observacao": "conferir o uso"}, headers=csrf
    )
    assert resposta.status_code == 201, resposta.text
    evento = resposta.json()["historico"][0]
    assert evento["tipo"] == "revisao_solicitada"
    assert evento["descricao"].endswith("Observação: conferir o uso")
    assert resposta.json()["versao"] == 1


# -- CA-22 ----------------------------------------------------------------------------------------


def test_marcar_cria_o_alerta_e_desfazer_tira(carregado, csrf):  # noqa: F811
    chave = _um(carregado, csrf)
    marcada = _desativacao(carregado, csrf, chave, True, 0).json()
    assert marcada["marcado_desativacao"] and "desativacao" in {
        a["codigo"] for a in marcada["alertas"]
    }
    assert _totais(carregado, csrf)["desativacao"] == 1
    assert _get(carregado, csrf, "/itens", alerta="desativacao")["itens"][0]["chave_item"] == chave
    desfeita = _desativacao(carregado, csrf, chave, False, marcada["versao"]).json()
    assert not desfeita["marcado_desativacao"]
    assert "desativacao" not in {a["codigo"] for a in desfeita["alertas"]}
    assert _totais(carregado, csrf)["desativacao"] == 0
    tipos = [e["tipo"] for e in desfeita["historico"]]
    assert tipos == ["desativacao_desfeita", "desativacao_marcada"]


def test_repetir_o_mesmo_valor_nao_cria_evento(carregado, csrf):  # noqa: F811
    chave = _um(carregado, csrf)
    primeira = _desativacao(carregado, csrf, chave, True, 0).json()
    repetida = _desativacao(carregado, csrf, chave, True, primeira["versao"]).json()
    assert repetida["versao"] == primeira["versao"]
    assert len(repetida["historico"]) == 1
    nada = _desativacao(carregado, csrf, _um(carregado, csrf, origem="catalogo"), False, 0)
    assert nada.status_code == 200 and nada.json()["historico"] == [] and nada.json()["versao"] == 0


# -- CA-23, CA-24 ---------------------------------------------------------------------------------


def test_cada_acao_entra_no_historico_com_autor_e_data(carregado, sessao):  # noqa: F811
    quem = apoio.usuario_com_papel(sessao, "superusuario")
    quem.nome = "Autora da Governança"
    sessao.flush()
    autora = apoio.entra(carregado, quem)
    chave = _um(carregado, autora, alerta="sem_dono")
    ficha = _responsavel(carregado, autora, chave, 0).json()
    carregado.post(f"{URL}/itens/{chave}/revisoes", headers=autora)
    _desativacao(carregado, autora, chave, True, ficha["versao"])
    historico = _get(carregado, autora, f"/itens/{chave}")["historico"]
    assert [e["tipo"] for e in historico] == [
        "desativacao_marcada",
        "revisao_solicitada",
        "responsavel_definido",
    ]
    assert {e["autor"] for e in historico} == {"Autora da Governança"}
    assert all(e["criado_em"] for e in historico)
    assert historico[-1]["descricao"] == regra.descricao_do_evento(
        "responsavel_definido", email=RESPONSAVEL
    )


def test_nova_importacao_do_inventario_mantem_a_governanca(carregado, csrf):  # noqa: F811
    chave = _um(carregado, csrf, alerta="sem_dono")
    ficha = _responsavel(carregado, csrf, chave, 0).json()
    _desativacao(carregado, csrf, chave, True, ficha["versao"])
    _importar(carregado, csrf, ["inventario_agentes"])
    depois = _get(carregado, csrf, f"/itens/{chave}")
    assert depois["responsavel_email"] == RESPONSAVEL and depois["marcado_desativacao"]
    assert len(depois["historico"]) == 2 and depois["versao"] == 2


# -- CA-25, 404, IA-D9 ----------------------------------------------------------------------------


def test_quem_so_le_nao_governa(carregado, sessao):  # noqa: F811
    leitor = apoio.entra_com_papel(carregado, sessao, "comum")
    chave = _um(carregado, leitor)
    assert _responsavel(carregado, leitor, chave, 0).status_code == 403
    assert carregado.post(f"{URL}/itens/{chave}/revisoes", headers=leitor).status_code == 403
    assert _desativacao(carregado, leitor, chave, True, 0).status_code == 403


def test_item_que_nao_existe_e_404(carregado, csrf):  # noqa: F811
    assert _responsavel(carregado, csrf, "nao-existe", 0).status_code == 404
    assert carregado.post(f"{URL}/itens/nao-existe/revisoes", headers=csrf).status_code == 404
    assert _desativacao(carregado, csrf, "nao-existe", True, 0).status_code == 404


def test_o_e_mail_atribuido_nao_sai_na_lista_nem_na_exportacao(carregado, csrf):  # noqa: F811
    assert (
        _responsavel(carregado, csrf, _um(carregado, csrf, alerta="sem_dono"), 0).status_code == 200
    )
    lista = carregado.get(f"{URL}/itens", params={"tamanho": 100}, headers=csrf)
    exportado = carregado.get(f"{URL}/itens/exportacao", headers=csrf)
    assert lista.status_code == exportado.status_code == 200
    assert RESPONSAVEL not in lista.text
    assert RESPONSAVEL not in exportado.content.decode("utf-8-sig")


def test_sem_inventario_ativo_as_acoes_sao_404(cliente, csrf, guardados, sessao):  # noqa: F811
    _importar(cliente, csrf, ["consumo_agente"])
    # Um agente que está no consumo: com o inventário ativo, ele abriria como fora do inventário.
    chave = sessao.scalar(text("select 'C_' || min(agent_id) from ia_consumo_agente"))
    assert chave is not None
    assert _responsavel(cliente, csrf, chave, 0).status_code == 404
    assert cliente.post(f"{URL}/itens/{chave}/revisoes", headers=csrf).status_code == 404
    assert _desativacao(cliente, csrf, chave, True, 0).status_code == 404


def test_cada_acao_le_o_corpo_do_seu_modelo_no_openapi():
    from main import app

    caminhos = app.openapi()["paths"]
    corpo = {
        "responsavel": "ResponsavelEntrada",
        "desativacao": "DesativacaoDoItemEntrada",
    }
    for acao, modelo in corpo.items():
        rota = caminhos[f"{URL}/itens/{{chave}}/{acao}"]["put"]["requestBody"]
        assert rota["required"] is True
        assert rota["content"]["application/json"]["schema"]["$ref"].endswith(f"/{modelo}")


@pytest.mark.parametrize(
    ("antes", "depois", "evento"),
    [
        (False, True, "desativacao_marcada"),
        (True, False, "desativacao_desfeita"),
        (True, True, None),
        (False, False, None),
    ],
)
def test_evento_da_desativacao(antes, depois, evento):
    assert regra.evento_da_desativacao(antes, depois) == evento


def test_descricao_do_evento_leva_a_observacao_no_fim():
    assert regra.descricao_do_evento("revisao_solicitada") == "Revisão solicitada ao responsável."
    assert regra.descricao_do_evento("desativacao_marcada", observacao="fim do projeto") == (
        "Marcado para desativação. Observação: fim do projeto"
    )


def test_a_gravacao_confere_a_versao_mesmo_sem_a_trava(sessao):  # noqa: F811
    from types import SimpleNamespace

    from app.casos_de_uso import governar_inventario_ia as governar
    from app.dominio.erros import Conflito

    autor = SimpleNamespace(id=apoio.usuario_com_papel(sessao, "comum").id)
    chave = "T_versao"
    governar._gravar(sessao, chave, None, autor, marcado_desativacao=True)
    with pytest.raises(Conflito):
        governar._gravar(sessao, chave, None, autor, marcado_desativacao=False)
    with pytest.raises(Conflito):
        governar._gravar(sessao, chave, {"versao": 0}, autor, marcado_desativacao=False)
    governar._gravar(sessao, chave, {"versao": 1}, autor, marcado_desativacao=False)
