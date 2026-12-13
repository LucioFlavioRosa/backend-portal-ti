"""O que roda dentro de outro sistema segue o principal: onde roda, situação e selo."""

# ruff: noqa: F401, F811

from tests import apoio_de_ativos as apoio
from tests.test_uma_base_so import (
    MERCADO,
    TRIAGEM,
    _ativo,
    _cache_limpo,
    _situacao,
    area,
    cliente,
    csrf,
    sessao,
)


def _principal(cliente, csrf, area, onde: str, quem: str = "fornecedor") -> dict:
    respostas = {**MERCADO, "quem": quem}
    return _ativo(cliente, csrf, area, respostas_do_registro=respostas, hospedagens=[onde])


def _dentro(principal: dict, quem_dentro: str) -> dict:
    return {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": quem_dentro}


def _concluir(cliente, csrf, ativo: dict, respostas: dict) -> dict:
    corpo = apoio.corpo_do_registro(None, respostas_do_registro=respostas, triagem=TRIAGEM)
    chaves = ("respostas_do_registro", "modelo_gestao", "produto", "triagem")
    entrada = {k: corpo[k] for k in chaves}
    r = cliente.post(f"/api/ativos/{ativo['id']}/classificacao", json=entrada, headers=csrf)
    assert r.status_code == 200, r.text
    return r.json()


def test_ao_concluir_dentro_de_outro_principal_herda_o_onde_roda_dele(cliente, csrf, area):
    antigo = _principal(cliente, csrf, area, "azure")
    novo = _principal(cliente, csrf, area, "onprem")
    parte = _ativo(cliente, csrf, area, respostas_do_registro=_dentro(antigo, "ns"))
    assert parte["paisagem"]["hospedagens"] == ["azure"]

    concluida = _concluir(cliente, csrf, parte, _dentro(novo, "mesmo"))
    assert concluida["classificacao"]["pai_id"] == novo["id"]
    assert concluida["paisagem"]["hospedagens"] == ["onprem"]
    assert concluida["paisagem"]["hospedagem_confirmada"] is False


def test_onde_roda_confirmado_nao_e_trocado_pelo_do_principal(cliente, csrf, area):
    """O que a pessoa declarou fica: só a proposta segue o principal."""
    principal = _principal(cliente, csrf, area, "onprem")
    respostas = {"campo": "nao", "dentro": "ns", "uso": "e", "quem": "fornecedor"}
    na_fila = _ativo(cliente, csrf, area, respostas_do_registro=respostas, hospedagens=["saas"])
    assert na_fila["paisagem"]["hospedagem_confirmada"] is True

    concluida = _concluir(cliente, csrf, na_fila, _dentro(principal, "mesmo"))
    assert concluida["paisagem"]["hospedagens"] == ["saas"]
    assert concluida["paisagem"]["hospedagem_confirmada"] is True


def test_principal_desativado_nao_recebe_parte_nova(cliente, csrf, area, sessao):
    principal = _principal(cliente, csrf, area, "azure")
    _situacao(sessao, principal, "desativado")
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            area.id, respostas_do_registro=_dentro(principal, "mesmo"), triagem=TRIAGEM
        ),
        headers=csrf,
    )
    assert r.status_code == 422, r.text
    assert "desativado" in r.json()["detalhe"]


def test_parte_de_solucao_perde_o_selo_quando_o_principal_muda_onde_roda(
    cliente, csrf, area, sessao
):
    """Como módulo e extensão: o principal mudou, a parte precisa de conferência."""
    from sqlalchemy import select

    from app.banco.tabelas_ativos import Ativo, SeloAprovacao, SeloQuebra
    from app.casos_de_uso.edicao_de_ativo import quebrar_selo_dos_dependentes

    principal = _principal(cliente, csrf, area, "azure", quem="ti")
    parte = _ativo(cliente, csrf, area, respostas_do_registro=_dentro(principal, "aegea"))
    assert parte["classificacao"]["parte_de_id"] == principal["id"]
    da_parte = sessao.get(Ativo, parte["id"])
    sessao.add(
        SeloAprovacao(
            ativo_id=da_parte.id,
            profundidade=da_parte.profundidade,
            aprovado_por=da_parte.criado_por,
            papel_do_aprovador="responsável técnico",
        )
    )
    sessao.flush()

    quebrar_selo_dos_dependentes(sessao, sessao.get(Ativo, principal["id"]), None)
    sessao.flush()
    quebras = sessao.scalars(select(SeloQuebra.motivo).where(SeloQuebra.ativo_id == da_parte.id))
    assert any("Sistema principal" in m for m in quebras)


def test_quem_esta_dentro_perde_o_selo_quando_a_classificacao_muda_onde_roda(
    cliente, csrf, area, sessao
):
    """A classificação trocou onde roda do principal: o módulo dele confere de novo."""
    from sqlalchemy import select

    from app.banco.tabelas_ativos import Ativo, SeloAprovacao, SeloQuebra

    destino = _principal(cliente, csrf, area, "onprem")
    respostas = {"campo": "nao", "dentro": "ns", "uso": "e", "quem": "fornecedor"}
    # Na fila e sem onde roda declarado, como os da carga: a classificação o herda do principal.
    na_fila = apoio.registrar_como_carga(respostas_do_registro=respostas, triagem=TRIAGEM)
    modulo = _ativo(cliente, csrf, area, respostas_do_registro=_dentro(na_fila, "mesmo"))
    do_modulo = sessao.get(Ativo, modulo["id"])
    sessao.add(
        SeloAprovacao(
            ativo_id=do_modulo.id,
            profundidade=do_modulo.profundidade,
            aprovado_por=do_modulo.criado_por,
            papel_do_aprovador="responsável técnico",
        )
    )
    sessao.flush()

    concluida = _concluir(cliente, csrf, na_fila, _dentro(destino, "mesmo"))
    assert concluida["paisagem"]["hospedagens"] == ["onprem"]
    sessao.flush()
    quebras = sessao.scalars(select(SeloQuebra.motivo).where(SeloQuebra.ativo_id == do_modulo.id))
    assert any("Sistema principal" in m for m in quebras)
