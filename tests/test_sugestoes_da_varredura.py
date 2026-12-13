"""Varreduras na plataforma, V2: a sugestão da varredura pela ficha (cenários 6 a 13)."""

# ruff: noqa: F401, F811

from datetime import date

import pytest
from sqlalchemy import select

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoTecnologia,
    Dependencia,
    Resposta,
    SugestaoDescartada,
    Tecnologia,
)
from app.casos_de_uso import sugestoes_da_varredura as sv
from app.dominio.varredura import Resultado, Sugestao
from tests import apoio_de_ativos as apoio
from tests.test_manter_dependencias import (
    _ativo,
    _cache_limpo,
    _pergunta,
    _provedor,
    _responder,
    area,
    cliente,
    csrf,
    sessao,
)
from tests.test_uma_base_so import _da_carga

# Testa o mecanismo com as perguntas que ele usava antes da 0042.
pytestmark = pytest.mark.usefixtures("catalogo_antes_da_0042")

DEZ = date(2026, 11, 10)
ONZE = date(2026, 11, 11)
QUATRO = date(2026, 11, 4)


def _sug(valor="", fonte="azure", em=DEZ, evidencia=None):
    return Sugestao(valor=valor, fonte=fonte, em=em, evidencia=evidencia)


def _ficha(cliente, id_):
    r = cliente.get(f"/api/ativos/{id_}")
    assert r.status_code == 200, r.text
    return r.json()


def _confirmar(cliente, csrf, ficha, *itens, todos=False):
    corpo = {"versao": ficha["versao"]}
    corpo |= {"todos": True} if todos else {"itens": [{"alvo": a, "ref": r} for a, r in itens]}
    return cliente.post(
        f"/api/ativos/{ficha['id']}/varredura/confirmacao", json=corpo, headers=csrf
    )


def _descartar(cliente, csrf, ficha, *itens):
    corpo = {"versao": ficha["versao"], "itens": [{"alvo": a, "ref": r} for a, r in itens]}
    return cliente.post(f"/api/ativos/{ficha['id']}/varredura/descarte", json=corpo, headers=csrf)


def _tecnologia(sessao):
    s = apoio.sufixo()
    t = Tecnologia(
        tipo="banco",
        produto=f"Banco {s}",
        versao="1",
        chave_normalizada=f"banco {s}|1",
        fonte_da_data="página do fabricante",
    )
    sessao.add(t)
    sessao.flush()
    return t


# -- cenário 6 ---------------------------------------------------------------------------


def test_sugestao_em_pergunta_vazia_fica_a_confirmar(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    antes = _ficha(cliente, a["id"])
    assert _pergunta(antes, "s2")["resposta"] is None

    resultado = sv.sugerir_resposta(
        sessao, sessao.get(Ativo, a["id"]), "s2", "Exterior", _sug(evidencia="região eastus")
    )

    assert resultado is Resultado.SUGERIDA
    r = sessao.get(Resposta, (a["id"], "s2"))
    assert (r.origem, r.varredura_fonte, r.respondida_por) == ("varredura", "azure", None)
    depois = _ficha(cliente, a["id"])
    s2 = _pergunta(depois, "s2")
    assert (s2["resposta"], s2["origem"]) == ("Exterior", "varredura")
    assert s2["varredura"] == {"fonte": "azure", "em": "2026-11-10", "evidencia": "região eastus"}
    assert depois["completude"] == antes["completude"]
    if s2["obrigatoria"]:
        [p] = [p for p in depois["pendencias"] if p["chave"] == "s2"]
        assert p["texto"].startswith("Confirmar o que veio da varredura")
    assert depois["a_confirmar"] == {
        "respostas": 1,
        "hospedagem": 0,
        "tecnologias": 0,
        "dependencias": 0,
        "total": 1,
    }


def test_confirmar_vira_declarada_com_o_mesmo_valor(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    sv.sugerir_resposta(sessao, sessao.get(Ativo, a["id"]), "s2", "Exterior", _sug())
    r = _confirmar(cliente, csrf, _ficha(cliente, a["id"]), ("resposta", "s2"))
    assert r.status_code == 200, r.text
    s2 = _pergunta(r.json(), "s2")
    assert (s2["resposta"], s2["origem"], s2["varredura"]) == ("Exterior", "declarada", None)
    assert r.json()["a_confirmar"]["total"] == 0
    historico = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    assert any("Confirmado (varredura Azure de 10/11/2026)" in h["texto"] for h in historico)


def test_confirmar_com_versao_antiga_e_409(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    sv.sugerir_resposta(sessao, sessao.get(Ativo, a["id"]), "s2", "Exterior", _sug())
    ficha = _ficha(cliente, a["id"])
    ficha["versao"] -= 1
    assert _confirmar(cliente, csrf, ficha, ("resposta", "s2")).status_code == 409


def test_editar_a_sugestao_e_corrigir(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    sv.sugerir_resposta(sessao, sessao.get(Ativo, a["id"]), "s2", "Exterior", _sug())
    versao = sessao.get(Resposta, (a["id"], "s2")).versao
    ficha = _responder(cliente, csrf, a["id"], "s2", "Brasil", versao=versao)
    s2 = _pergunta(ficha, "s2")
    assert (s2["resposta"], s2["origem"], s2["varredura"]) == ("Brasil", "declarada", None)


def test_varredura_sobre_varredura_a_mais_nova_vence(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    ativo = sessao.get(Ativo, a["id"])
    sv.sugerir_resposta(sessao, ativo, "s2", "Brasil", _sug(em=QUATRO))
    assert sv.sugerir_resposta(sessao, ativo, "s2", "Exterior", _sug()) is Resultado.SUBSTITUIU
    assert sv.sugerir_resposta(sessao, ativo, "s2", "Brasil", _sug(em=QUATRO)) is Resultado.IGUAL
    assert sessao.get(Resposta, (a["id"], "s2")).valor == "Exterior"


def test_pergunta_retirada_nao_recebe_sugestao(cliente, csrf, area, sessao):
    import pytest

    from app.banco.tabelas_vocabulario import Pergunta
    from app.dominio.erros import RegraViolada

    a = _ativo(cliente, csrf, area)
    retirada = sessao.scalar(select(Pergunta.id).where(Pergunta.destino == "retirada"))
    if retirada is None:
        pytest.skip("o catálogo não tem pergunta retirada")
    with pytest.raises(RegraViolada, match="retirada"):
        sv.sugerir_resposta(sessao, sessao.get(Ativo, a["id"]), retirada, "x", _sug())


# -- cenários 7 e 8 ----------------------------------------------------------------------


def _com_brasil_declarado(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    _responder(cliente, csrf, a["id"], "s2", "Brasil")
    return a, sessao.get(Ativo, a["id"])


def test_sugestao_diferente_do_declarado_nao_grava_e_abre_divergencia(cliente, csrf, area, sessao):
    a, ativo = _com_brasil_declarado(cliente, csrf, area, sessao)
    assert sv.sugerir_resposta(sessao, ativo, "s2", "Exterior", _sug()) is Resultado.DIVERGENCIA

    r = sessao.get(Resposta, (a["id"], "s2"))
    assert (r.valor, r.origem) == ("Brasil", "declarada")
    ficha = _ficha(cliente, a["id"])
    [d] = [d for d in ficha["divergencias"] if d["id"] == "varredura-s2"]
    assert d["descricao"] == (
        "A varredura da Azure de 10/11/2026 indica Exterior; a ficha diz Brasil."
    )
    assert [o["rotulo"] for o in d["opcoes_de_correcao"]] == ["Usar o valor da varredura"]
    assert ficha["permissoes"]["resolver_divergencia"], "Manter a ficha é a resolução"


def test_usar_o_valor_da_varredura_grava_declarada(cliente, csrf, area, sessao):
    a, ativo = _com_brasil_declarado(cliente, csrf, area, sessao)
    sv.sugerir_resposta(sessao, ativo, "s2", "Exterior", _sug())
    r = cliente.post(
        f"/api/ativos/{a['id']}/divergencias/varredura-s2/correcao",
        json={"opcao": "varredura"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    s2 = _pergunta(r.json(), "s2")
    assert (s2["resposta"], s2["origem"]) == ("Exterior", "declarada")
    assert not [d for d in r.json()["divergencias"] if d["id"] == "varredura-s2"]


def test_manter_a_ficha_nao_reabre_com_a_mesma_sugestao(cliente, csrf, area, sessao):
    a, ativo = _com_brasil_declarado(cliente, csrf, area, sessao)
    sv.sugerir_resposta(sessao, ativo, "s2", "Exterior", _sug())
    [d] = [d for d in _ficha(cliente, a["id"])["divergencias"] if d["id"] == "varredura-s2"]
    r = cliente.post(
        f"/api/ativos/{a['id']}/divergencias/varredura-s2/resolucao",
        json={
            "justificativa": "Os dados ficam no Brasil; a região é só de borda.",
            "assinatura": d["assinatura"],
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text

    assert sv.sugerir_resposta(sessao, ativo, "s2", "Exterior", _sug(em=ONZE)) is (
        Resultado.DIVERGENCIA
    )
    assert not [d for d in _ficha(cliente, a["id"])["divergencias"] if d["id"] == "varredura-s2"]
    # Outro valor, numa coleta mais nova, é outra assinatura: reabre.
    sv.sugerir_resposta(sessao, ativo, "s2", "Brasil e exterior", _sug(em=date(2026, 11, 12)))
    assert [d for d in _ficha(cliente, a["id"])["divergencias"] if d["id"] == "varredura-s2"]


# -- cenário 9 ---------------------------------------------------------------------------


def _depende_de(ficha):
    return [x["origem_id"] for x in ficha["dependencias"]["depende_de"]]


def test_sso_da_varredura_so_liga_depois_de_confirmado(cliente, csrf, area, sessao):
    entra = _provedor(cliente, csrf, area, "Microsoft Entra ID")
    a = _ativo(cliente, csrf, area)
    sv.sugerir_resposta(
        sessao, sessao.get(Ativo, a["id"]), "s4", "SSO pelo Microsoft Entra ID", _sug("", "entra")
    )
    assert _depende_de(_ficha(cliente, a["id"])) == []

    r = _confirmar(cliente, csrf, _ficha(cliente, a["id"]), ("resposta", "s4"))
    assert r.status_code == 200, r.text
    assert _depende_de(r.json()) == [entra["id"]]


def test_provedor_registrado_depois_nao_liga_a_sugestao(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    sv.sugerir_resposta(
        sessao, sessao.get(Ativo, a["id"]), "s4", "SSO pelo Microsoft Entra ID", _sug("", "entra")
    )
    _provedor(cliente, csrf, area, "Microsoft Entra ID")
    assert _depende_de(_ficha(cliente, a["id"])) == []


# -- cenário 10 --------------------------------------------------------------------------


def test_dependencia_da_varredura_fica_fora_das_contas_ate_confirmar(cliente, csrf, area, sessao):
    zendesk = _ativo(cliente, csrf, area)
    databricks = _ativo(cliente, csrf, area)
    d = sv.DependenciaSugerida("dados", zendesk["id"], databricks["id"], fluxo="negocio")
    resultado = sv.sugerir_dependencia(
        sessao, sessao.get(Ativo, zendesk["id"]), d, _sug(fonte="databricks", evidencia="job 12")
    )
    assert resultado is Resultado.SUGERIDA

    ficha = _ficha(cliente, zendesk["id"])
    [envia] = ficha["dependencias"]["envia"]
    assert envia["a_confirmar"] is True
    assert envia["varredura"]["fonte"] == "databricks"
    assert envia["editavel"] is False
    assert not _pergunta(ficha, "d1")["resposta"], "não responde d1"
    assert ficha["a_confirmar"]["dependencias"] == 1

    impacto = cliente.get(f"/api/impacto/{zendesk['id']}").json()
    assert [x["id"] for x in impacto["possiveis"]] == [databricks["id"]]
    assert databricks["id"] not in [x["id"] for x in impacto["param"]]

    # O PUT de dependências não a toca.
    r = cliente.put(
        f"/api/ativos/{zendesk['id']}/dependencias",
        json={"versao": ficha["versao"], "ligacoes": []},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert [x["a_confirmar"] for x in r.json()["dependencias"]["envia"]] == [True]

    r = _confirmar(cliente, csrf, r.json(), ("dependencia", envia["id"]))
    assert r.status_code == 200, r.text
    [confirmada] = r.json()["dependencias"]["envia"]
    assert (confirmada["a_confirmar"], confirmada["fonte"]) == (False, "ficha:d1")
    assert _pergunta(r.json(), "d1")["resposta"], "agora responde d1"


def test_a_mesma_ligacao_ja_declarada_e_igual(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    ficha = _ficha(cliente, a["id"])
    r = cliente.put(
        f"/api/ativos/{a['id']}/dependencias",
        json={
            "versao": ficha["versao"],
            "ligacoes": [{"tipo": "dados", "origem_id": a["id"], "destino_id": b["id"]}],
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    d = sv.DependenciaSugerida("dados", a["id"], b["id"])
    assert sv.sugerir_dependencia(sessao, sessao.get(Ativo, a["id"]), d, _sug()) is (
        Resultado.IGUAL
    )


# -- cenário 11 --------------------------------------------------------------------------


def test_tecnologia_descartada_nao_volta(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    ativo = sessao.get(Ativo, a["id"])
    t = _tecnologia(sessao)
    assert sv.sugerir_tecnologia(sessao, ativo, t, _sug()) is Resultado.SUGERIDA
    [ligada] = [x for x in _ficha(cliente, a["id"])["tecnologias"] if x["id"] == str(t.id)]
    assert (ligada["origem"], ligada["varredura"]["fonte"]) == ("varredura", "azure")

    r = _descartar(cliente, csrf, _ficha(cliente, a["id"]), ("tecnologia", str(t.id)))
    assert r.status_code == 200, r.text
    assert sessao.get(AtivoTecnologia, (ativo.id, t.id)) is None
    assert sessao.get(SugestaoDescartada, (ativo.id, "tecnologia", t.chave_normalizada))

    assert sv.sugerir_tecnologia(sessao, ativo, t, _sug(em=ONZE)) is Resultado.JA_DESCARTADA
    assert sessao.get(AtivoTecnologia, (ativo.id, t.id)) is None
    historico = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    assert any(h["texto"] == "Sugestão da varredura descartada" for h in historico)


def test_descartar_resposta_esvazia_e_nao_volta(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    ativo = sessao.get(Ativo, a["id"])
    sv.sugerir_resposta(sessao, ativo, "s2", "Exterior", _sug())
    r = _descartar(cliente, csrf, _ficha(cliente, a["id"]), ("resposta", "s2"))
    assert r.status_code == 200, r.text
    assert _pergunta(r.json(), "s2")["resposta"] is None
    assert sv.sugerir_resposta(sessao, ativo, "s2", "Exterior", _sug()) is (
        Resultado.JA_DESCARTADA
    )


# -- cenário 12 --------------------------------------------------------------------------


def test_selo_nao_quebra_com_sugestao_nem_confirmacao(cliente, csrf, area, sessao):
    a = _da_carga()  # sem onde roda declarado, como os ativos que a varredura acha
    apoio.deixar_aprovavel(cliente, a["id"], sessao)
    assert cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf).status_code == 200
    ativo = sessao.get(Ativo, a["id"])
    # `deixar_aprovavel` deixa onde roda proposto (Azure, sem confirmar e sem fonte).
    assert sv.sugerir_hospedagem(sessao, ativo, ["saas"], _sug()) is Resultado.SUGERIDA
    sv.sugerir_tecnologia(sessao, ativo, _tecnologia(sessao), _sug())
    assert _ficha(cliente, a["id"])["selo"]["estado"] == "aprovado"

    r = _confirmar(cliente, csrf, _ficha(cliente, a["id"]), ("hospedagem", "hospedagem"))
    assert r.status_code == 200, r.text
    assert r.json()["selo"]["estado"] == "aprovado", "confirmar o mesmo valor não quebra"

    r = cliente.put(
        f"/api/ativos/{a['id']}/hospedagem",
        json={
            "versao": r.json()["versao"],
            "hospedagens": ["onprem"],
            "hospedagem_confirmada": True,
        },
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["selo"]["estado"] == "verificar", "corrigir com outro valor quebra"

# -- cenário 13 --------------------------------------------------------------------------


def test_hospedagem_sugerida_vale_proposta_com_fonte(cliente, csrf, area, sessao):
    a = _da_carga()  # sem onde roda declarado, como os ativos que a varredura acha
    antes = _ficha(cliente, a["id"])
    assert antes["paisagem"]["hospedagens"] == ["confirmar"]

    resultado = sv.sugerir_hospedagem(sessao, sessao.get(Ativo, a["id"]), ["azure"], _sug())
    assert resultado is Resultado.SUGERIDA

    ficha = _ficha(cliente, a["id"])
    assert ficha["paisagem"]["hospedagens"] == ["azure"]
    assert ficha["paisagem"]["hospedagem_confirmada"] is False
    assert ficha["paisagem"]["hospedagem_varredura"]["fonte"] == "azure"
    [onde] = [c for c in ficha["camada_1"] if c["chave"] == "onde_roda"]
    assert onde["situacao"] == "proposta"
    assert ficha["completude"] > antes["completude"]

    r = _confirmar(cliente, csrf, ficha, ("hospedagem", "hospedagem"))
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["hospedagem_confirmada"] is True
    assert r.json()["paisagem"]["hospedagem_varredura"] is None


def test_hospedagem_confirmada_diferente_abre_divergencia(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    ficha = _ficha(cliente, a["id"])
    r = cliente.put(
        f"/api/ativos/{a['id']}/hospedagem",
        json={"versao": ficha["versao"], "hospedagens": ["onprem"], "hospedagem_confirmada": True},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    ativo = sessao.get(Ativo, a["id"])
    assert sv.sugerir_hospedagem(sessao, ativo, ["azure"], _sug()) is Resultado.DIVERGENCIA
    ficha = _ficha(cliente, a["id"])
    assert ficha["paisagem"]["hospedagens"] == ["onprem"]
    [d] = [d for d in ficha["divergencias"] if d["id"] == "varredura-hospedagem"]
    r = cliente.post(
        f"/api/ativos/{a['id']}/divergencias/{d['id']}/correcao",
        json={"opcao": "varredura"},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["hospedagens"] == ["azure"]
    assert r.json()["paisagem"]["hospedagem_confirmada"] is True


# -- lote, base e início -----------------------------------------------------------------


def test_confirmar_todas_numa_operacao(cliente, csrf, area, sessao):
    a = _da_carga()  # sem onde roda declarado, como os ativos que a varredura acha
    ativo = sessao.get(Ativo, a["id"])
    sv.sugerir_resposta(sessao, ativo, "s2", "Exterior", _sug())
    sv.sugerir_hospedagem(sessao, ativo, ["azure"], _sug())
    sv.sugerir_tecnologia(sessao, ativo, _tecnologia(sessao), _sug())
    ficha = _ficha(cliente, a["id"])
    assert ficha["a_confirmar"]["total"] == 3
    r = _confirmar(cliente, csrf, ficha, todos=True)
    assert r.status_code == 200, r.text
    assert r.json()["a_confirmar"]["total"] == 0
    assert all(t["origem"] == "pessoa" for t in r.json()["tecnologias"])


def test_lista_e_inicio_mostram_quem_tem_sugestao(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    sem = _ativo(cliente, csrf, area)
    sv.sugerir_resposta(sessao, sessao.get(Ativo, a["id"]), "s2", "Exterior", _sug())
    ids = {x["id"] for x in cliente.get("/api/ativos?a_confirmar=true").json()}
    assert a["id"] in ids and sem["id"] not in ids
    inicio = cliente.get("/api/inicio").json()
    assert a["id"] in inicio["numeros"]["sugestoes_da_varredura"]["ids"]
    [s] = [s for s in inicio["sinais"] if s["chave"] == "sugestoes_da_varredura"]
    assert a["id"] in s["ids"] and sem["id"] not in s["ids"]


# -- permissão ---------------------------------------------------------------------------


def test_quem_nao_edita_o_ativo_nao_confirma_nem_descarta(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    sv.sugerir_resposta(sessao, sessao.get(Ativo, a["id"]), "s2", "Exterior", _sug())
    ficha = _ficha(cliente, a["id"])
    alheio = apoio.entra(cliente, apoio.usuario_com_papel(sessao, "comum", irrestrito=False))
    assert _confirmar(cliente, alheio, ficha, ("resposta", "s2")).status_code == 403
    assert _descartar(cliente, alheio, ficha, ("resposta", "s2")).status_code == 403
    assert sessao.get(Resposta, (a["id"], "s2")).origem == "varredura"


def test_confirmar_o_que_nao_e_sugestao_e_422(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    _responder(cliente, csrf, a["id"], "s2", "Brasil")
    r = _confirmar(cliente, csrf, _ficha(cliente, a["id"]), ("resposta", "s2"))
    assert r.status_code == 422


# -- revisão do Codex ------------------------------------------------------------------------


def _com_responsavel(cliente, csrf, sessao, a):
    """Um Responsável que edita a ficha (é o técnico) mas não vê as restritas."""
    u = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    pessoa = apoio.pessoa(sessao, usuario=u)
    ficha = _ficha(cliente, a["id"])
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": ficha["versao"], "responsavel_tecnico_id": str(pessoa.id)},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    return u


def test_restrita_so_para_quem_ve(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area, triagem=["sim", "sim", "sim", "sim"])
    ativo = sessao.get(Ativo, a["id"])
    restrita = next(
        p
        for c in _ficha(cliente, a["id"])["camadas"]
        for p in c["perguntas"]
        if p["restrita"] and p["tipo_resposta"] == "opcoes" and not p["motivo_da_dispensa"]
    )
    pid = restrita["id"]
    sv.sugerir_resposta(sessao, ativo, pid, restrita["opcoes"][0], _sug())
    u = _com_responsavel(cliente, csrf, sessao, a)
    responsavel = apoio.entra(cliente, u)

    ficha = _ficha(cliente, a["id"])
    assert ficha["a_confirmar"]["total"] == 0, "não sabe que a sugestão existe"
    assert _confirmar(cliente, responsavel, ficha, ("resposta", pid)).status_code == 422
    assert _confirmar(cliente, responsavel, ficha, todos=True).status_code == 422
    assert sessao.get(Resposta, (a["id"], pid)).origem == "varredura"

    plataforma = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha(cliente, a["id"])
    assert ficha["a_confirmar"]["total"] == 1
    assert _confirmar(cliente, plataforma, ficha, ("resposta", pid)).status_code == 200

    apoio.entra(cliente, u)
    historico = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    assert not any("Confirmado (varredura" in h["texto"] for h in historico)


def test_sugestao_trocada_depois_da_leitura_e_409(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    ativo = sessao.get(Ativo, a["id"])
    sv.sugerir_resposta(sessao, ativo, "s2", "Exterior", _sug(em=QUATRO))
    lida = _ficha(cliente, a["id"])
    sv.sugerir_resposta(sessao, ativo, "s2", "Brasil", _sug())
    assert _confirmar(cliente, csrf, lida, ("resposta", "s2")).status_code == 409


def test_nao_sei_de_uma_pessoa_nao_e_sobrescrito(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    r = cliente.put(
        f"/api/ativos/{a['id']}/respostas/s2",
        json={"valor": None, "nao_sei": True, "versao": 0},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    resultado = sv.sugerir_resposta(sessao, sessao.get(Ativo, a["id"]), "s2", "Exterior", _sug())
    assert resultado is Resultado.DIVERGENCIA
    gravada = sessao.get(Resposta, (a["id"], "s2"))
    assert (gravada.nao_sei, gravada.origem) == (True, "declarada")


def test_confirmar_sso_promove_a_aresta_pendente_da_varredura(cliente, csrf, area, sessao):
    entra = _provedor(cliente, csrf, area, "Microsoft Entra ID")
    a = _ativo(cliente, csrf, area)
    ativo = sessao.get(Ativo, a["id"])
    sv.sugerir_dependencia(
        sessao, ativo, sv.DependenciaSugerida("infra", entra["id"], a["id"]), _sug(fonte="entra")
    )
    sv.sugerir_resposta(sessao, ativo, "s4", "SSO pelo Microsoft Entra ID", _sug(fonte="entra"))
    r = _confirmar(cliente, csrf, _ficha(cliente, a["id"]), ("resposta", "s4"))
    assert r.status_code == 200, r.text
    [ligacao] = r.json()["dependencias"]["depende_de"]
    assert (ligacao["origem_id"], ligacao["a_confirmar"]) == (entra["id"], False)
    assert ligacao["fonte"] == "resposta:s4"


def test_hospedagem_sugerida_nao_muda_o_suporte(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    antes = _ficha(cliente, a["id"])["suporte"]
    sv.sugerir_hospedagem(sessao, sessao.get(Ativo, a["id"]), ["saas"], _sug())
    assert _ficha(cliente, a["id"])["suporte"] == antes


def test_descartar_pela_outra_ponta_vale_para_a_dependencia(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    d = sv.DependenciaSugerida("dados", a["id"], b["id"])
    sv.sugerir_dependencia(sessao, sessao.get(Ativo, a["id"]), d, _sug())
    ficha_b = _ficha(cliente, b["id"])
    [recebe] = ficha_b["dependencias"]["recebe"]
    assert _descartar(cliente, csrf, ficha_b, ("dependencia", recebe["id"])).status_code == 200
    resultado = sv.sugerir_dependencia(sessao, sessao.get(Ativo, a["id"]), d, _sug(em=ONZE))
    assert resultado is Resultado.JA_DESCARTADA


def test_tirar_a_tecnologia_sugerida_pelo_editor_e_descartar(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    ativo = sessao.get(Ativo, a["id"])
    t = _tecnologia(sessao)
    sv.sugerir_tecnologia(sessao, ativo, t, _sug())
    ficha = _ficha(cliente, a["id"])
    r = cliente.put(
        f"/api/ativos/{a['id']}/tecnologias",
        json={"versao": ficha["versao"], "tecnologias": []},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert sv.sugerir_tecnologia(sessao, ativo, t, _sug(em=ONZE)) is Resultado.JA_DESCARTADA


def test_sugestao_em_obrigatoria_aparece_em_faltando(cliente, csrf, area, sessao):
    """Cenário 6 numa pergunta obrigatória (a `s2` é opcional neste ativo)."""
    a = _ativo(cliente, csrf, area)
    ficha = _ficha(cliente, a["id"])
    p = next(
        p
        for c in ficha["camadas"]
        for p in c["perguntas"]
        if p["obrigatoria"]
        and not p["resposta"]
        and p["tipo_resposta"] == "opcoes"
        and not p["motivo_da_dispensa"]
        and not p["restrita"]
    )
    sv.sugerir_resposta(sessao, sessao.get(Ativo, a["id"]), p["id"], p["opcoes"][0], _sug())
    depois = _ficha(cliente, a["id"])
    [pendencia] = [x for x in depois["pendencias"] if x["chave"] == p["id"]]
    assert pendencia["texto"] == f"Confirmar o que veio da varredura: {p['texto']}"
    assert depois["completude"] == ficha["completude"]

def test_conflito_da_mesma_data_nao_alterna(cliente, csrf, area, sessao):
    """Revisão do V4: duas sugestões diferentes da mesma data não trocam a cada rodada."""
    from app.banco.tabelas_ativos import SugestaoEmConflito

    a, ativo = _com_brasil_declarado(cliente, csrf, area, sessao)
    sv.sugerir_resposta(sessao, ativo, "s2", "Exterior", _sug())
    sv.sugerir_resposta(sessao, ativo, "s2", "Brasil e exterior", _sug())
    assert sessao.get(SugestaoEmConflito, (a["id"], "resposta:s2")).valor == "Exterior"


def test_coleta_nova_da_dependencia_atualiza_o_fluxo(cliente, csrf, area, sessao):
    a = _ativo(cliente, csrf, area)
    b = _ativo(cliente, csrf, area)
    ativo = sessao.get(Ativo, a["id"])
    sv.sugerir_dependencia(
        sessao, ativo, sv.DependenciaSugerida("dados", a["id"], b["id"], fluxo="negocio"), _sug()
    )
    resultado = sv.sugerir_dependencia(
        sessao,
        ativo,
        sv.DependenciaSugerida("dados", a["id"], b["id"], fluxo="logs"),
        _sug(em=ONZE),
    )
    assert resultado is Resultado.SUBSTITUIU
    d = sessao.scalar(select(Dependencia).where(Dependencia.origem_id == a["id"]))
    assert (d.fluxo, d.varredura_em) == ("logs", ONZE)


def test_sugestao_usa_as_opcoes_que_o_put_aceita(cliente, csrf, area, sessao):
    """Revisão do V4: com dados pessoais na triagem, a `s1` perde o "Não", como no PUT."""
    import pytest

    from app.dominio.erros import RegraViolada

    a = _ativo(cliente, csrf, area, triagem=["nao", "sim", "nao", "nao"])
    s1 = _pergunta(_ficha(cliente, a["id"]), "s1")
    if "Não" in (s1["opcoes"] or []):
        pytest.skip("o catálogo não tira o Não da s1 com dados pessoais")
    r = cliente.put(
        f"/api/ativos/{a['id']}/respostas/s1", json={"valor": "Não", "versao": 0}, headers=csrf
    )
    assert r.status_code == 422
    with pytest.raises(RegraViolada):
        sv.sugerir_resposta(sessao, sessao.get(Ativo, a["id"]), "s1", "Não", _sug())