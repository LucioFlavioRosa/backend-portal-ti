"""Pergunta retirada, restrita e Sim/Não pela API (README de refinamento de campos, PR 2)."""

from uuid import uuid4

import pytest

from app.banco.tabelas_ativos import Ativo, AtivoEvento, Evidencia, Resposta
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

# Testa o mecanismo com as perguntas que ele usava antes da 0042.
pytestmark = pytest.mark.usefixtures("catalogo_antes_da_0042")

PROFUNDA = ["sim", "sim", "sim", "nao"]


def _profunda(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf, apoio.area(sessao).id, triagem=PROFUNDA)
    return a, csrf


def _perguntas(ficha) -> dict:
    return {p["id"]: p for c in ficha["camadas"] for p in c["perguntas"]}


def _responder(cliente, csrf, a, pid, **corpo):  # noqa: F811
    return cliente.put(
        f"/api/ativos/{a['id']}/respostas/{pid}",
        json={"nao_sei": False, "versao": 0, **corpo},
        headers=csrf,
    )


def _responsavel_da_ficha(cliente, sessao, a, csrf):  # noqa: F811
    """Quem edita só a própria ficha, sem papel de Arquitetura nem Plataforma."""
    u = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    p = apoio.pessoa(sessao, usuario=u)
    atual = cliente.get(f"/api/ativos/{a['id']}").json()
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": atual["versao"], "responsavel_tecnico_id": str(p.id)},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    return apoio.entra(cliente, u)


# -- retirada --------------------------------------------------------------------------


def test_retirada_nao_aparece_e_a_resposta_fica_no_banco(cliente, sessao):  # noqa: F811
    a, _ = _profunda(cliente, sessao)
    sessao.add(
        Resposta(
            ativo_id=a["id"], pergunta_id="i2", valor="Para o faturamento", origem="carga", versao=1
        )
    )
    sessao.flush()
    ficha = cliente.get(f"/api/ativos/{a['id']}").json()
    assert not _perguntas(ficha).keys() & {"o7", "i2", "i12", "i7", "s5", "b1", "c2", "e2"}
    assert "i2" not in {p["chave"] for p in ficha["pendencias"]}
    assert sessao.get(Resposta, (a["id"], "i2")).valor == "Para o faturamento"


def test_responder_retirada_e_422(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    r = _responder(cliente, csrf, a, "i2", valor="Qualquer efeito")
    assert r.status_code == 422, r.text
    assert "saiu da ficha" in r.json()["detalhe"]


# -- restrita --------------------------------------------------------------------------


def test_restrita_aparece_para_a_plataforma_e_nao_conta(cliente, sessao):  # noqa: F811
    a, _ = _profunda(cliente, sessao)
    ficha = cliente.get(f"/api/ativos/{a['id']}").json()
    perguntas = _perguntas(ficha)
    assert {"d4", "o10", "s6", "s8", "i9"} <= perguntas.keys()
    assert perguntas["o10"]["restrita"] is True
    assert perguntas["o10"]["obrigatoria"] is False
    assert not {p["chave"] for p in ficha["pendencias"]} & {"d4", "o10", "s6", "s8", "i9"}


def test_restrita_nao_aparece_para_quem_so_edita_a_propria_ficha(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    _responsavel_da_ficha(cliente, sessao, a, csrf)
    perguntas = _perguntas(cliente.get(f"/api/ativos/{a['id']}").json())
    assert not perguntas.keys() & {"d4", "o10", "s6", "s8", "i9", "t2", "c3", "e3"}
    assert "o4" in perguntas


def test_gravar_restrita_sem_o_papel_e_403(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    dono = _responsavel_da_ficha(cliente, sessao, a, csrf)
    r = _responder(cliente, dono, a, "o10", valor="CC 4100")
    assert r.status_code == 403, r.text
    assert sessao.get(Resposta, (a["id"], "o10")) is None


def test_gravar_restrita_com_o_papel_vale(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    r = _responder(cliente, csrf, a, "o10", valor="CC 4100-TI")
    assert r.status_code == 200, r.text
    assert _perguntas(r.json())["o10"]["resposta"] == "CC 4100-TI"


def test_i9_so_a_plataforma(cliente, sessao):  # noqa: F811
    a, _ = _profunda(cliente, sessao)
    arquitetura = apoio.entra_com_papel(cliente, sessao, "comum")
    assert "i9" not in _perguntas(cliente.get(f"/api/ativos/{a['id']}").json())
    assert _responder(cliente, arquitetura, a, "i9", valor="Risco").status_code == 403


def test_historico_esconde_a_restrita_de_quem_nao_ve(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    assert _responder(cliente, csrf, a, "o10", valor="CC 4100").status_code == 200
    campos = {i.get("campo") for i in cliente.get(f"/api/ativos/{a['id']}/historico").json()}
    assert "o10" in campos
    _responsavel_da_ficha(cliente, sessao, a, csrf)
    itens = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    assert "o10" not in {i.get("campo") for i in itens}
    # O valor inteiro: o nome do responsável leva 8 hexadecimais ao acaso, que podem conter "4100".
    assert not any("CC 4100" in (i.get("valor_novo") or "") for i in itens)


def test_evidencia_em_restrita_sem_o_papel_e_403(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    dono = _responsavel_da_ficha(cliente, sessao, a, csrf)
    r = cliente.post(
        f"/api/ativos/{a['id']}/evidencias",
        data={"pergunta_id": "o10"},
        files={"arquivo": ("contrato.pdf", b"%PDF-1.7 teste", "application/pdf")},
        headers=dono,
    )
    assert r.status_code == 403, r.text


# -- Sim/Não ---------------------------------------------------------------------------


def test_sim_nao_com_complemento(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    r = _responder(cliente, csrf, a, "d5", valor="Sim", complemento="Indicador de perdas")
    assert r.status_code == 200, r.text
    d5 = _perguntas(r.json())["d5"]
    assert (d5["resposta"], d5["complemento"]) == ("Sim", "Indicador de perdas")
    assert d5["rotulo_do_complemento"] == "Qual?"
    assert d5["opcoes"] == ["Sim", "Não"]


def test_nao_descarta_o_complemento(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    r = _responder(cliente, csrf, a, "d5", valor="Não", complemento="sobrou")
    assert r.status_code == 200, r.text
    assert _perguntas(r.json())["d5"]["complemento"] is None


def test_sim_nao_fora_das_opcoes_e_422(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    assert _responder(cliente, csrf, a, "s9", valor="Talvez").status_code == 422


def test_complemento_em_pergunta_sem_complemento_e_422(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    r = _responder(cliente, csrf, a, "s9", valor="Sim", complemento="texto")
    assert r.status_code == 422, r.text


def test_so_sete_perguntas_aceitam_evidencia(cliente, sessao):  # noqa: F811
    a, _ = _profunda(cliente, sessao)
    perguntas = _perguntas(cliente.get(f"/api/ativos/{a['id']}").json())
    assert {pid for pid, p in perguntas.items() if p["aceita_evidencia"]} == {
        "o3",
        "o4",
        "o8",
        "i4",
        "i5",
        "i10",
        "i11",
    }


def test_ca4_critico_na_intermediaria_nao_pede_mais_i5_nem_i8(cliente, sessao):  # noqa: F811
    """A regra "Crítico na Intermediária" saiu (decisão do dono do produto, 11/12/2026)."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf, apoio.area(sessao).id, triagem=["nao", "sim", "sim", "nao"])
    x = sessao.get(Ativo, a["id"])
    assert x.profundidade == "intermediaria"
    x.criticidade = "Alta"
    sessao.flush()
    perguntas = _perguntas(cliente.get(f"/api/ativos/{a['id']}").json())
    assert (perguntas["i5"]["obrigatoria"], perguntas["i8"]["obrigatoria"]) == (False, False)
    assert perguntas["i8"]["opcional"] is True


# -- revisão do Codex ------------------------------------------------------------------


def test_o_catalogo_so_traz_a_restrita_para_quem_ve(cliente, sessao):  # noqa: F811
    apoio.entra_com_papel(cliente, sessao, "comum")
    ids = {p["id"] for p in cliente.get("/api/perguntas").json()}
    assert not ids & {"d4", "o10", "i9", "c2", "i2"}
    assert "o4" in ids
    apoio.entra_com_papel(cliente, sessao)
    ids = {p["id"] for p in cliente.get("/api/perguntas").json()}
    assert {"d4", "o10", "i9"} <= ids
    assert not ids & {"c2", "i2"}


def _evidencia(sessao, a, pergunta_id):  # noqa: F811
    e = Evidencia(
        id=uuid4(),
        ativo_id=a["id"],
        pergunta_id=pergunta_id,
        nome="custo.pdf",
        caminho_blob=f"teste/{uuid4()}.pdf",
        tamanho=10,
        tipo_mime="application/pdf",
    )
    sessao.add(e)
    sessao.add(
        AtivoEvento(
            ativo_id=a["id"],
            tipo="evidencia",
            texto="Evidência anexada: custo.pdf",
            dados={"pergunta_id": pergunta_id, "evidencia_id": str(e.id)},
        )
    )
    sessao.flush()
    return e


def test_baixar_evidencia_de_restrita_sem_o_papel_e_403(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    e = _evidencia(sessao, a, "o10")
    _responsavel_da_ficha(cliente, sessao, a, csrf)
    r = cliente.get(f"/api/ativos/{a['id']}/evidencias/{e.id}")
    assert r.status_code == 403, r.text


def test_historico_esconde_a_evidencia_da_restrita(cliente, sessao):  # noqa: F811
    a, csrf = _profunda(cliente, sessao)
    _evidencia(sessao, a, "o10")
    _evidencia(sessao, a, "o4")
    _responsavel_da_ficha(cliente, sessao, a, csrf)
    evidencias = [
        i
        for i in cliente.get(f"/api/ativos/{a['id']}/historico").json()
        if i["tipo"] == "evidencia"
    ]
    assert len(evidencias) == 1
