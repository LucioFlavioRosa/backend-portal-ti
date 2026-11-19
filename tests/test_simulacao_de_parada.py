"""§7.3: o que para junto. Regra pura, sem banco; a rota está em `test_manter_dependencias`."""

from app.dominio.impacto import Aresta, FuncaoDeclarada, simular


def infra(origem, destino):
    return Aresta(origem=origem, destino=destino, tipo="infra")


def para(origem, destino, grau="para"):
    return Aresta(origem=origem, destino=destino, tipo="para", grau=grau)


def dados(origem, destino):
    return Aresta(origem=origem, destino=destino, tipo="dados")


def dentro(pai, filho):
    return Aresta(origem=pai, destino=filho, tipo="dentro")


def test_g5_toda_dependencia_de_infra_derruba():
    r = simular("a", [infra("a", "b"), infra("a", "c")])
    assert set(r.param) == {"b", "c"}
    assert r.param["b"].nivel == 1


def test_o_sentido_importa_quem_depende_nao_derruba_o_provedor():
    assert simular("b", [infra("a", "b")]).param == {}


def test_propaga_com_nivel_e_caminho():
    arestas = [infra("a", "b"), infra("b", "c")]
    r = simular("a", arestas)
    assert r.param["c"].nivel == 2
    assert r.param["c"].via == (arestas[1],)


def test_para_respeita_o_grau_e_degradar_nao_propaga():
    r = simular("a", [para("a", "b", "degrada"), infra("b", "c")])
    assert set(r.degradam) == {"b"}
    assert r.param == {}


def test_dois_caminhos_no_mesmo_nivel_ficam_e_o_mais_grave_vale():
    arestas = [infra("a", "x"), infra("a", "y"), para("x", "z", "degrada"), infra("y", "z")]
    r = simular("a", arestas)
    assert "z" in r.param
    assert len(r.param["z"].via) == 2


def test_nivel_mais_longo_nao_entra_no_caminho():
    arestas = [infra("a", "z"), infra("a", "b"), infra("b", "z")]
    assert simular("a", arestas).param["z"].nivel == 1
    assert len(simular("a", arestas).param["z"].via) == 1


def test_g6_ciclo_nao_trava_e_quem_parou_nao_aparece():
    r = simular("a", [infra("a", "b"), infra("b", "c"), infra("c", "a")])
    assert set(r.param) == {"b", "c"}


def test_laco_sem_o_ativo_tambem_termina():
    r = simular("a", [infra("a", "b"), infra("b", "c"), infra("c", "b")])
    assert set(r.param) == {"b", "c"}


def test_possiveis_sao_quem_recebe_dados_de_quem_parou():
    r = simular("a", [infra("a", "b"), dados("b", "c"), dados("a", "d"), dados("a", "b")])
    assert set(r.possiveis) == {"c", "d"}
    assert "b" not in r.possiveis


def test_quem_so_degrada_nao_gera_possiveis():
    r = simular("a", [para("a", "b", "degrada"), dados("b", "c")])
    assert r.possiveis == {}


def test_dados_nao_derrubam():
    assert simular("a", [dados("a", "b")]).param == {}


def _funcoes(r):
    return {f.id: f for f in r.funcoes}


def test_funcao_para_quando_todos_os_ativos_dela_param():
    r = simular("a", [infra("a", "b")], funcoes={"f1": ("a", "b")})
    assert _funcoes(r)["f1"].estado == "para"
    assert _funcoes(r)["f1"].por == ("a", "b")
    assert _funcoes(r)["f1"].total == 2


def test_funcao_fica_parcial_quando_so_parte_para():
    r = simular("a", [], funcoes={"f1": ("a", "b", "c")})
    assert _funcoes(r)["f1"].estado == "parcial"
    assert _funcoes(r)["f1"].por == ("a",)


def test_funcao_com_ativo_que_so_degrada_fica_parcial():
    r = simular("a", [para("a", "b", "degrada")], funcoes={"f1": ("a", "b")})
    assert _funcoes(r)["f1"].estado == "parcial"


def test_funcao_sem_ninguem_afetado_nao_aparece():
    assert simular("a", [], funcoes={"f1": ("x",)}).funcoes == ()


def test_funcao_declarada_entra_com_o_grau():
    r = simular("a", [], declaradas={"a": (FuncaoDeclarada("f1", "degrada"),)})
    f = _funcoes(r)["f1"]
    assert (f.estado, f.declarada, f.total) == ("degrada", True, 0)


def test_funcao_declarada_como_para_sobe_a_parcial():
    r = simular(
        "a",
        [],
        funcoes={"f1": ("a", "b")},
        declaradas={"a": (FuncaoDeclarada("f1", "para"),)},
    )
    f = _funcoes(r)["f1"]
    assert (f.estado, f.declarada) == ("para", True)


def test_funcao_declarada_de_quem_caiu_em_cadeia_tambem_conta():
    r = simular("a", [infra("a", "b")], declaradas={"b": (FuncaoDeclarada("f1", "para"),)})
    assert _funcoes(r)["f1"].por == ("b",)


def test_infra_sempre_derruba_mesmo_com_grau_informado():
    r = simular("a", [Aresta(origem="a", destino="b", tipo="infra", grau="degrada")])
    assert set(r.param) == {"b"}


# -- o que roda dentro (ajustes pós-teste, A1) ----------------------------------------------


def test_modulo_e_extensao_param_junto_com_o_pai():
    r = simular("sap", [dentro("sap", "modulo"), dentro("sap", "extensao")])
    assert set(r.param) == {"modulo", "extensao"}
    assert {x.nivel for x in r.param.values()} == {1}
    assert r.param["modulo"].via[0].tipo == "dentro"


def test_o_que_roda_dentro_para_em_cadeia():
    r = simular("sap", [dentro("sap", "modulo"), dentro("modulo", "extensao")])
    assert r.param["extensao"].nivel == 2


def test_o_filho_parar_nao_derruba_o_pai():
    assert simular("modulo", [dentro("sap", "modulo")]).param == {}