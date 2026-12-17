"""O Mapa de funções editado na aba da Organização, pela API (CA-410 a CA-414).

A divisão é o `bloco_de_capability`; a subdivisão, a `funcao`. A subdivisão com ativos só se
exclui depois de transferir cada ativo, e cada transferência fica no histórico do ativo.
"""

# ruff: noqa: F811

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoAuditoria,
    AtivoEvento,
    AtivoFuncao,
    AtivoImpactoFuncao,
    SeloAprovacao,
    SeloQuebra,
)
from app.banco.tabelas_vocabulario import Funcao
from app.dominio.nome_do_ativo import nome_normalizado
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, _engine, cliente, sessao  # noqa: F401
from tests.test_planilha_de_ativos import _baixar, _editar, _itens, _subir

MAPA = "/api/funcoes/mapa"
DIVISOES = "/api/funcoes/divisoes"
SUBDIVISOES = "/api/funcoes/subdivisoes"
_0058 = (
    Path(__file__).resolve().parents[1] / "app/banco/migrations/0058_mapa_de_funcoes_editavel.sql"
).read_text("utf-8")
_0043 = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0043_vocabulario_do_registro_igual_ao_html.sql"
).read_text("utf-8")

DIVISOES_DE_HOJE = [
    "estrategia",
    "regulatorios",
    "canais",
    "comercial",
    "engenharia",
    "operacao",
    "campo",
    "suporte",
    "tecnicas",
]


@pytest.fixture
def adm(cliente, sessao):
    return apoio.entra_com_papel(cliente, sessao)


@pytest.fixture
def conexao():
    c = _engine.connect()
    t = c.begin()
    yield c
    t.rollback()
    c.close()


def _mapa(cliente) -> dict:
    r = cliente.get(MAPA)
    assert r.status_code == 200, r.text
    return r.json()


def _divisao(cliente, adm, nome: str | None = None) -> dict:
    r = cliente.post(DIVISOES, json={"nome": nome or f"Divisão {apoio.sufixo()}"}, headers=adm)
    assert r.status_code == 201, r.text
    return r.json()


def _subdivisao(cliente, adm, divisao_id: str, nome: str | None = None, grupo=None) -> dict:
    corpo = {"divisao_id": divisao_id, "nome": nome or f"Função {apoio.sufixo()}", "grupo": grupo}
    r = cliente.post(SUBDIVISOES, json=corpo, headers=adm)
    assert r.status_code == 201, r.text
    return r.json()


def _no_mapa(cliente, divisao_id: str) -> dict:
    return next(d for d in _mapa(cliente)["divisoes"] if d["id"] == divisao_id)


def _editar_subdivisao(cliente, adm, sub: dict, **mudanca):
    corpo = {k: sub[k] for k in ("divisao_id", "nome", "grupo", "versao")} | mudanca
    return cliente.put(f"{SUBDIVISOES}/{sub['id']}", json=corpo, headers=adm)


def _transferir(cliente, adm, origem: str, ativo_id: str, destino: str):
    return cliente.post(
        f"{SUBDIVISOES}/{origem}/transferencias",
        json={"ativo_id": ativo_id, "destino_id": destino},
        headers=adm,
    )


# -- CA-410: a aba abre com o mapa de hoje ------------------------------------------------------


def test_ca410_o_mapa_abre_com_as_9_divisoes_e_as_115_subdivisoes_na_ordem(cliente, sessao):
    apoio.entra_com_papel(cliente, sessao, "comum")
    mapa = _mapa(cliente)
    assert [d["id"] for d in mapa["divisoes"]] == DIVISOES_DE_HOJE
    subdivisoes = [s["id"] for d in mapa["divisoes"] for s in d["subdivisoes"]]
    assert len(subdivisoes) == 115
    # A mesma ordem do modal de registro, que lê `GET /api/funcoes`.
    assert subdivisoes == [f["id"] for f in cliente.get("/api/funcoes").json()]
    assert subdivisoes[:2] == ["P001", "P002"] and subdivisoes[-1] == "T012"
    canais = next(d for d in mapa["divisoes"] if d["id"] == "canais")
    assert canais["area"] == "can" and canais["versao"] >= 1
    assert canais["subdivisoes"][0] == {
        "id": "P016",
        "divisao_id": "canais",
        "grupo": "Canais Tradicionais",
        "nome": "Lojas",
        "ordem": 0,
        "versao": 1,
        "n_ativos": 0,
    }


def test_ca410_a_0058_preenche_o_nome_normalizado_e_rodar_de_novo_nao_muda_nada(conexao):
    def retrato():
        return (
            conexao.execute(text("select * from bloco_de_capability order by id")).all(),
            conexao.execute(text("select * from funcao order by id")).all(),
        )

    antes = retrato()
    for _ in range(2):
        conexao.exec_driver_sql(_0058)
    assert retrato() == antes
    for nome, normalizado in conexao.execute(
        text(
            "select nome, nome_normalizado from funcao union all "
            "select nome, nome_normalizado from bloco_de_capability"
        )
    ):
        assert normalizado == nome_normalizado(nome)
    assert conexao.scalar(text("select nome_normalizado from funcao where id = 'P034'")) == (
        "retencao e fidelizacao"
    )


def _nomes_das_tecnicas(conexao) -> list:
    return conexao.execute(
        text(
            "select nome, nome_normalizado from funcao where bloco_id = 'tecnicas' union all "
            "select nome, nome_normalizado from bloco_de_capability where id = 'tecnicas'"
        )
    ).all()


def test_ca410_a_0043_rodada_de_novo_depois_da_0058_ganha_o_nome_normalizado(conexao):
    """A carga que insere sem `nome_normalizado` (0043) ganha o da regra pelo gatilho."""
    conexao.execute(text("delete from funcao where bloco_id = 'tecnicas'"))
    conexao.execute(text("delete from bloco_de_capability where id = 'tecnicas'"))
    conexao.exec_driver_sql(_0043)
    linhas = _nomes_das_tecnicas(conexao)
    assert len(linhas) == 13
    assert all(normalizado == nome_normalizado(nome) for nome, normalizado in linhas)


def test_ca410_update_so_do_nome_recalcula_e_a_0058_de_novo_nao_desfaz_a_edicao(conexao):
    """O gatilho cobre o `update` do nome; reaplicar a 0058 mantém a edição e a sequência."""
    conexao.execute(text("update funcao set nome = 'Observabilidade Plena' where id = 'T012'"))
    normalizado = "select nome_normalizado from funcao where id = 'T012'"
    assert conexao.scalar(text(normalizado)) == "observabilidade plena"
    proximo = conexao.scalar(text("select nextval('funcao_numero_seq')"))
    conexao.exec_driver_sql(_0058)
    assert conexao.scalar(text(normalizado)) == "observabilidade plena"
    assert conexao.scalar(text("select nextval('funcao_numero_seq')")) == proximo + 1


# -- CA-411: criar divisão e subdivisão -----------------------------------------------------------


def test_ca411_criar_divisao_e_subdivisao_aparece_no_mapa_no_modal_e_na_ficha(cliente, sessao, adm):
    divisao = _divisao(cliente, adm, "Divisão Nova de Teste")
    assert divisao["id"] == "divisao-nova-de-teste"
    assert divisao["area"] == divisao["id"] and divisao["subdivisoes"] == []
    assert _mapa(cliente)["divisoes"][-1]["id"] == divisao["id"]

    sub = _subdivisao(cliente, adm, divisao["id"], "Função Nova de Teste", grupo="Grupo novo")
    assert re.fullmatch(r"P\d{3}", sub["id"]) and int(sub["id"][1:]) > 103
    assert sub["divisao_id"] == divisao["id"] and sub["n_ativos"] == 0
    segunda = _subdivisao(cliente, adm, divisao["id"])
    assert int(segunda["id"][1:]) == int(sub["id"][1:]) + 1
    assert segunda["ordem"] > sub["ordem"]

    assert {
        "id": sub["id"],
        "nome": "Função Nova de Teste",
        "bloco": "Divisão Nova de Teste",
        "grupo": "Grupo novo",
    } in cliente.get("/api/funcoes").json()

    bloco = cliente.get("/api/capabilities").json()["blocos"][-1]
    assert (bloco["id"], bloco["area"]) == (divisao["id"], divisao["id"])
    assert bloco["grupos"][0]["funcoes"][0]["id"] == sub["id"]

    ativo = apoio.registrar(cliente, adm, funcoes=[sub["id"]])
    assert cliente.get(f"/api/ativos/{ativo['id']}").json()["paisagem"]["funcoes"] == [sub["id"]]
    no_mapa = _no_mapa(cliente, divisao["id"])["subdivisoes"]
    assert [s["n_ativos"] for s in no_mapa] == [1, 0]


def test_ca411_o_id_da_divisao_nova_nao_repete_o_de_uma_renomeada(cliente, adm):
    primeira = _divisao(cliente, adm, "Divisão Repetida")
    r = cliente.put(
        f"{DIVISOES}/{primeira['id']}",
        json={"nome": "Divisão Renomeada", "versao": primeira["versao"]},
        headers=adm,
    )
    assert r.status_code == 200, r.text
    assert (r.json()["id"], r.json()["nome"]) == ("divisao-repetida", "Divisão Renomeada")
    assert r.json()["versao"] == primeira["versao"] + 1
    assert _divisao(cliente, adm, "Divisão Repetida")["id"] == "divisao-repetida-2"


def test_ca411_a_divisao_nova_nao_cai_na_area_de_outra(cliente, adm):
    """O código vira a área da divisão nova: a área de uma divisão de hoje não se repete."""
    mapa = cliente.get(MAPA, headers=adm).json()["divisoes"]
    areas = {d["area"] for d in mapa if d["area"]} - {d["id"] for d in mapa}
    assert areas, "a carga tem área diferente do id"
    area = sorted(areas)[0]
    nova = _divisao(cliente, adm, area.upper())
    assert nova["id"] == nova["area"] == f"{area}-2"


# -- CA-412: a subdivisão com ativos sai depois da transferência ----------------------------------


def test_ca412_subdivisao_com_ativos_so_se_exclui_depois_de_transferir_cada_um(
    cliente, sessao, adm
):
    divisao = _divisao(cliente, adm)
    origem = _subdivisao(cliente, adm, divisao["id"], "Origem da transferência")
    destino = _subdivisao(cliente, adm, divisao["id"], "Destino da transferência")
    so_para_que_serve = apoio.registrar(cliente, adm, funcoes=[origem["id"]])
    ja_tem_o_destino = apoio.registrar(cliente, adm, funcoes=[origem["id"], destino["id"]])
    so_impacto = apoio.registrar(cliente, adm)
    sessao.add(AtivoImpactoFuncao(ativo_id=so_impacto["id"], funcao_id=origem["id"], grau="para"))
    sessao.flush()
    ativos = [so_para_que_serve, ja_tem_o_destino, so_impacto]

    recusa = cliente.delete(f"{SUBDIVISOES}/{origem['id']}", headers=adm)
    assert recusa.status_code == 409, recusa.text
    assert recusa.json()["ativos"] == 3 and "3 ativos" in recusa.json()["detalhe"]

    ligados = cliente.get(f"{SUBDIVISOES}/{origem['id']}/ativos", headers=adm).json()
    por_id = {x["id"]: (x["para_que_serve"], x["impacto"]) for x in ligados}
    assert por_id == {
        so_para_que_serve["id"]: (True, False),
        ja_tem_o_destino["id"]: (True, False),
        so_impacto["id"]: (False, True),
    }

    versoes = {a["id"]: sessao.get(Ativo, a["id"]).versao for a in ativos}
    for restantes, a in enumerate(ativos[::-1]):
        r = _transferir(cliente, adm, origem["id"], a["id"], destino["id"])
        assert r.status_code == 200, r.text
        assert len(r.json()) == 2 - restantes
    assert cliente.delete(f"{SUBDIVISOES}/{origem['id']}", headers=adm).status_code == 204

    sessao.expire_all()
    for a in ativos:
        assert sessao.get(Ativo, a["id"]).versao == versoes[a["id"]] + 1
        historico = cliente.get(f"/api/ativos/{a['id']}/historico").json()
        evento = next(i for i in historico if i["tipo"] == "funcao_transferida")
        assert "Origem da transferência" in evento["texto"]
        assert "Destino da transferência" in evento["texto"]
    funcoes = {
        a["id"]: set(
            sessao.scalars(select(AtivoFuncao.funcao_id).where(AtivoFuncao.ativo_id == a["id"]))
        )
        for a in ativos
    }
    assert funcoes[so_para_que_serve["id"]] == {destino["id"]}
    assert funcoes[ja_tem_o_destino["id"]] == {destino["id"]}
    impacto = sessao.get(AtivoImpactoFuncao, (so_impacto["id"], destino["id"]))
    assert impacto is not None and impacto.grau == "para"
    trilha = sessao.scalars(
        select(AtivoAuditoria).where(
            AtivoAuditoria.ativo_id == so_para_que_serve["id"],
            AtivoAuditoria.tabela == "ativo_funcao",
            AtivoAuditoria.campo == "funcao_id",
        )
    ).one()
    assert (trilha.valor_anterior, trilha.valor_novo) == (origem["id"], destino["id"])
    assert trilha.usuario_id is not None


def test_ca412_a_transferencia_nao_mexe_na_confirmacao_das_funcoes(cliente, sessao, adm):
    divisao = _divisao(cliente, adm)
    origem = _subdivisao(cliente, adm, divisao["id"])
    destino = _subdivisao(cliente, adm, divisao["id"])
    ativo = apoio.registrar(cliente, adm, funcoes=[origem["id"]])
    antes = sessao.get(Ativo, ativo["id"]).funcoes_confirmadas
    assert _transferir(cliente, adm, origem["id"], ativo["id"], destino["id"]).status_code == 200
    sessao.expire_all()
    assert sessao.get(Ativo, ativo["id"]).funcoes_confirmadas == antes


def test_ca412_a_transferencia_recusa_destino_invalido_e_ativo_que_nao_esta_na_origem(cliente, adm):
    divisao = _divisao(cliente, adm)
    origem = _subdivisao(cliente, adm, divisao["id"])
    ativo = apoio.registrar(cliente, adm, funcoes=[origem["id"]])
    fora = apoio.registrar(cliente, adm)
    assert _transferir(cliente, adm, origem["id"], ativo["id"], origem["id"]).status_code == 422
    assert _transferir(cliente, adm, origem["id"], ativo["id"], "nao-existe").status_code == 422
    assert _transferir(cliente, adm, origem["id"], fora["id"], "P001").status_code == 409
    assert _transferir(cliente, adm, "nao-existe", ativo["id"], "P001").status_code == 404


# -- CA-413: a divisão só sai vazia; mover leva os ativos -----------------------------------------


def test_ca413_divisao_so_se_exclui_vazia(cliente, adm):
    divisao = _divisao(cliente, adm)
    sub = _subdivisao(cliente, adm, divisao["id"])
    recusa = cliente.delete(f"{DIVISOES}/{divisao['id']}", headers=adm)
    assert recusa.status_code == 409, recusa.text
    assert recusa.json()["subdivisoes"] == 1 and "1 subdivisão" in recusa.json()["detalhe"]
    assert cliente.delete(f"{SUBDIVISOES}/{sub['id']}", headers=adm).status_code == 204
    assert cliente.delete(f"{DIVISOES}/{divisao['id']}", headers=adm).status_code == 204
    assert divisao["id"] not in [d["id"] for d in _mapa(cliente)["divisoes"]]
    assert cliente.delete(f"{DIVISOES}/{divisao['id']}", headers=adm).status_code == 404


def test_ca413_mover_subdivisao_de_divisao_leva_os_ativos(cliente, adm):
    de, para = _divisao(cliente, adm), _divisao(cliente, adm)
    _subdivisao(cliente, adm, para["id"])
    sub = _subdivisao(cliente, adm, de["id"], grupo="Grupo antigo")
    ativo = apoio.registrar(cliente, adm, funcoes=[sub["id"]])

    r = _editar_subdivisao(cliente, adm, sub, divisao_id=para["id"], grupo=None)
    assert r.status_code == 200, r.text
    movida = r.json()
    assert (movida["id"], movida["divisao_id"], movida["grupo"]) == (sub["id"], para["id"], None)
    assert movida["versao"] == sub["versao"] + 1 and movida["n_ativos"] == 1

    assert _no_mapa(cliente, de["id"])["subdivisoes"] == []
    assert [s["id"] for s in _no_mapa(cliente, para["id"])["subdivisoes"]][-1] == sub["id"]
    bloco = next(
        b for b in cliente.get("/api/capabilities").json()["blocos"] if b["id"] == para["id"]
    )
    caixa = next(f for g in bloco["grupos"] for f in g["funcoes"] if f["id"] == sub["id"])
    assert caixa["ativos"] == [ativo["id"]]


def test_ca413_mudar_a_ordem_das_divisoes_e_das_subdivisoes(cliente, adm):
    primeira, segunda = _divisao(cliente, adm), _divisao(cliente, adm)
    r = cliente.post(f"{DIVISOES}/{segunda['id']}/mover", json={"direcao": "anterior"}, headers=adm)
    assert r.status_code == 200, r.text
    assert [d["id"] for d in r.json()["divisoes"]][-2:] == [segunda["id"], primeira["id"]]

    a, b = _subdivisao(cliente, adm, primeira["id"]), _subdivisao(cliente, adm, primeira["id"])
    r = cliente.post(f"{SUBDIVISOES}/{a['id']}/mover", json={"direcao": "seguinte"}, headers=adm)
    assert r.status_code == 200, r.text
    assert [s["id"] for s in _no_mapa(cliente, primeira["id"])["subdivisoes"]] == [b["id"], a["id"]]
    # A divisão de hoje continua na ordem depois de renumerada.
    r = cliente.post(f"{DIVISOES}/campo/mover", json={"direcao": "seguinte"}, headers=adm)
    ids = [d["id"] for d in r.json()["divisoes"]]
    assert ids[:6] == DIVISOES_DE_HOJE[:6] and ids[6:8] == ["suporte", "campo"]


# -- CA-414: perfil, nome repetido e versão --------------------------------------------------------


@pytest.mark.parametrize(
    ("metodo", "caminho"),
    [
        ("post", DIVISOES),
        ("put", f"{DIVISOES}/estrategia"),
        ("delete", f"{DIVISOES}/estrategia"),
        ("post", SUBDIVISOES),
        ("put", f"{SUBDIVISOES}/P001"),
        ("delete", f"{SUBDIVISOES}/P001"),
        ("post", f"{SUBDIVISOES}/P001/transferencias"),
        ("get", f"{SUBDIVISOES}/P001/ativos"),
    ],
)
def test_ca414_quem_nao_administra_dicionarios_recebe_403(cliente, sessao, metodo, caminho):
    csrf = apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.request(metodo.upper(), caminho, json={}, headers=csrf).status_code == 403


def test_ca414_nome_repetido_recebe_409_divisao_entre_divisoes_subdivisao_no_mapa_todo(
    cliente, adm
):
    r = cliente.post(DIVISOES, json={"nome": "  estrategia E   PLANEJAMENTO "}, headers=adm)
    assert r.status_code == 409 and "divisão" in r.json()["detalhe"]
    corpo = {"divisao_id": "estrategia", "nome": "NOVOS NEGOCIOS", "grupo": None}
    r = cliente.post(SUBDIVISOES, json=corpo, headers=adm)
    assert r.status_code == 409 and "subdivisão" in r.json()["detalhe"]
    # Em outra divisão também: a planilha acha a função pelo nome no mapa todo.
    r = cliente.post(SUBDIVISOES, json=corpo | {"divisao_id": "canais"}, headers=adm)
    assert r.status_code == 409 and "Mapa de funções" in r.json()["detalhe"]

    divisao = _divisao(cliente, adm)
    r = cliente.put(
        f"{DIVISOES}/{divisao['id']}",
        json={"nome": "Operação", "versao": divisao["versao"]},
        headers=adm,
    )
    assert r.status_code == 409
    sub = _subdivisao(cliente, adm, "estrategia")
    assert _editar_subdivisao(cliente, adm, sub, nome="Gestão Orçamentária").status_code == 409
    assert _editar_subdivisao(cliente, adm, sub, nome="novos  negócios").status_code == 409
    # Mudar só a caixa do próprio nome não é repetir.
    r = _editar_subdivisao(cliente, adm, sub, nome=sub["nome"].upper())
    assert r.status_code == 200, r.text


def test_ca414_o_nome_repetido_da_carga_fica_e_ninguem_mais_o_usa(cliente, adm):
    """P075 (Operação) e P082 (Serviço de campo) já se chamam "Controle de execução"."""
    repetidas = [
        s
        for d in _mapa(cliente)["divisoes"]
        for s in d["subdivisoes"]
        if s["nome"].lower() == "controle de execução"
    ]
    assert sorted(s["id"] for s in repetidas) == ["P075", "P082"]
    # A que já se repete segue editável sem trocar o nome.
    r = _editar_subdivisao(cliente, adm, repetidas[0], grupo="Grupo novo")
    assert r.status_code == 200, r.text
    # Ninguém cria nem renomeia para ele.
    r = cliente.post(
        SUBDIVISOES,
        json={"divisao_id": "canais", "nome": "Controle de Execucao", "grupo": None},
        headers=adm,
    )
    assert r.status_code == 409
    sub = _subdivisao(cliente, adm, "canais")
    assert _editar_subdivisao(cliente, adm, sub, nome="controle de execução").status_code == 409


def test_ca414_edicao_sobre_versao_antiga_recebe_409(cliente, adm):
    divisao = _divisao(cliente, adm)
    corpo = {"nome": "Nome da primeira edição", "versao": divisao["versao"]}
    assert cliente.put(f"{DIVISOES}/{divisao['id']}", json=corpo, headers=adm).status_code == 200
    r = cliente.put(f"{DIVISOES}/{divisao['id']}", json=corpo | {"nome": "Outro"}, headers=adm)
    assert r.status_code == 409 and "Recarregue" in r.json()["detalhe"]

    sub = _subdivisao(cliente, adm, divisao["id"])
    assert _editar_subdivisao(cliente, adm, sub, nome="Primeira edição").status_code == 200
    assert _editar_subdivisao(cliente, adm, sub, nome="Segunda edição").status_code == 409


def test_ca414_divisao_inexistente_na_subdivisao_e_422(cliente, adm):
    corpo = {"divisao_id": "nao-existe", "nome": "Sem divisão", "grupo": None}
    assert cliente.post(SUBDIVISOES, json=corpo, headers=adm).status_code == 422


# -- renomear: a planilha reconhece o nome novo e recusa o velho ---------------------------------


def test_renomear_a_planilha_aceita_o_nome_novo_e_recusa_o_velho(cliente, sessao, adm):
    divisao = _divisao(cliente, adm)
    sub = _subdivisao(cliente, adm, divisao["id"], "Nome velho da função")
    ativo = apoio.registrar(cliente, adm, funcoes=[sub["id"]])
    antiga = _baixar(cliente)

    r = _editar_subdivisao(cliente, adm, sub, nome="Nome novo da função")
    assert r.status_code == 200 and r.json()["id"] == sub["id"]

    # A linha baixada antes da renomeação é recusada: o ativo ganhou versão nova.
    item = _itens(_subir(cliente, adm, antiga))[ativo["codigo"]]
    assert item["acao"] == "recusada" and "depois do download" in item["motivo"]
    nova = _baixar(cliente)
    velha = _editar(nova, {ativo["codigo"]: {"funcoes": "Nome velho da função"}})
    item = _itens(_subir(cliente, adm, velha))[ativo["codigo"]]
    assert item["acao"] == "recusada"
    assert "“Nome velho da função” não está na lista" in item["motivo"]
    corrigida = _editar(nova, {ativo["codigo"]: {"funcoes": "NOME NOVO DA FUNCAO"}})
    assert _itens(_subir(cliente, adm, corrigida))[ativo["codigo"]]["acao"] == "sem_mudanca"


def test_planilha_antiga_nao_troca_p075_por_p082_depois_de_renomear_p075(cliente, sessao, adm):
    """Depois de renomear P075, "Controle de execução" só acha P082; a linha velha não vale."""
    ativo = apoio.registrar(cliente, adm, funcoes=["P075"])
    antiga = _baixar(cliente)
    p075 = next(
        s for d in _mapa(cliente)["divisoes"] for s in d["subdivisoes"] if s["id"] == "P075"
    )
    assert _editar_subdivisao(cliente, adm, p075, nome="Controle operacional").status_code == 200

    for linhas in (antiga, _editar(antiga, {ativo["codigo"]: {"criticidade": "Alta"}})):
        item = _itens(_subir(cliente, adm, linhas))[ativo["codigo"]]
        assert item["acao"] == "recusada" and "depois do download" in item["motivo"]
    sessao.expire_all()
    assert set(
        sessao.scalars(select(AtivoFuncao.funcao_id).where(AtivoFuncao.ativo_id == ativo["id"]))
    ) == {"P075"}


# -- revisão cruzada: id que não volta, versão, ligações, selo, cache ----------------------------


def test_id_excluido_nao_volta_e_o_pedido_antigo_nao_cai_na_caixa_nova(cliente, adm):
    """A subdivisão nova não herda o id da excluída; a divisão nova, nem o código."""
    divisao = _divisao(cliente, adm, "Divisão Que Sai")
    destino = _subdivisao(cliente, adm, divisao["id"])
    # A excluída é a de maior `P`: o `max + 1` de antes daria o id dela de novo.
    sub = _subdivisao(cliente, adm, divisao["id"], "Subdivisão que sai")
    numeros = [
        int(s["id"][1:])
        for d in _mapa(cliente)["divisoes"]
        for s in d["subdivisoes"]
        if re.fullmatch(r"P\d+", s["id"])
    ]
    assert int(sub["id"][1:]) == max(numeros)
    ativo = apoio.registrar(cliente, adm, funcoes=[destino["id"]])
    assert cliente.delete(f"{SUBDIVISOES}/{sub['id']}", headers=adm).status_code == 204

    nova = _subdivisao(cliente, adm, divisao["id"], "Subdivisão que sai")
    assert int(nova["id"][1:]) > int(sub["id"][1:]) and nova["versao"] == 1
    assert _editar_subdivisao(cliente, adm, sub, nome="Pedido antigo").status_code == 404
    r = _transferir(cliente, adm, destino["id"], ativo["id"], sub["id"])
    assert r.status_code == 422, r.text
    assert _transferir(cliente, adm, sub["id"], ativo["id"], destino["id"]).status_code == 404

    for s in (nova, destino):
        _transferir(cliente, adm, s["id"], ativo["id"], "P001")
        assert cliente.delete(f"{SUBDIVISOES}/{s['id']}", headers=adm).status_code == 204
    assert cliente.delete(f"{DIVISOES}/{divisao['id']}", headers=adm).status_code == 204
    recriada = _divisao(cliente, adm, "Divisão Que Sai")
    assert recriada["id"] == f"{divisao['id']}-2"
    r = cliente.put(
        f"{DIVISOES}/{divisao['id']}", json={"nome": "Antigo", "versao": 1}, headers=adm
    )
    assert r.status_code == 404


def test_mover_da_versao_nova_as_duas_caixas_trocadas(cliente, adm):
    """A carga começa em 0: a caixa que vai de 1 para 1 também mudou de lugar."""
    antes = {s["id"]: s for s in _no_mapa(cliente, "canais")["subdivisoes"]}
    primeira, segunda = list(antes)[:2]
    r = cliente.post(f"{SUBDIVISOES}/{segunda}/mover", json={"direcao": "anterior"}, headers=adm)
    assert r.status_code == 200, r.text
    depois = {s["id"]: s for s in _no_mapa(cliente, "canais")["subdivisoes"]}
    assert list(depois)[:2] == [segunda, primeira]
    for id in (primeira, segunda):
        assert depois[id]["versao"] == antes[id]["versao"] + 1


def test_transferencia_com_o_destino_so_numa_das_duas_ligacoes(cliente, sessao, adm):
    divisao = _divisao(cliente, adm)
    origem, destino = (
        _subdivisao(cliente, adm, divisao["id"]),
        _subdivisao(cliente, adm, divisao["id"]),
    )
    ativo = apoio.registrar(cliente, adm, funcoes=[origem["id"], destino["id"]])
    sessao.add(AtivoImpactoFuncao(ativo_id=ativo["id"], funcao_id=origem["id"], grau="degrada"))
    sessao.flush()

    assert _transferir(cliente, adm, origem["id"], ativo["id"], destino["id"]).status_code == 200
    sessao.expire_all()
    funcoes = set(
        sessao.scalars(select(AtivoFuncao.funcao_id).where(AtivoFuncao.ativo_id == ativo["id"]))
    )
    assert funcoes == {destino["id"]}
    impactos = sessao.scalars(
        select(AtivoImpactoFuncao).where(AtivoImpactoFuncao.ativo_id == ativo["id"])
    ).all()
    assert [(i.funcao_id, i.grau) for i in impactos] == [(destino["id"], "degrada")]
    evento = next(
        i
        for i in cliente.get(f"/api/ativos/{ativo['id']}/historico").json()
        if i["tipo"] == "funcao_transferida"
    )
    assert "passou para" in evento["texto"]


def test_transferir_ativo_desativado_com_selo_vigente_nao_quebra_o_selo(cliente, sessao):
    eu = apoio.usuario_com_papel(sessao, "superusuario")
    adm = apoio.entra(cliente, eu)
    divisao = _divisao(cliente, adm)
    origem, destino = (
        _subdivisao(cliente, adm, divisao["id"]),
        _subdivisao(cliente, adm, divisao["id"]),
    )
    ativo = apoio.registrar(cliente, adm, funcoes=[origem["id"]])
    sessao.add(AtivoImpactoFuncao(ativo_id=ativo["id"], funcao_id=origem["id"], grau="para"))
    a = sessao.get(Ativo, ativo["id"])
    a.situacao = "desativado"
    sessao.add(
        SeloAprovacao(
            ativo_id=a.id,
            profundidade=a.profundidade or "basica",
            aprovado_por=eu.id,
            papel_do_aprovador="superusuario",
        )
    )
    sessao.flush()

    assert _transferir(cliente, adm, origem["id"], ativo["id"], destino["id"]).status_code == 200
    sessao.expire_all()
    assert sessao.scalars(select(SeloQuebra).where(SeloQuebra.ativo_id == a.id)).all() == []
    assert sessao.get(Ativo, a.id).situacao == "desativado"
    for tabela in ("ativo_funcao", "ativo_impacto_funcao"):
        trilha = sessao.scalars(
            select(AtivoAuditoria).where(
                AtivoAuditoria.ativo_id == a.id,
                AtivoAuditoria.tabela == tabela,
                AtivoAuditoria.campo == "funcao_id",
            )
        ).one()
        assert (trilha.valor_anterior, trilha.valor_novo) == (origem["id"], destino["id"])
        assert trilha.usuario_id == eu.id


def test_cache_cheio_antes_de_renomear_transferir_e_excluir_mostra_o_novo(cliente, adm):
    divisao = _divisao(cliente, adm)
    origem, destino = (
        _subdivisao(cliente, adm, divisao["id"]),
        _subdivisao(cliente, adm, divisao["id"]),
    )
    ativo = apoio.registrar(cliente, adm, funcoes=[origem["id"]])

    def no_mapa(id):
        return next(
            (s for s in _no_mapa(cliente, divisao["id"])["subdivisoes"] if s["id"] == id), None
        )

    def no_modal(id):
        return next((f for f in cliente.get("/api/funcoes").json() if f["id"] == id), None)

    assert no_mapa(origem["id"])["n_ativos"] == 1 and no_modal(origem["id"]) is not None
    r = _editar_subdivisao(cliente, adm, no_mapa(origem["id"]), nome="Renomeada com cache")
    assert r.status_code == 200
    assert no_mapa(origem["id"])["nome"] == "Renomeada com cache"
    assert no_modal(origem["id"])["nome"] == "Renomeada com cache"

    assert _transferir(cliente, adm, origem["id"], ativo["id"], destino["id"]).status_code == 200
    assert no_mapa(origem["id"])["n_ativos"] == 0 and no_mapa(destino["id"])["n_ativos"] == 1

    assert cliente.delete(f"{SUBDIVISOES}/{origem['id']}", headers=adm).status_code == 204
    assert no_mapa(origem["id"]) is None and no_modal(origem["id"]) is None


def test_subdivisao_sem_grupo_no_corpo_nasce_sem_grupo(cliente, adm):
    divisao = _divisao(cliente, adm)
    r = cliente.post(
        SUBDIVISOES, json={"divisao_id": divisao["id"], "nome": "Sem grupo"}, headers=adm
    )
    assert r.status_code == 201, r.text
    assert r.json()["grupo"] is None


def test_renomear_e_mudar_de_divisao_explicam_a_versao_nova_no_historico(cliente, sessao):
    quem = apoio.usuario_com_papel(sessao, "superusuario")
    adm = apoio.entra(cliente, quem)
    origem, outra = _divisao(cliente, adm, "Divisão de Origem"), _divisao(cliente, adm, "Outra")
    sub = _subdivisao(cliente, adm, origem["id"], "Nome de antes")
    ativo = apoio.registrar(cliente, adm, funcoes=[sub["id"]])

    def versao() -> int:
        sessao.expire_all()
        return sessao.get(Ativo, ativo["id"]).versao

    antes = versao()
    r = _editar_subdivisao(cliente, adm, sub, nome="Nome de depois")
    assert r.status_code == 200, r.text
    assert versao() == antes + 1
    r = _editar_subdivisao(cliente, adm, r.json(), divisao_id=outra["id"])
    assert r.status_code == 200, r.text
    assert versao() == antes + 2

    eventos = [
        (i["tipo"], i["texto"])
        for i in cliente.get(f"/api/ativos/{ativo['id']}/historico").json()
        if i["tipo"] in ("funcao_renomeada", "funcao_movida")
    ]
    assert sorted(t for t, _ in eventos) == ["funcao_movida", "funcao_renomeada"]
    textos = dict(eventos)
    assert "“Nome de antes” renomeada para “Nome de depois”" in textos["funcao_renomeada"]
    assert "da divisão “Divisão de Origem” para “Outra”" in textos["funcao_movida"]
    assert "na reorganização do Mapa de funções por" in textos["funcao_movida"]
    sessao.expire_all()
    autores = sessao.scalars(
        select(AtivoEvento.por).where(
            AtivoEvento.ativo_id == ativo["id"],
            AtivoEvento.tipo.in_(("funcao_renomeada", "funcao_movida")),
        )
    ).all()
    assert autores == [quem.id, quem.id]


def test_edicao_recusada_nao_toca_nos_ativos(cliente, sessao, adm):
    """Versão velha, nome repetido ou divisão inexistente: 409/422 antes da versão nova."""
    divisao = _divisao(cliente, adm)
    sub = _subdivisao(cliente, adm, divisao["id"])
    ativo = apoio.registrar(cliente, adm, funcoes=[sub["id"]])
    versao = sessao.get(Ativo, ativo["id"]).versao
    for mudanca, codigo in (
        ({"nome": "Outro nome", "versao": sub["versao"] + 1}, 409),
        ({"nome": "Lojas"}, 409),
        ({"divisao_id": "nao-existe"}, 422),
    ):
        assert _editar_subdivisao(cliente, adm, sub, **mudanca).status_code == codigo
    sessao.expire_all()
    assert sessao.get(Ativo, ativo["id"]).versao == versao


def test_excluir_de_novo_o_codigo_que_a_0043_ressuscitou_nao_falha(cliente, sessao, adm):
    """Reaplicar a 0043 depois de editar o mapa não é suportado, mas não quebra a exclusão."""
    assert cliente.delete(f"{SUBDIVISOES}/T012", headers=adm).status_code == 204
    sessao.connection().exec_driver_sql(_0043)
    assert sessao.get(Funcao, "T012") is not None
    assert cliente.delete(f"{SUBDIVISOES}/T012", headers=adm).status_code == 204
    retirados = sessao.execute(
        text("select count(*) from codigo_retirado where id = 'T012'")
    ).scalar_one()
    assert retirados == 1
