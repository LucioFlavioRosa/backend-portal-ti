"""Camada 1, profundidade, completude e selo (README de refinamento de campos, PR 5)."""

import pytest
from sqlalchemy import select, text

from app.banco.tabelas_ativos import Ativo, AtivoEvento
from app.dominio.completude import (
    FALTA,
    OK,
    OPCIONAL,
    PaisagemDoAtivo,
    campos_em_falta,
    completude,
    respondida,
    situacao_dos_campos,
)
from app.dominio.profundidade import elevada_pela_criticidade, profundidade_da_triagem
from app.dominio.respostas import NAO_SEI
from app.dominio.selo import bloqueio
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

COMPLETA = PaisagemDoAtivo(
    natureza="desenvolvida",
    quem="ti",
    gestao="ti",
    descricao="Faz",
    responsavel_tecnico="t",
    n2="n2",
    responsavel_negocio="n",
    criticidade="Alta",
    tolerancia="4h",
    hospedagens=("azure",),
    origens_das_tecnologias=("pessoa",),
    tem_funcoes=True,
    # Os dados do modal de registro (Rodada AL): torre sem líder, suporte não informado.
    familia="Família",
    fornecedor="Fornecedor",
    torre="torre",
    owner_do_registro="o",
    bp_nao_se_aplica=True,
    acesso_canal="outros",
)


def _com(**ajuste) -> PaisagemDoAtivo:
    return PaisagemDoAtivo(**{**COMPLETA.__dict__, **ajuste})


# -- domínio -------------------------------------------------------------------------


def test_os_campos_contam_e_os_do_registro_nao():
    s = situacao_dos_campos(COMPLETA)
    assert s["cmdb"] == OPCIONAL, "o código na CMDB é opcional, sem Faltando"
    assert s["acesso_suporte"] == OPCIONAL
    assert "area" not in s, "quem usa saiu do sistema"
    assert completude(COMPLETA, obrigatorias=[], respondidas=[]) == 1.0


def test_onde_roda_a_confirmar_e_pendencia():
    p = _com(hospedagens=("confirmar",))
    assert situacao_dos_campos(p)["onde_roda"] == FALTA
    assert "onde_roda" in campos_em_falta(p)
    assert completude(p, obrigatorias=[], respondidas=[]) < 1.0


def test_funcoes_salvas_contam_sem_caixa_de_confirmar():
    assert situacao_dos_campos(_com(tem_funcoes=True))["funcoes"] == OK


def test_tecnologias_nao_contam_no_low_code():
    assert "tecnologias" not in campos_em_falta(_com(quem="area", origens_das_tecnologias=()))


def test_nao_sei_nao_conta_como_respondida():
    assert respondida("Sim")
    assert not respondida(NAO_SEI)
    assert not respondida(None)
    assert completude(COMPLETA, obrigatorias=["o1"], respondidas=[]) < 1.0


def test_pergunta_1_sim_e_no_minimo_intermediaria():
    assert profundidade_da_triagem(["sim", "nao", "nao", "nao"]) == "intermediaria"
    assert profundidade_da_triagem(["nao", "sim", "nao", "nao"]) == "basica"
    assert profundidade_da_triagem(["sim", "sim", "sim", "nao"]) == "profunda"


@pytest.mark.parametrize(
    ("profundidade", "criticidade", "esperada"),
    [
        ("basica", "Alta", "intermediaria"),
        ("basica", "Crítica", "intermediaria"),
        ("basica", "Média", None),
        ("intermediaria", "Crítica", None),
        ("profunda", "Alta", None),
    ],
)
def test_criticidade_alta_eleva_a_basica_e_nunca_desce(profundidade, criticidade, esperada):
    assert elevada_pela_criticidade(profundidade, criticidade) == esperada


def test_selo_bloqueia_com_pendencias():
    comum = {
        "situacao": "em-uso",
        "na_fila": False,
        "divergencias_abertas": 0,
    }
    assert bloqueio(**comum, pendentes=3) == "Bloqueado: 3 perguntas obrigatórias pendentes"
    assert bloqueio(**comum, pendentes=1) == "Bloqueado: 1 pergunta obrigatória pendente"
    assert bloqueio(**comum, pendentes=0) is None


# -- API -------------------------------------------------------------------------------


def _registrar(cliente, sessao, **ajustes):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    return apoio.registrar(cliente, csrf, apoio.area(sessao).id, **ajustes), csrf


def test_criticidade_alta_sobe_a_basica_para_intermediaria_com_historico(cliente, sessao):  # noqa: F811
    f, csrf = _registrar(cliente, sessao, triagem=["nao", "nao", "nao", "nao"])
    assert f["classificacao"]["profundidade"] == "basica"
    r = cliente.patch(
        f"/api/ativos/{f['id']}/paisagem",
        json={"versao": f["versao"], "criticidade": "Alta"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["classificacao"]["profundidade"] == "intermediaria"
    eventos = sessao.scalars(select(AtivoEvento.texto).where(AtivoEvento.ativo_id == f["id"])).all()
    assert "Profundidade elevada para Intermediária pela criticidade Alta" in eventos
    # Baixar a criticidade não desce a profundidade: só a reclassificação desce.
    r = cliente.patch(
        f"/api/ativos/{f['id']}/paisagem",
        json={"versao": r.json()["versao"], "criticidade": "Baixa"},
        headers=csrf,
    )
    assert r.json()["classificacao"]["profundidade"] == "intermediaria"


def test_nao_sei_fica_como_a_confirmar_nas_pendencias(cliente, sessao):  # noqa: F811
    f, csrf = _registrar(cliente, sessao, triagem=["nao", "sim", "sim", "nao"])
    pedida = next(p for p in f["pendencias"] if p["tipo"] == "pergunta")
    r = cliente.put(
        f"/api/ativos/{f['id']}/respostas/{pedida['chave']}",
        json={"valor": None, "nao_sei": True, "versao": 0},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    d = r.json()
    textos = {p["chave"]: p["texto"] for p in d["pendencias"]}
    # FN-1 (CA-308): a pendência do "Não sei" diz "Não sei:", não "A confirmar:".
    assert textos[pedida["chave"]] == f"Não sei: {pedida['texto']}"
    assert d["completude"] == f["completude"], "Não sei vale zero"


def test_selo_nao_aprova_com_pendencias(cliente, sessao):  # noqa: F811
    f, csrf = _registrar(cliente, sessao, triagem=["nao", "sim", "sim", "nao"])
    r = cliente.post(f"/api/ativos/{f['id']}/selo", headers=csrf)
    assert r.status_code == 409
    assert "perguntas obrigatórias pendentes" in r.json()["detalhe"]


def test_preencher_o_vazio_nao_derruba_o_selo_e_mudar_derruba(cliente, sessao):  # noqa: F811
    f, csrf = _registrar(cliente, sessao)
    apoio.deixar_aprovavel(cliente, f["id"], sessao)
    assert cliente.post(f"/api/ativos/{f['id']}/selo", headers=csrf).status_code == 200
    ficha = cliente.get(f"/api/ativos/{f['id']}").json()
    r = cliente.patch(
        f"/api/ativos/{f['id']}/paisagem",
        json={"versao": ficha["versao"], "cmdb_codigo": "CI-1"},
        headers=csrf,
    )
    assert r.json()["selo"]["estado"] == "aprovado", "preencher o vazio não derruba"
    r = cliente.patch(
        f"/api/ativos/{f['id']}/paisagem",
        json={"versao": r.json()["versao"], "cmdb_codigo": "CI-2"},
        headers=csrf,
    )
    assert r.json()["selo"]["estado"] == "verificar"


def test_como_pedir_acesso_ou_suporte(cliente, sessao):  # noqa: F811
    f, csrf = _registrar(cliente, sessao)
    url = "https://servicos.exemplo.invalid/catalogo/item/42"
    r = cliente.patch(
        f"/api/ativos/{f['id']}/paisagem",
        json={"versao": f["versao"], "acesso_suporte_url": url},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["acesso_suporte_url"] == url
    ruim = cliente.patch(
        f"/api/ativos/{f['id']}/paisagem",
        json={"versao": r.json()["versao"], "acesso_suporte_url": "javascript:alert(1)"},
        headers=csrf,
    )
    assert ruim.status_code == 422


def test_salvar_funcoes_e_onde_roda_confirma(cliente, sessao):  # noqa: F811
    f, csrf = _registrar(cliente, sessao)
    funcoes = cliente.get("/api/funcoes").json()
    r = cliente.put(
        f"/api/ativos/{f['id']}/funcoes",
        json={"versao": f["versao"], "funcoes": [funcoes[0]["id"]], "funcoes_confirmadas": False},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["funcoes_confirmadas"] is True
    r = cliente.put(
        f"/api/ativos/{f['id']}/hospedagem",
        json={
            "versao": r.json()["versao"],
            "hospedagens": ["azure"],
            "hospedagem_confirmada": False,
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["hospedagem_confirmada"] is True


def test_comando_eleva_a_base_e_simular_so_lista(cliente, sessao):  # noqa: F811
    from app.casos_de_uso.elevar_profundidade import elevar_pela_criticidade

    f, _ = _registrar(cliente, sessao, triagem=["nao", "nao", "nao", "nao"])
    a = sessao.get(Ativo, f["id"])
    a.criticidade = "Crítica"  # como a carga deixou: sem passar pela edição
    sessao.flush()
    assert a.id in [x.id for x in elevar_pela_criticidade(sessao, simular=True)]
    assert a.profundidade == "basica", "simular não grava"
    elevar_pela_criticidade(sessao, simular=False)
    assert a.profundidade == "intermediaria"
    assert a.id not in [x.id for x in elevar_pela_criticidade(sessao, simular=True)]


# -- revisão do Codex do PR 5 ----------------------------------------------------------


def test_resposta_calculada_nao_esconde_o_nao_sei():
    from app.dominio.completude import respondidas_da_ficha

    gravadas = {"d1": NAO_SEI, "o1": "Sim"}
    calculadas = {"d1": "Recebe de: Sistema A", "d2": "Depende de: Sistema B"}
    assert respondidas_da_ficha(gravadas, calculadas) == {"o1", "d2"}


def test_descontinuado_nao_tem_a_profundidade_elevada(cliente, sessao):  # noqa: F811
    f, csrf = _registrar(cliente, sessao, triagem=["nao", "nao", "nao", "nao"])
    r = cliente.post(
        f"/api/ativos/{f['id']}/desativacao", json={"versao": f["versao"]}, headers=csrf
    )
    assert r.status_code == 200, r.text
    r = cliente.patch(
        f"/api/ativos/{f['id']}/paisagem",
        json={"versao": r.json()["versao"], "criticidade": "Alta"},
        headers=csrf,
    )
    assert r.json()["classificacao"]["profundidade"] == "basica"


def test_salvar_funcoes_confirma_mesmo_sem_a_caixa(cliente, sessao):  # noqa: F811
    f, csrf = _registrar(cliente, sessao)
    # Parte de funções não confirmadas, para o PUT provar que confirma.
    sessao.get(Ativo, f["id"]).funcoes_confirmadas = False
    sessao.flush()
    r = cliente.put(
        f"/api/ativos/{f['id']}/funcoes",
        json={"versao": f["versao"], "funcoes": ["P002"], "funcoes_confirmadas": False},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["funcoes_confirmadas"] is True
    assert r.json()["paisagem"]["funcoes"] == ["P002"]


def test_esvaziar_as_funcoes_e_recusado_fora_do_componente(cliente, sessao):  # noqa: F811
    f, csrf = _registrar(cliente, sessao)
    r = cliente.put(
        f"/api/ativos/{f['id']}/funcoes",
        json={"versao": f["versao"], "funcoes": [], "funcoes_confirmadas": True},
        headers=csrf,
    )
    assert r.status_code == 422
    assert r.json()["detalhe"] == "Escolha ao menos uma função de negócio no Mapa de Capabilities."
    assert sorted(cliente.get(f"/api/ativos/{f['id']}").json()["paisagem"]["funcoes"]) == ["P001"]


def test_o_banco_recusa_o_link_que_a_api_recusa(sessao):  # noqa: F811
    from sqlalchemy.exc import IntegrityError

    from tests.test_conversoes_do_refinamento import _ativo

    a = _ativo(sessao.connection())
    for ruim in ("javascript:alert(1)", "https://" + "x" * 2041):
        with pytest.raises(IntegrityError), sessao.begin_nested():
            sessao.execute(
                text("update ativo set acesso_suporte_url = :u where id = :id"),
                {"u": ruim, "id": a},
            )
