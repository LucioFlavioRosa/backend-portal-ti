"""Derivação e herança pela API (README de refinamento de campos, PR 3)."""

from datetime import date

import pytest
from sqlalchemy import select

from app.banco.tabelas_ativos import Ativo, Resposta, Triagem
from app.dominio.perguntas import SUPORTE_INTERNO
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

# Testa o mecanismo com as perguntas que ele usava antes da 0042.
pytestmark = pytest.mark.usefixtures("catalogo_antes_da_0042")

FORNECEDOR = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "fornecedor"}
INTERMEDIARIA = ["nao", "sim", "sim", "nao"]


def _perguntas(ficha) -> dict:
    return {p["id"]: p for c in ficha["camadas"] for p in c["perguntas"]}


def _registrar(cliente, sessao, **ajustes):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    return apoio.registrar(cliente, csrf, apoio.area(sessao).id, **ajustes), csrf


def test_saas_deriva_infra_acesso_e_monitoracao(cliente, sessao):  # noqa: F811
    f, _ = _registrar(
        cliente,
        sessao,
        respostas_do_registro=FORNECEDOR,
        modelo_gestao="fornecedor",
        hospedagens=["saas"],
        triagem=INTERMEDIARIA,
    )
    p = _perguntas(f)
    assert (p["s3"]["resposta"], p["s3"]["derivada_de"]) == ("Pela internet", "onde_roda")
    assert p["i6"]["resposta"] == "Responsabilidade do fornecedor (SaaS)"
    d2 = sessao.get(Resposta, (f["id"], "d2"))
    assert d2.valor == "Não depende de serviços de infraestrutura da Aegea"
    assert d2.origem == "derivada"


def test_saas_com_a_pergunta_3_marcada_registra_a_triagem_como_derivada(cliente, sessao):  # noqa: F811
    f, _ = _registrar(
        cliente,
        sessao,
        respostas_do_registro=FORNECEDOR,
        modelo_gestao="fornecedor",
        hospedagens=["saas"],
        triagem=INTERMEDIARIA,
    )
    t = sessao.scalars(select(Triagem).where(Triagem.ativo_id == f["id"])).one()
    assert t.origens == ["declarada", "declarada", "derivada", "declarada"]


def test_na_aegea_os_dados_ficam_no_brasil(cliente, sessao):  # noqa: F811
    f, _ = _registrar(cliente, sessao, hospedagens=["azure"], triagem=INTERMEDIARIA)
    p = _perguntas(f)
    assert (p["s2"]["resposta"], p["s2"]["derivada_de"]) == ("Brasil", "onde_roda")
    assert (p["s3"]["resposta"], p["s3"]["derivada_de"]) == ("Internet e rede interna", "registro")


def test_processo_critico_propoe_criticidade_alta(cliente, sessao):  # noqa: F811
    # FN-1: o registro pela rota exige a criticidade; a proposta vale para o ativo da carga.
    csrf = apoio.entra_com_papel(cliente, sessao)
    f = apoio.registrar_como_carga(sessao, triagem=["sim", "sim", "nao", "nao"])
    assert f["paisagem"]["criticidade"] == "Alta"
    assert f["paisagem"]["criticidade_origem"] == "derivada"
    campo = next(c for c in f["camada_1"] if c["chave"] == "criticidade")
    assert campo["situacao"] == "proposta"
    r = cliente.patch(
        f"/api/ativos/{f['id']}/paisagem",
        json={"versao": f["versao"], "criticidade": "Média"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["criticidade"] == "Média"
    assert r.json()["paisagem"]["criticidade_origem"] == "Plataforma"


def _modulo_de(cliente, csrf, sessao, pai):  # noqa: F811
    return apoio.registrar(
        cliente,
        csrf,
        apoio.area(sessao).id,
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "mesmo",
            "quem": "fornecedor",
        },
        triagem=INTERMEDIARIA,
    )


def test_modulo_le_do_pai_e_nao_tem_pendencia_do_herdado(cliente, sessao):  # noqa: F811
    pai, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    r = cliente.put(
        f"/api/ativos/{pai['id']}/respostas/s4",
        json={"valor": "SSO pelo Microsoft Entra ID", "nao_sei": False, "versao": 0},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    m = _modulo_de(cliente, csrf, sessao, pai)
    s4 = _perguntas(m)["s4"]
    assert s4["resposta"] == "SSO pelo Microsoft Entra ID"
    assert (s4["herdada_de_id"], s4["herdada_de_nome"]) == (pai["id"], pai["nome"])
    # 24/11/2026: pedida e editável; a resposta do pai é que tira a pendência.
    assert (s4["obrigatoria"], s4["herda_se_vazia"]) == (True, True)
    assert s4["motivo_da_dispensa"] is None
    assert sessao.get(Resposta, (m["id"], "s4")) is None, "herança não copia"
    pendentes = {p["chave"] for p in m["pendencias"]}
    assert "s4" not in pendentes
    # Ninguém respondeu o2: ela aparece no módulo e fica pendente.
    o2 = _perguntas(m)["o2"]
    assert (o2["obrigatoria"], o2["herda_se_vazia"], o2["resposta"]) == (True, True, None)
    assert "o2" in pendentes
    # A documentação é opcional do registro: herda, mas não vira pendência.
    i10 = _perguntas(m)["i10"]
    assert (i10["obrigatoria"], i10["herda_se_vazia"]) == (False, True)
    assert "i10" not in pendentes
    # O vencimento do contrato é opcional do registro: herda, mas não vira pendência.
    o3 = _perguntas(m)["o3"]
    assert (o3["obrigatoria"], o3["herda_se_vazia"]) == (False, True)
    assert "o3" not in pendentes
    assert _perguntas(m)["d2"]["herda_se_vazia"] is True


def test_mudar_o_pai_muda_o_que_o_modulo_mostra(cliente, sessao):  # noqa: F811
    pai, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    m = _modulo_de(cliente, csrf, sessao, pai)
    assert _perguntas(m)["s4"]["resposta"] is None
    cliente.put(
        f"/api/ativos/{pai['id']}/respostas/s4",
        json={"valor": "Senha própria do sistema", "nao_sei": False, "versao": 0},
        headers=csrf,
    )
    depois = cliente.get(f"/api/ativos/{m['id']}").json()
    assert _perguntas(depois)["s4"]["resposta"] == "Senha própria do sistema"


def _responder(cliente, csrf, ativo_id, pergunta, valor, versao):  # noqa: F811
    r = cliente.put(
        f"/api/ativos/{ativo_id}/respostas/{pergunta}",
        json={"valor": valor, "nao_sei": False, "versao": versao},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_a_resposta_do_modulo_vence_a_do_pai_e_limpar_volta_a_herdar(cliente, sessao):  # noqa: F811
    pai, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    _responder(cliente, csrf, pai["id"], "o3", "2027-03", 0)
    m = _modulo_de(cliente, csrf, sessao, pai)
    assert _perguntas(m)["o3"]["resposta"] == "2027-03"
    assert "o3" not in {p["chave"] for p in m["pendencias"]}

    proprio = _perguntas(_responder(cliente, csrf, m["id"], "o3", "2026-12", 0))["o3"]
    assert proprio["resposta"] == "2026-12"
    assert (proprio["herdada_de_id"], proprio["herda_se_vazia"]) == (None, True)
    do_pai = _perguntas(cliente.get(f"/api/ativos/{pai['id']}").json())["o3"]
    assert do_pai["resposta"] == "2027-03", "responder no módulo não muda o pai"

    limpo = _perguntas(_responder(cliente, csrf, m["id"], "o3", "", proprio["versao"]))["o3"]
    assert (limpo["resposta"], limpo["herdada_de_id"]) == ("2027-03", pai["id"])


def test_a_extensao_responde_a_continuidade_e_herda_se_vazia(cliente, sessao):  # noqa: F811
    pai, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    _responder(cliente, csrf, pai["id"], "i11", "Até 1 h", 0)
    ext = apoio.registrar(
        cliente,
        csrf,
        apoio.area(sessao).id,
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": pai["id"],
            "quemDentro": "outro",
            "quem": "fornecedor",
        },
        triagem=INTERMEDIARIA,
    )
    assert ext["classificacao"]["natureza"] == "extensao"
    i11 = _perguntas(ext)["i11"]
    assert i11["motivo_da_dispensa"] is None
    assert (i11["resposta"], i11["herdada_de_id"], i11["herda_se_vazia"]) == (
        "Até 1 h",
        pai["id"],
        True,
    )
    proprio = _perguntas(_responder(cliente, csrf, ext["id"], "i11", "Até 24 h", 0))["i11"]
    assert (proprio["resposta"], proprio["herdada_de_id"]) == ("Até 24 h", None)


def test_dados_seguem_herdando_da_plataforma_so_para_leitura(cliente, sessao):  # noqa: F811
    plataforma, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    painel = apoio.registrar(
        cliente, csrf, apoio.area(sessao).id, respostas_do_registro=DADOS, triagem=INTERMEDIARIA
    )
    _ferramenta(sessao, plataforma, painel)
    r = cliente.put(
        f"/api/ativos/{painel['id']}/respostas/s4",
        json={"valor": "SSO pelo Microsoft Entra ID", "nao_sei": False, "versao": 0},
        headers=csrf,
    )
    assert r.status_code == 422, r.text
    assert "herda de" in r.json()["detalhe"]


def test_a_base_conta_o_herdado_como_a_ficha(cliente, sessao):  # noqa: F811
    pai, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    m = _modulo_de(cliente, csrf, sessao, pai)
    ficha = cliente.get(f"/api/ativos/{m['id']}").json()
    linha = next(x for x in cliente.get("/api/ativos").json() if x["id"] == m["id"])
    assert linha["pendencias"] == len(ficha["pendencias"])
    assert linha["completude"] == round(ficha["completude"] * 100)
    assert sessao.get(Ativo, m["id"]).pai_id is not None


# -- revisão do Codex ------------------------------------------------------------------

DADOS = {"campo": "nao", "dentro": "nao", "uso": "d", "quem": "fornecedor"}


def _ferramenta(sessao, plataforma, ativo):  # noqa: F811
    """A ligação que a ferramenta cria: da plataforma para quem roda nela."""
    from app.banco.tabelas_ativos import Dependencia
    from app.casos_de_uso.ler_ficha import FONTE_DA_FERRAMENTA

    sessao.add(
        Dependencia(
            origem_id=plataforma["id"],
            destino_id=ativo["id"],
            tipo="infra",
            situacao="ativa",
            fonte=FONTE_DA_FERRAMENTA,
            declarada_no_ativo=ativo["id"],
        )
    )
    sessao.flush()


def test_dados_herda_da_plataforma_e_nao_de_quem_o_consome(cliente, sessao):  # noqa: F811
    plataforma, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    cliente.put(
        f"/api/ativos/{plataforma['id']}/respostas/s4",
        json={"valor": "SSO pelo Microsoft Entra ID", "nao_sei": False, "versao": 0},
        headers=csrf,
    )
    painel = apoio.registrar(
        cliente, csrf, apoio.area(sessao).id, respostas_do_registro=DADOS, triagem=INTERMEDIARIA
    )
    consumidor = apoio.registrar(cliente, csrf, apoio.area(sessao).id, triagem=INTERMEDIARIA)
    _ferramenta(sessao, plataforma, painel)
    _ferramenta(sessao, painel, consumidor)
    s4 = _perguntas(cliente.get(f"/api/ativos/{painel['id']}").json())["s4"]
    assert s4["herdada_de_id"] == plataforma["id"]
    assert s4["resposta"] == "SSO pelo Microsoft Entra ID"


def test_a_base_e_a_avaliacao_contam_o_herdado_do_pai(cliente, sessao):  # noqa: F811
    pai, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    cliente.put(
        f"/api/ativos/{pai['id']}/respostas/o2",
        json={
            "valor": "Equipe interna da Aegea",
            "nao_sei": False,
            "versao": _perguntas(pai)["o2"]["versao"],
        },
        headers=csrf,
    )
    m = _modulo_de(cliente, csrf, sessao, pai)
    from app.casos_de_uso import base_do_inventario

    [linha] = [x for x in base_do_inventario.carregar(sessao) if str(x.id) == m["id"]]
    assert linha.respondeu("o2"), "o herdado conta como respondido"


def _linha_da_base(sessao, ativo_id):  # noqa: F811
    from app.casos_de_uso import base_do_inventario

    [linha] = [x for x in base_do_inventario.carregar(sessao) if str(x.id) == ativo_id]
    return linha


def test_a_d2_calculada_das_ligacoes_do_pai_vale_no_modulo(cliente, sessao):  # noqa: F811
    """Revisão do Codex: a d2 do pai não é resposta gravada, sai das ligações dele."""
    pai, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    provedor = apoio.registrar(cliente, csrf, apoio.area(sessao).id, triagem=INTERMEDIARIA)
    r = cliente.put(
        f"/api/ativos/{pai['id']}/dependencias",
        json={
            "versao": pai["versao"],
            "ligacoes": [{"tipo": "infra", "origem_id": provedor["id"], "destino_id": pai["id"]}],
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    d2_do_pai = _perguntas(cliente.get(f"/api/ativos/{pai['id']}").json())["d2"]["resposta"]
    assert provedor["nome"] in d2_do_pai
    m = _modulo_de(cliente, csrf, sessao, pai)
    d2 = _perguntas(m)["d2"]
    assert (d2["resposta"], d2["herdada_de_id"]) == (d2_do_pai, pai["id"])
    assert _linha_da_base(sessao, m["id"]).respondeu("d2"), "a base conta igual à ficha"


def test_a_sugestao_da_varredura_no_modulo_segura_a_heranca(cliente, sessao):  # noqa: F811
    """Revisão do Codex: ficha e base tratam a sugestão do mesmo jeito."""
    pai, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    _responder(cliente, csrf, pai["id"], "o2", SUPORTE_INTERNO, 0)
    m = _modulo_de(cliente, csrf, sessao, pai)
    sessao.add(
        Resposta(
            ativo_id=m["id"],
            pergunta_id="o2",
            valor="Fornecedor do produto",
            origem="varredura",
            varredura_fonte="azure",
            varredura_em=date(2026, 11, 20),
            versao=1,
        )
    )
    sessao.flush()
    ficha = cliente.get(f"/api/ativos/{m['id']}").json()
    o2 = _perguntas(ficha)["o2"]
    assert (o2["resposta"], o2["origem"], o2["herdada_de_id"]) == (
        "Fornecedor do produto",
        "varredura",
        None,
    )
    assert "o2" in {p["chave"] for p in ficha["pendencias"]}
    linha = _linha_da_base(sessao, m["id"])
    assert not linha.respondeu("o2")
    assert linha.pendencias == len(ficha["pendencias"])


def test_na_base_a_resposta_do_modulo_vence_a_do_pai(cliente, sessao):  # noqa: F811
    pai, csrf = _registrar(cliente, sessao, triagem=INTERMEDIARIA)
    m = _modulo_de(cliente, csrf, sessao, pai)
    _responder(cliente, csrf, m["id"], "o8", "99,5%", 0)
    from app.casos_de_uso import base_do_inventario

    base = {str(x.id): x for x in base_do_inventario.carregar(sessao)}
    assert base[m["id"]].respondeu("o8"), "a resposta própria vale, mesmo sem a do pai"
    assert not base[pai["id"]].respondeu("o8"), "e não sobe para o pai"


def test_a_pergunta_3_derivada_nao_vira_resposta_de_pessoa(cliente, sessao):  # noqa: F811
    f, csrf = _registrar(
        cliente,
        sessao,
        respostas_do_registro=FORNECEDOR,
        modelo_gestao="fornecedor",
        hospedagens=["saas"],
        triagem=INTERMEDIARIA,
    )
    r = cliente.put(
        f"/api/ativos/{f['id']}/hospedagem",
        json={"versao": f["versao"], "hospedagens": ["azure"], "hospedagem_confirmada": True},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    s3 = _perguntas(r.json())["s3"]
    assert s3["resposta"] is None, "ninguém respondeu a pergunta 3: ela veio do SaaS"
