"""O aviso do nome no registro: sistemas fora do inventário já citados (CA-427, CA-428)."""

# ruff: noqa: F811

from __future__ import annotations

import pytest

from app.casos_de_uso.registrar_ativo import TETO_DE_PARECIDOS
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_juntar_nomes_fora_do_inventario import _juntar
from tests.test_ligacoes_fora_do_inventario import _citar, _linha

IDENTIFICACAO = "/api/registro/identificacao"


@pytest.fixture
def adm(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao)


def _avisos(cliente, csrf, nome: str) -> dict:
    r = cliente.post(
        IDENTIFICACAO,
        json={"nome": nome, "descricao": "Sistema de teste", "instancia_propria": False},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    return r.json()["avisos"]


def _citado(cliente, csrf, nome: str) -> list[dict]:
    return _avisos(cliente, csrf, nome)["citado_sem_cadastro"]


def test_ca428_dois_ativos_citam_o_sistema_e_o_registro_avisa_e_tira_da_tela(
    cliente, sessao, adm
):
    """O aceite do pedido: 2 ativos citam o sistema; registrar avisa com 2 e ele some da tela."""
    s = apoio.sufixo()
    a, b = apoio.registrar(cliente, adm), apoio.registrar(cliente, adm)
    _citar(sessao, a, f"SAP {s}", "envia")
    _citar(sessao, b, f"sap {s}", "recebe")

    assert _citado(cliente, adm, f"SAP {s}") == [{"nome": f"SAP {s}", "n_ativos": 2}]

    apoio.registrar(cliente, adm, nome=f"SAP {s}")
    assert _linha(cliente, f"sap {s}") is None


def test_ca427_nome_parecido_tambem_avisa(cliente, sessao, adm):
    s = apoio.sufixo()
    a = apoio.registrar(cliente, adm)
    _citar(sessao, a, f"Sistema de Faturamento {s}")
    citados = _citado(cliente, adm, f"Sistema de Faturamentos {s}")
    assert {"nome": f"Sistema de Faturamento {s}", "n_ativos": 1} in citados


def test_ca427_sugestao_da_varredura_e_nome_sem_relacao_nao_avisam(cliente, sessao, adm):
    s = apoio.sufixo()
    a = apoio.registrar(cliente, adm)
    _citar(sessao, a, f"Sugerido {s}", a_confirmar=True)
    assert _citado(cliente, adm, f"Sugerido {s}") == []
    _citar(sessao, a, f"Contabilidade {s}")
    # Sem o sufixo: o sufixo comum já basta para os trigramas acharem parecido.
    assert _citado(cliente, adm, "Xyzwq Kvmbj Pqrtz") == []


def test_ca427_o_nome_juntado_avisa_pelo_grupo(cliente, sessao, adm):
    s = apoio.sufixo()
    a, b = apoio.registrar(cliente, adm), apoio.registrar(cliente, adm)
    _citar(sessao, a, f"Folha Antiga {s}")
    _citar(sessao, b, f"Folha Velha {s}")
    assert _juntar(cliente, adm, f"Folha Velha {s}", f"Folha Antiga {s}").status_code == 201
    assert {"nome": f"Folha Antiga {s}", "n_ativos": 2} in _citado(
        cliente, adm, f"Folha Velha {s}"
    )


def test_ca427_o_aviso_respeita_o_teto_e_os_mais_citados_primeiro(cliente, sessao, adm):
    s = apoio.sufixo()
    ativos = [apoio.registrar(cliente, adm) for _ in range(2)]
    for i in range(TETO_DE_PARECIDOS + 1):
        _citar(sessao, ativos[0], f"Portal Interno {s} {i}")
    _citar(sessao, ativos[1], f"Portal Interno {s} 3")
    citados = _citado(cliente, adm, f"Portal Interno {s}")
    assert len(citados) <= TETO_DE_PARECIDOS
    assert citados[0] == {"nome": f"Portal Interno {s} 3", "n_ativos": 2}


def test_ca427_owner_que_registra_tambem_ve_o_aviso(cliente, sessao, adm):
    s = apoio.sufixo()
    a = apoio.registrar(cliente, adm)
    _citar(sessao, a, f"Folha Antiga {s}")
    owner = apoio.entra_com_papel(cliente, sessao, "owner")
    assert _citado(cliente, owner, f"Folha Antiga {s}") == [
        {"nome": f"Folha Antiga {s}", "n_ativos": 1}
    ]
