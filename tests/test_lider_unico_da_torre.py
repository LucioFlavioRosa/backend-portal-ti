"""CA-284: a torre tem um líder, escolhido entre as pessoas, e o registro o mostra."""

# ruff: noqa: F401, F811

from uuid import uuid4

from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import LiderDaTorre
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao


def _definir(cliente, csrf, torre_id, pessoa_id, versao):
    return cliente.put(
        f"/api/organizacao/torres/{torre_id}/lider",
        json={"pessoa_id": str(pessoa_id) if pessoa_id else None, "versao": versao},
        headers=csrf,
    )


def _torre_na_organizacao(cliente, torre_id):
    org = cliente.get("/api/organizacao").json()
    return next(t for t in org["torres"] if t["id"] == torre_id)


def test_ca284_definir_o_lider_grava_uma_pessoa_e_trocar_substitui(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    ana = apoio.pessoa(sessao, nome="Ana Líder")
    bia = apoio.pessoa(sessao, nome="Bia Líder")

    r = _definir(cliente, csrf, t.id, ana.id, 1)
    assert r.status_code == 200, r.text
    assert [x["nome"] for x in r.json()["lideres"]] == ["Ana Líder"]
    assert r.json()["lider"] == "Ana Líder"
    assert r.json()["versao"] == 2

    r = _definir(cliente, csrf, t.id, bia.id, 2)
    assert r.status_code == 200, r.text
    assert [x["nome"] for x in _torre_na_organizacao(cliente, t.id)["lideres"]] == ["Bia Líder"]


def test_ca284_versao_desatualizada_e_409_e_nao_grava(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    ana = apoio.pessoa(sessao, nome="Ana Líder")
    assert _definir(cliente, csrf, t.id, ana.id, 1).status_code == 200

    r = _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 1)

    assert r.status_code == 409
    assert [x["nome"] for x in _torre_na_organizacao(cliente, t.id)["lideres"]] == ["Ana Líder"]


def test_ca284_o_registro_mostra_o_lider_definido(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id)
    lider = _definir(cliente, csrf, t.id, apoio.pessoa(sessao, nome="Carla Líder").id, 1)
    [unico] = lider.json()["lideres"]

    ficha = apoio.registrar(
        cliente, csrf, torre_id=t.id, n2_id=n2.id, lider_da_torre_id=unico["id"]
    )

    assert ficha["paisagem"]["lider_da_torre_nome"] == "Carla Líder"


def test_ca284_trocar_o_lider_leva_os_ativos_da_torre_para_o_novo(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id)
    primeiro = apoio.lider(sessao, t.id, "Primeiro")
    apoio.lider(sessao, t.id, "Segundo")
    ficha = apoio.registrar(
        cliente, csrf, torre_id=t.id, n2_id=n2.id, lider_da_torre_id=str(primeiro.id)
    )

    r = _definir(cliente, csrf, t.id, apoio.pessoa(sessao, nome="Dora Líder").id, t.versao)

    assert r.status_code == 200, r.text
    [unico] = r.json()["lideres"]
    assert unico["nome"] == "Dora Líder"
    sessao.expire_all()
    assert str(sessao.get(Ativo, ficha["id"]).lider_da_torre_id) == unico["id"]
    ficha = cliente.get(f"/api/ativos/{ficha['id']}").json()
    assert ficha["paisagem"]["lider_da_torre_nome"] == "Dora Líder"


def test_ca284_tirar_o_lider_sem_ativo_deixa_a_torre_sem_lider(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    assert _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 1).status_code == 200

    r = _definir(cliente, csrf, t.id, None, 2)

    assert r.status_code == 200, r.text
    assert r.json()["lideres"] == []


def test_ca284_tirar_o_lider_de_algum_ativo_e_409(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    lider = apoio.lider(sessao, t.id, "Em uso")
    n2 = apoio.n2(sessao, t.id)
    apoio.registrar(cliente, csrf, torre_id=t.id, n2_id=n2.id, lider_da_torre_id=str(lider.id))

    r = _definir(cliente, csrf, t.id, None, t.versao)

    assert r.status_code == 409
    assert r.json()["detalhe"].startswith("Este líder tem 1 sistema.")


def test_ca284_pessoa_ou_torre_que_nao_existe(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)

    sem_pessoa = _definir(cliente, csrf, t.id, uuid4(), 1)
    assert sem_pessoa.status_code == 422
    assert sem_pessoa.json()["detalhe"] == "Escolha o líder entre as pessoas cadastradas."
    assert _definir(cliente, csrf, "torre-que-nao-existe", None, 1).status_code == 404


def test_ca284_o_grupo_dos_business_partners_nao_tem_lider(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        "/api/organizacao/business-partners",
        json={"nome": f"Negócio {apoio.sufixo()}", "owner": None},
        headers=csrf,
    )
    grupo = _torre_na_organizacao(cliente, r.json()["torre_id"])

    r = _definir(cliente, csrf, grupo["id"], apoio.pessoa(sessao).id, grupo["versao"])

    assert r.status_code == 422


def test_ca284_so_quem_mantem_a_estrutura_define_o_lider(cliente, sessao):
    t = apoio.torre(sessao)
    pessoa = apoio.pessoa(sessao)
    for perfil in ("comum", "owner"):
        csrf = apoio.entra_com_papel(cliente, sessao, perfil)
        assert _definir(cliente, csrf, t.id, pessoa.id, 1).status_code == 403, perfil
    assert _torre_na_organizacao(cliente, t.id)["lideres"] == []


def test_ca284_editar_a_torre_nao_grava_mais_o_texto_antigo(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    r = cliente.put(
        f"/api/organizacao/torres/{t.id}",
        json={"nome": t.nome, "lider": "Texto solto", "ativo": True, "versao": 1},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["lider"] is None


def test_ca284_o_organograma_mostra_o_lider_definido_e_nao_o_texto_antigo(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    t.lider = "Texto antigo"
    sessao.flush()
    r = _definir(cliente, csrf, t.id, apoio.pessoa(sessao, nome="Eva Líder").id, t.versao)
    assert r.status_code == 200, r.text

    arvore = cliente.get("/api/tech-for-business", params={"torre": t.id}).json()["arvore"]

    [torre] = arvore["torres"]
    assert (torre["torre"], torre["lider"]) == (t.nome, "Eva Líder")

# -- revisão da COR-1: o líder é a pessoa, e a troca guarda o anterior -------------------


def _historico_do_lider(cliente, ativo_id, novo_id):
    h = cliente.get(f"/api/ativos/{ativo_id}/historico").json()
    return next(
        i
        for i in h
        if i["tipo"] == "alteracao"
        and i["campo"] == "lider_da_torre_id"
        and i["valor_novo"] == novo_id
    )


def test_ca284_a_troca_cria_o_lider_novo_e_o_historico_guarda_o_nome_de_antes(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id)
    ana = apoio.pessoa(sessao, nome="Ana Antes")
    [antes] = _definir(cliente, csrf, t.id, ana.id, 1).json()["lideres"]
    ficha = apoio.registrar(
        cliente, csrf, torre_id=t.id, n2_id=n2.id, lider_da_torre_id=antes["id"]
    )
    versao_do_ativo = sessao.get(Ativo, ficha["id"]).versao

    r = _definir(cliente, csrf, t.id, apoio.pessoa(sessao, nome="Bia Depois").id, 2)

    assert r.status_code == 200, r.text
    [depois] = r.json()["lideres"]
    assert depois["id"] != antes["id"] and depois["nome"] == "Bia Depois"
    sessao.expire_all()
    ativo = sessao.get(Ativo, ficha["id"])
    assert str(ativo.lider_da_torre_id) == depois["id"]
    assert ativo.versao == versao_do_ativo + 1
    item = _historico_do_lider(cliente, ficha["id"], depois["id"])
    assert (item["valor_anterior"], item["valor_anterior_nome"]) == (antes["id"], "Ana Antes")
    assert item["valor_novo_nome"] == "Bia Depois"


def test_ca284_o_lider_traz_a_pessoa_e_renomear_a_pessoa_renomeia_o_lider(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    homonima = apoio.pessoa(sessao, nome="Mesmo Nome")
    escolhida = apoio.pessoa(sessao, nome="Mesmo Nome")
    [lider] = _definir(cliente, csrf, t.id, escolhida.id, 1).json()["lideres"]
    assert lider["pessoa_id"] == str(escolhida.id) != str(homonima.id)

    r = cliente.put(
        f"/api/organizacao/pessoas/{escolhida.id}",
        json={"nome": "Nome Novo", "email": escolhida.email, "versao": escolhida.versao},
        headers=csrf,
    )
    assert r.status_code == 200, r.text

    torre = _torre_na_organizacao(cliente, t.id)
    assert [x["nome"] for x in torre["lideres"]] == ["Nome Novo"]
    assert torre["lider"] == "Nome Novo"


def test_ca284_escolher_de_novo_um_lider_anterior_volta_a_mesma_linha(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    ana, bia = apoio.pessoa(sessao), apoio.pessoa(sessao)
    [primeira] = _definir(cliente, csrf, t.id, ana.id, 1).json()["lideres"]
    assert _definir(cliente, csrf, t.id, bia.id, 2).status_code == 200

    r = _definir(cliente, csrf, t.id, ana.id, 3)

    assert r.status_code == 200, r.text
    assert [x["id"] for x in r.json()["lideres"]] == [primeira["id"]]


def test_ca284_tirar_o_ultimo_lider_nao_traz_de_volta_o_texto_antigo(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    t.lider = "Texto antigo"
    sessao.flush()
    assert _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 1).status_code == 200

    r = _definir(cliente, csrf, t.id, None, 2)

    assert (r.json()["lideres"], r.json()["lider"]) == ([], None)
    arvore = cliente.get("/api/tech-for-business", params={"torre": t.id}).json()["arvore"]
    assert arvore["torres"][0]["lider"] == ""


def test_ca284_o_cadastro_antigo_de_lider_recusa_o_segundo(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    assert _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 1).status_code == 200

    r = cliente.post(
        "/api/organizacao/lideres", json={"torre_id": t.id, "nome": "Outro"}, headers=csrf
    )

    assert r.status_code == 422
    assert r.json()["detalhe"] == "Esta torre já tem líder. Para trocar, use a troca de líder."


def test_ca284_o_lider_substituido_nao_se_escolhe_mais(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id)
    [antes] = _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 1).json()["lideres"]
    assert _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 2).status_code == 200

    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(torre_id=t.id, n2_id=n2.id, lider_da_torre_id=antes["id"]),
        headers=csrf,
    )

    assert r.status_code == 422
    assert r.json()["detalhe"] == "Escolha um líder da torre deste ativo."

# -- segunda revisão da COR-1: rotas antigas, vários líderes e o histórico ----------------


def _lider_da_pessoa(sessao, torre_id, pessoa, ordem=1):
    linha = LiderDaTorre(
        torre_id=torre_id, nome=pessoa.nome, pessoa_id=pessoa.id, ordem=ordem, versao=1
    )
    sessao.add(linha)
    sessao.flush()
    return linha


def _trocas(cliente, ativo_id):
    return [
        (i["valor_anterior_nome"], i["valor_novo_nome"])
        for i in cliente.get(f"/api/ativos/{ativo_id}/historico").json()
        if i["tipo"] == "alteracao"
        and i["campo"] == "lider_da_torre_id"
        and i["valor_anterior"]  # a troca, e não o registro
    ]


def test_ca284_as_rotas_antigas_recusam_o_lider_substituido(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    [antes] = _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 1).json()["lideres"]
    assert _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 2).status_code == 200
    frase = "Este líder já foi substituído e fica só no histórico."

    editar = cliente.put(
        f"/api/organizacao/lideres/{antes['id']}", json={"nome": "Outro", "versao": 2}, headers=csrf
    )
    apagar = cliente.delete(f"/api/organizacao/lideres/{antes['id']}", headers=csrf)
    mover = cliente.post(
        f"/api/organizacao/lideres/{antes['id']}/mover", json={"direcao": "anterior"}, headers=csrf
    )

    assert [(x.status_code, x.json()["detalhe"]) for x in (editar, apagar, mover)] == [
        (422, frase)
    ] * 3


def test_ca284_o_nome_do_lider_com_pessoa_se_corrige_na_pessoa(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    [lider] = _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 1).json()["lideres"]

    r = cliente.put(
        f"/api/organizacao/lideres/{lider['id']}",
        json={"nome": "Outro Nome", "versao": lider["versao"]},
        headers=csrf,
    )

    assert r.status_code == 422
    assert r.json()["detalhe"] == (
        "O nome do líder vem da pessoa: corrija o nome no cadastro de pessoas."
    )


def test_ca284_o_cadastro_antigo_de_lider_exige_a_pessoa(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    eva = apoio.pessoa(sessao, nome="Eva Cadastrada")

    sem = cliente.post(
        "/api/organizacao/lideres", json={"torre_id": t.id, "nome": "Texto"}, headers=csrf
    )
    com = cliente.post(
        "/api/organizacao/lideres", json={"torre_id": t.id, "pessoa_id": str(eva.id)}, headers=csrf
    )

    assert (sem.status_code, sem.json()["detalhe"]) == (
        422,
        "Escolha o líder entre as pessoas cadastradas.",
    )
    assert com.status_code == 201, com.text
    assert (com.json()["nome"], com.json()["pessoa_id"]) == ("Eva Cadastrada", str(eva.id))


def test_ca284_a_torre_com_dois_lideres_mostra_os_dois_e_a_troca_resolve(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id)
    ana = apoio.pessoa(sessao, nome="Ana Dupla")
    primeira = _lider_da_pessoa(sessao, t.id, ana)
    segunda = _lider_da_pessoa(sessao, t.id, ana, ordem=2)  # a mesma pessoa, duas linhas
    outro = apoio.lider(sessao, t.id, "Homônimo Ambíguo")  # sem pessoa: nome ambíguo
    fichas = [
        apoio.registrar(cliente, csrf, torre_id=t.id, n2_id=n2.id, lider_da_torre_id=str(x.id))
        for x in (primeira, segunda, outro)
    ]
    assert len(_torre_na_organizacao(cliente, t.id)["lideres"]) == 3
    versoes = [sessao.get(Ativo, f["id"]).versao for f in fichas]

    r = _definir(cliente, csrf, t.id, ana.id, t.versao)

    assert r.status_code == 200, r.text
    assert [x["id"] for x in r.json()["lideres"]] == [str(primeira.id)]
    sessao.expire_all()
    for ficha in fichas:
        assert str(sessao.get(Ativo, ficha["id"]).lider_da_torre_id) == str(primeira.id)
    assert [sessao.get(Ativo, f["id"]).versao for f in fichas] == [
        versoes[0],
        versoes[1] + 1,
        versoes[2] + 1,
    ]
    assert _trocas(cliente, fichas[1]["id"])[0] == ("Ana Dupla", "Ana Dupla")
    assert _trocas(cliente, fichas[2]["id"])[0] == ("Homônimo Ambíguo", "Ana Dupla")


def test_ca284_trazer_de_volta_o_lider_anterior_registra_a_volta(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id)
    ana, bia = apoio.pessoa(sessao, nome="Ana Volta"), apoio.pessoa(sessao, nome="Bia Meio")
    [primeira] = _definir(cliente, csrf, t.id, ana.id, 1).json()["lideres"]
    ficha = apoio.registrar(
        cliente, csrf, torre_id=t.id, n2_id=n2.id, lider_da_torre_id=primeira["id"]
    )
    versao = sessao.get(Ativo, ficha["id"]).versao
    assert _definir(cliente, csrf, t.id, bia.id, 2).status_code == 200

    assert _definir(cliente, csrf, t.id, ana.id, 3).status_code == 200

    sessao.expire_all()
    ativo = sessao.get(Ativo, ficha["id"])
    assert (str(ativo.lider_da_torre_id), ativo.versao) == (primeira["id"], versao + 2)
    assert sorted(_trocas(cliente, ficha["id"])) == [
        ("Ana Volta", "Bia Meio"),
        ("Bia Meio", "Ana Volta"),
    ]


def test_ca284_a_torre_com_lider_no_historico_nao_se_apaga(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id)
    outra = apoio.torre(sessao)
    n2_outra = apoio.n2(sessao, outra.id)
    [antes] = _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 1).json()["lideres"]
    ficha = apoio.registrar(
        cliente, csrf, torre_id=t.id, n2_id=n2.id, lider_da_torre_id=antes["id"]
    )
    assert _definir(cliente, csrf, t.id, None, 2).status_code == 409  # o ativo usa o líder
    assert _definir(cliente, csrf, t.id, apoio.pessoa(sessao).id, 2).status_code == 200
    # O ativo sai da torre: ela fica sem sistema, mas o histórico dele cita o líder de antes.
    atual = sessao.get(Ativo, ficha["id"])
    sessao.refresh(atual)
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": atual.versao, "torre_id": outra.id, "n2_id": n2_outra.id},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert _definir(cliente, csrf, t.id, None, 3).status_code == 200
    assert cliente.delete(f"/api/organizacao/n2/{n2.id}", headers=csrf).status_code == 204

    r = cliente.delete(f"/api/organizacao/torres/{t.id}", headers=csrf)

    assert r.status_code == 409
    assert r.json()["detalhe"] == (
        "Esta torre tem líderes no histórico dos sistemas: desative a torre em vez de apagá-la."
    )
    assert _trocas(cliente, ficha["id"])