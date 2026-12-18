"""A tela das ligações com sistemas fora do inventário, pela API (CA-420 a CA-422).

A lista é global: os testes olham só os nomes que eles mesmos criam.
"""

# ruff: noqa: F811

from __future__ import annotations

from uuid import UUID

import pytest

from app.banco.tabelas_ativos import Ativo, Dependencia
from app.banco.tabelas_organizacao import Torre
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

ROTA = "/api/dependencias/nao-cadastradas"


@pytest.fixture
def adm(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao)


def _citar(sessao, ativo: dict, nome: str, sentido: str | None = "recebe", *, a_confirmar=False):
    """Grava uma ligação com sistema fora do inventário, declarada na ficha ou sugerida."""
    sessao.add(
        Dependencia(
            origem_id=UUID(ativo["id"]),
            destino_externo=nome,
            sentido_externo=sentido,
            tipo="dados",
            # A sugestão "a confirmar" só vem da varredura (constraint da 0031).
            fonte="varredura:databricks" if a_confirmar else "ficha:d1",
            declarada_no_ativo=UUID(ativo["id"]),
            a_confirmar=a_confirmar,
        )
    )
    sessao.flush()


def _lista(cliente) -> list[dict]:
    r = cliente.get(ROTA)
    assert r.status_code == 200, r.text
    return r.json()


def _linha(cliente, chave: str) -> dict | None:
    return next((x for x in _lista(cliente) if x["chave"] == chave), None)


def test_ca420_uma_linha_por_nome_com_os_ativos_distintos_e_o_sentido(cliente, sessao, adm):
    s = apoio.sufixo()
    a, b = apoio.registrar(cliente, adm), apoio.registrar(cliente, adm)
    _citar(sessao, a, f"Folha Antiga {s}", "recebe")
    _citar(sessao, a, f"folha  antiga {s}", "envia")
    _citar(sessao, b, f"Fólha Antiga {s}", "envia")

    linhas = [x for x in _lista(cliente) if x["chave"] == f"folha antiga {s}"]
    assert len(linhas) == 1
    linha = linhas[0]
    assert len(linha["ativos"]) == linha["n_ativos"] == 2
    assert linha["nome"] in {f"Folha Antiga {s}", f"Fólha Antiga {s}", f"folha  antiga {s}"}
    torre_de_a = sessao.get(Torre, sessao.get(Ativo, UUID(a["id"])).torre_id).nome
    por_id = {x["id"]: x for x in linha["ativos"]}
    assert por_id[a["id"]] == {
        "id": a["id"],
        "nome": a["nome"],
        "torre": torre_de_a,
        "sentidos": ["envia", "recebe"],
    }
    assert por_id[b["id"]]["sentidos"] == ["envia"]


def test_ca420_mais_citados_primeiro(cliente, sessao, adm):
    s = apoio.sufixo()
    a, b = apoio.registrar(cliente, adm), apoio.registrar(cliente, adm)
    # O mais citado vem antes mesmo sendo o último na ordem alfabética.
    _citar(sessao, a, f"Alfa Pouco Citado {s}")
    _citar(sessao, a, f"Zeta Muito Citado {s}")
    _citar(sessao, b, f"Zeta Muito Citado {s}")
    chaves = [x["chave"] for x in _lista(cliente)]
    assert chaves.index(f"zeta muito citado {s}") < chaves.index(f"alfa pouco citado {s}")
    contagens = [x["n_ativos"] for x in _lista(cliente)]
    assert contagens == sorted(contagens, reverse=True)


def test_ca420_torre_desativada_nao_aparece_no_ativo(cliente, sessao, adm):
    """CA-415: a torre desativada some de toda tela; o ativo dela fica sem torre."""
    s = apoio.sufixo()
    a = apoio.registrar(cliente, adm)
    sessao.get(Torre, sessao.get(Ativo, UUID(a["id"])).torre_id).ativo = False
    _citar(sessao, a, f"Folha Antiga {s}")
    assert _linha(cliente, f"folha antiga {s}")["ativos"][0]["torre"] is None


def test_ca421_sugestao_da_varredura_fica_de_fora(cliente, sessao, adm):
    s = apoio.sufixo()
    a, b = apoio.registrar(cliente, adm), apoio.registrar(cliente, adm)
    _citar(sessao, a, f"Sugerido {s}", a_confirmar=True)
    _citar(sessao, a, f"Declarado {s}")
    _citar(sessao, b, f"Declarado {s}", a_confirmar=True)
    assert _linha(cliente, f"sugerido {s}") is None
    assert _linha(cliente, f"declarado {s}")["n_ativos"] == 1


def test_ca421_nome_que_bate_com_ativo_registrado_sai_da_lista(cliente, sessao, adm):
    s = apoio.sufixo()
    a = apoio.registrar(cliente, adm)
    _citar(sessao, a, f"  sistema   NOVO {s} ")
    assert _linha(cliente, f"sistema novo {s}") is not None

    apoio.registrar(cliente, adm, nome=f"Sistema Novo {s}")
    assert _linha(cliente, f"sistema novo {s}") is None


@pytest.mark.parametrize("perfil", ["owner", "comum"])
def test_ca422_owner_e_comum_levam_403(cliente, sessao, perfil):
    apoio.entra_com_papel(cliente, sessao, perfil)
    r = cliente.get(ROTA)
    assert r.status_code == 403, r.text
    assert "não administra acessos" in r.json()["detalhe"]


def test_ca422_superusuario_le(cliente, adm):
    assert cliente.get(ROTA).status_code == 200
