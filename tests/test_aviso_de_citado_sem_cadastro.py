"""O aviso do nome no registro: sistemas fora do inventário já citados (CA-427, CA-428)."""

# ruff: noqa: F811

from __future__ import annotations

import pytest
from sqlalchemy import delete, func, select

from app.banco.tabelas_ativos import Dependencia
from app.casos_de_uso.registrar_ativo import TETO_DE_PARECIDOS
from app.dominio.nome_do_ativo import nome_normalizado
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_juntar_nomes_fora_do_inventario import JUNCOES, _juntar
from tests.test_ligacoes_fora_do_inventario import _citar, _linha, adm  # noqa: F401

IDENTIFICACAO = "/api/registro/identificacao"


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


def _nomes(citados: list[dict]) -> set[str]:
    return {c["nome"] for c in citados}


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


def test_ca427_igual_pelo_nome_normalizado_avisa_sem_depender_dos_trigramas(
    cliente, sessao, adm
):
    """Acento e caixa mudam quase todos os trigramas; o nome normalizado ainda é o mesmo."""
    a = apoio.registrar(cliente, adm)
    _citar(sessao, a, "Ágüé Ôçã")
    assert _citado(cliente, adm, "ague oca") == [{"nome": "Ágüé Ôçã", "n_ativos": 1}]


@pytest.mark.parametrize("nome", ["  SAP   ERP ", "Fólha Antiga", "ÁGÜÉ ôçã", "Ação\tFiscal"])
def test_ca427_o_nome_normalizado_no_banco_e_o_do_registro(sessao, nome):
    """O aviso acha o igual pela função do banco e agrupa pela do registro: as duas batem."""
    assert sessao.scalar(select(func.mapa_nome_normalizado(nome))) == nome_normalizado(nome)


@pytest.fixture
def atlas_junto_de_folha(cliente, sessao, adm):
    """Dois nomes sem trigramas em comum, cada um com o seu sufixo; o primeiro junto do outro."""
    atlas, folha = f"Atlas {apoio.sufixo()}", f"Folha {apoio.sufixo()}"
    _citar(sessao, apoio.registrar(cliente, adm), atlas)
    _citar(sessao, apoio.registrar(cliente, adm), folha)
    r = _juntar(cliente, adm, atlas, folha)
    assert r.status_code == 201, r.text
    return atlas, folha, r.json()["id"]


def test_ca427_o_nome_juntado_avisa_pelo_grupo_ate_a_juncao_ser_desfeita(
    cliente, adm, atlas_junto_de_folha
):
    atlas, folha, juncao = atlas_junto_de_folha
    assert {"nome": folha, "n_ativos": 2} in _citado(cliente, adm, atlas)
    assert {"nome": folha, "n_ativos": 2} in _citado(cliente, adm, folha)

    assert cliente.delete(f"{JUNCOES}/{juncao}", headers=adm).status_code == 204
    citados = _citado(cliente, adm, atlas)
    assert {"nome": atlas, "n_ativos": 1} in citados
    assert folha not in _nomes(citados)


def test_ca427_o_ativo_que_cita_o_principal_e_o_juntado_conta_uma_vez_no_grupo(
    cliente, sessao, adm, atlas_junto_de_folha
):
    atlas, folha, _ = atlas_junto_de_folha
    _citar(sessao, apoio.registrar(cliente, adm), atlas, "envia")
    terceiro = apoio.registrar(cliente, adm)
    _citar(sessao, terceiro, atlas, "recebe")
    _citar(sessao, terceiro, folha, "envia")
    for nome in (atlas, folha):
        assert {"nome": folha, "n_ativos": 4} in _citado(cliente, adm, nome)


def test_ca427_o_nome_juntado_ja_registrado_nao_avisa_pelo_grupo(
    cliente, adm, atlas_junto_de_folha
):
    atlas, folha, _ = atlas_junto_de_folha
    apoio.registrar(cliente, adm, nome=atlas)
    assert not {atlas, folha} & _nomes(_citado(cliente, adm, atlas))


def test_ca427_o_nome_juntado_que_ninguem_cita_mais_nao_avisa(
    cliente, sessao, adm, atlas_junto_de_folha
):
    atlas, folha, _ = atlas_junto_de_folha
    sessao.execute(delete(Dependencia).where(Dependencia.destino_externo == atlas))
    sessao.flush()
    assert not {atlas, folha} & _nomes(_citado(cliente, adm, atlas))


def test_ca427_o_principal_que_ninguem_cita_mais_nao_avisa(
    cliente, sessao, adm, atlas_junto_de_folha
):
    atlas, folha, _ = atlas_junto_de_folha
    sessao.execute(delete(Dependencia).where(Dependencia.destino_externo == folha))
    sessao.flush()
    assert not {atlas, folha} & _nomes(_citado(cliente, adm, folha))


def test_ca427_o_nome_igual_entra_no_aviso_mesmo_com_o_teto_cheio_de_mais_citados(
    cliente, sessao, adm
):
    s = apoio.sufixo()
    a, b = apoio.registrar(cliente, adm), apoio.registrar(cliente, adm)
    _citar(sessao, a, f"Portal Interno {s}")
    for i in range(TETO_DE_PARECIDOS):
        _citar(sessao, a, f"Portal Interno {s} {i}")
        _citar(sessao, b, f"Portal Interno {s} {i}")
    citados = _citado(cliente, adm, f"Portal Interno {s}")
    assert citados[0] == {"nome": f"Portal Interno {s}", "n_ativos": 1}
    assert len(citados) == TETO_DE_PARECIDOS


def test_ca427_registrar_o_principal_tira_o_grupo_do_aviso(cliente, adm, atlas_junto_de_folha):
    atlas, folha, _ = atlas_junto_de_folha
    apoio.registrar(cliente, adm, nome=folha)
    assert not {atlas, folha} & _nomes(_citado(cliente, adm, atlas))


def test_ca427_o_aviso_respeita_o_teto_e_os_mais_citados_primeiro(cliente, sessao, adm):
    s = apoio.sufixo()
    ativos = [apoio.registrar(cliente, adm) for _ in range(2)]
    for i in range(TETO_DE_PARECIDOS + 1):
        _citar(sessao, ativos[0], f"Portal Interno {s} {i}")
    _citar(sessao, ativos[1], f"Portal Interno {s} 3")
    citados = _citado(cliente, adm, f"Portal Interno {s}")
    assert len(citados) == TETO_DE_PARECIDOS
    assert len({c["nome"] for c in citados}) == TETO_DE_PARECIDOS
    assert citados[0] == {"nome": f"Portal Interno {s} 3", "n_ativos": 2}


def test_ca427_owner_que_registra_tambem_ve_o_aviso(cliente, sessao, adm):
    s = apoio.sufixo()
    a = apoio.registrar(cliente, adm)
    _citar(sessao, a, f"Folha Antiga {s}")
    owner = apoio.entra_com_papel(cliente, sessao, "owner")
    assert _citado(cliente, owner, f"Folha Antiga {s}") == [
        {"nome": f"Folha Antiga {s}", "n_ativos": 1}
    ]
