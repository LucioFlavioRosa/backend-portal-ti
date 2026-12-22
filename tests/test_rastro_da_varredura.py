"""A dependência confirmada guarda de onde veio na varredura (P185), com banco.

CA-1 (confirmar guarda a fonte, a data e a evidência), CA-2 (a ficha mostra a origem e as
contagens) e CA-3 (a digitada fica igual; a vinda da varredura se edita e se apaga como as
outras). Ligações sintéticas, só com contagens.
"""

# ruff: noqa: F401, F811

from __future__ import annotations

from datetime import date
from uuid import UUID

from app.banco.tabelas_ativos import Dependencia
from app.casos_de_uso.aplicadores_da_varredura import Resultado as LinhaDaArea
from app.casos_de_uso.aplicar_varredura_azure_entra import aplicar_grupo_de_ligacoes
from tests.test_manter_dependencias import (
    _ativo,
    _cache_limpo,
    _dados,
    _salvar,
    area,
    cliente,
    csrf,
    sessao,
)

COLETA = date(2026, 12, 9)


def _ficha(cliente, ativo) -> dict:
    r = cliente.get(f"/api/ativos/{ativo['id']}")
    assert r.status_code == 200, r.text
    return r.json()


def _sugerida_e_confirmada(cliente, csrf, sessao, origem, destino) -> dict:
    """A ligação que a Azure viu, confirmada na ficha da origem: a ligação como a ficha a lê."""
    linha = LinhaDaArea(
        UUID(origem["id"]), "par", UUID(destino["id"]), "azure", COLETA,
        {"appinsights": 1, "chamadas": 1234, "falhas": 5},
    )
    assert aplicar_grupo_de_ligacoes(sessao, [linha]) == {"ligacoes_sugerida": 1}
    ficha = _ficha(cliente, origem)
    (sugerida,) = ficha["dependencias"]["envia"]
    r = cliente.post(
        f"/api/ativos/{origem['id']}/varredura/confirmacao",
        json={"versao": ficha["versao"], "itens": [{"alvo": "dependencia", "ref": sugerida["id"]}]},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    (confirmada,) = r.json()["dependencias"]["envia"]
    return sugerida | {"confirmada": confirmada}


def test_ca1_ca2_a_confirmada_guarda_e_mostra_a_fonte_a_data_e_as_contagens(
    cliente, csrf, area, sessao
):
    origem, destino = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    ligacao = _sugerida_e_confirmada(cliente, csrf, sessao, origem, destino)
    evidencia = ligacao["varredura"]["evidencia"]
    assert evidencia and "1.234" in evidencia

    d = sessao.get(Dependencia, UUID(ligacao["id"]))
    assert not d.a_confirmar and d.fonte == "ficha:d1"
    assert (d.varredura_fonte, d.varredura_em, d.varredura_evidencia) == (
        "azure", COLETA, evidencia
    )
    confirmada = ligacao["confirmada"]
    assert confirmada["varredura"] is None
    assert confirmada["veio_da_varredura"] == {
        "fonte": "azure", "em": "2026-12-09", "evidencia": evidencia
    }
    # A outra ponta vê a mesma origem.
    (do_destino,) = _ficha(cliente, destino)["dependencias"]["recebe"]
    assert do_destino["veio_da_varredura"] == confirmada["veio_da_varredura"]


def test_ca3_a_digitada_nao_tem_origem_da_varredura(cliente, csrf, area):
    a, b = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    r = _salvar(cliente, csrf, _ficha(cliente, a), ligacoes=[_dados(a["id"], b["id"])])
    assert r.status_code == 200, r.text
    (digitada,) = r.json()["dependencias"]["envia"]
    assert digitada["veio_da_varredura"] is None and digitada["fonte"] == "ficha:d1"


def test_ca3_a_vinda_da_varredura_se_edita_e_se_apaga_como_as_outras(
    cliente, csrf, area, sessao
):
    origem, destino = _ativo(cliente, csrf, area), _ativo(cliente, csrf, area)
    confirmada = _sugerida_e_confirmada(cliente, csrf, sessao, origem, destino)["confirmada"]
    assert confirmada["editavel"]

    editada = _salvar(
        cliente, csrf, _ficha(cliente, origem),
        ligacoes=[_dados(origem["id"], destino["id"], observacao="pedidos do dia")],
    )
    assert editada.status_code == 200, editada.text
    (ligacao,) = editada.json()["dependencias"]["envia"]
    # Editar não apaga de onde ela veio.
    assert ligacao["observacao"] == "pedidos do dia"
    assert ligacao["veio_da_varredura"] == confirmada["veio_da_varredura"]

    apagada = _salvar(cliente, csrf, _ficha(cliente, origem), ligacoes=[])
    assert apagada.status_code == 200, apagada.text
    assert apagada.json()["dependencias"]["envia"] == []
    assert sessao.get(Dependencia, UUID(confirmada["id"])) is None
