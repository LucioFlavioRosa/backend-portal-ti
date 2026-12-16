"""Planilha de ativos: a regra de cada linha, sem banco (CA-380 a CA-383)."""

from dataclasses import replace

import pytest

from app.dominio import planilha_de_ativos as p
from app.dominio.erros import NaoAutorizado, RegraViolada
from app.dominio.planilha_de_ativos import (
    AtivoNaPlanilha,
    ItemDaPlanilha,
    ListasDaPlanilha,
    Opcoes,
    PessoaDaPlanilha,
)


def _listas() -> ListasDaPlanilha:
    return ListasDaPlanilha(
        situacoes=Opcoes.de(
            "Situação", [("Em uso", "em-uso"), ("Em implantação", "implementacao")]
        ),
        criticidades=Opcoes.de("Criticidade", [("Alta", "Alta"), ("Média", "Média")]),
        tolerancias=Opcoes.de("Tempo limite de parada", [("Até 1 dia", "Até 1 dia")]),
        torres=Opcoes.de("Torre", [("Infra", "infra"), ("Dados", "dados")]),
        n2_por_torre={"infra": Opcoes.de("N2 ou BP", [("Redes", "infra-redes")])},
        lideres_por_torre={"infra": Opcoes.de("Líder da torre", [("Ana Líder", "lid-1")])},
        bps=Opcoes.de("BP de negócio", [("BP Comercial", "bp-1")]),
        pessoas_por_email={"tec@exemplo.invalid": "id-tec", "olga@exemplo.invalid": "id-owner"},
    )


def _ativo(**ajustes) -> AtivoNaPlanilha:
    base = {
        "codigo": "erp",
        "versao": 3,
        "nome": "ERP Financeiro",
        "descricao": "Controla o caixa",
        "situacao": "Em uso",
        "criticidade": "Alta",
        "tolerancia": "Até 1 dia",
        "cmdb_codigo": "CI0001",
        "acesso": "ServiceNow",
        "torre": "Infra",
        "n2": "Redes",
        "lider": "Ana Líder",
        "owner": PessoaDaPlanilha("Olga Dona", "olga@exemplo.invalid"),
        "tecnico": PessoaDaPlanilha("Tiago Técnico", "tec@exemplo.invalid"),
        "negocio": PessoaDaPlanilha("Nara Negócio", None),
    }
    return AtivoNaPlanilha.de(**(base | ajustes))


# -- o cabeçalho e as células ------------------------------------------------------------------


def test_o_cabecalho_acha_as_colunas_em_qualquer_ordem_e_ignora_as_a_mais():
    rotulos = [c.rotulo for c in p.COLUNAS]
    lido = [*reversed(rotulos), "Anotações minhas"]
    indices = p.indices_do_cabecalho([r.upper() for r in lido])
    assert set(indices) == {c.chave for c in p.COLUNAS}
    assert indices["codigo"] == len(rotulos) - 1


def test_cabecalho_renomeado_ou_faltando_e_recusado_com_a_coluna():
    rotulos = [c.rotulo for c in p.COLUNAS]
    rotulos[rotulos.index("Torre")] = "Torre da TI"
    with pytest.raises(RegraViolada, match="Falta: Torre"):
        p.indices_do_cabecalho(rotulos)


def test_cabecalho_repetido_e_recusado():
    with pytest.raises(RegraViolada, match="duas vezes"):
        p.indices_do_cabecalho([*(c.rotulo for c in p.COLUNAS), "nome"])


@pytest.mark.parametrize(
    ("valor", "texto"),
    [
        (None, ""),
        ("  Redes  ", "Redes"),
        (3.0, "3"),
        (3, "3"),
        ("'=SOMA(A1)", "=SOMA(A1)"),
        ("'-cuidado", "-cuidado"),
        ("'abc", "'abc"),
    ],
)
def test_texto_da_celula(valor, texto):
    assert p.texto_da_celula(valor) == texto


def test_protecao_de_formula_ida_e_volta_nao_muda_o_texto():
    """A célula protegida no download volta igual ao ativo (CA-380)."""
    from app.dominio.itens_do_inventario_ia import celula_de_planilha

    for original in ("=1+1", "+55 11", "-risco", "@alias", "|pipe"):
        assert p.texto_da_celula(celula_de_planilha(original)) == original


def test_versao_so_aceita_inteiro():
    assert p.versao_da_celula("12") == 12
    for ruim in ("", "abc", "1,5"):
        with pytest.raises(RegraViolada, match="Versão"):
            p.versao_da_celula(ruim)


# -- o que a linha muda (CA-380, CA-381) ---------------------------------------------------------


def test_ca380_a_linha_do_download_devolvida_sem_mexer_nao_muda_coluna_nenhuma():
    ativo = _ativo()
    assert p.colunas_mudadas(ativo, ativo.celulas()) == []


def test_ca380_diferenca_de_caixa_e_acento_nas_listas_nao_e_mudanca():
    ativo = _ativo()
    celulas = ativo.celulas() | {"situacao": "EM USO", "torre": "infra", "lider": "ana lider"}
    assert p.colunas_mudadas(ativo, celulas) == []


def test_ca381_so_a_celula_editada_muda_so_aquele_campo():
    ativo = _ativo()
    celulas = ativo.celulas() | {"criticidade": "Média"}
    assert p.colunas_mudadas(ativo, celulas) == ["criticidade"]


def test_texto_livre_conta_a_diferenca_de_caixa():
    ativo = _ativo()
    assert p.colunas_mudadas(ativo, ativo.celulas() | {"cmdb_codigo": "ci0001"}) == ["cmdb_codigo"]


def test_celula_vazia_mantem_o_valor():
    ativo = _ativo()
    vazias = dict.fromkeys(ativo.celulas(), "") | {"codigo": "erp", "versao": "3"}
    assert p.colunas_mudadas(ativo, vazias) == []


def test_nao_sei_so_muda_se_o_ativo_ainda_nao_esta_marcado():
    ativo = _ativo()
    assert p.colunas_mudadas(ativo, ativo.celulas() | {"tecnico": "Não sei"}) == ["tecnico"]
    marcado = _ativo(tecnico=None, marcas=frozenset({"responsavel_tecnico"}))
    assert marcado.celula("tecnico") == "Não sei"
    assert p.colunas_mudadas(marcado, marcado.celulas()) == []


def test_pessoa_vale_pelo_email_ou_pelo_nome():
    ativo = _ativo()
    for escrito in ("TEC@exemplo.invalid", "Tiago Tecnico <tec@exemplo.invalid>"):
        assert p.colunas_mudadas(ativo, ativo.celulas() | {"tecnico": escrito}) == []
    assert p.colunas_mudadas(ativo, ativo.celulas() | {"negocio": "nara negocio"}) == []
    assert p.colunas_mudadas(ativo, ativo.celulas() | {"negocio": "Outra Pessoa"}) == ["negocio"]


def test_nao_se_aplica_do_bp_aparece_no_download_e_volta_igual():
    ativo = _ativo(bp_nao_se_aplica=True)
    assert ativo.celula("bp") == "Não se aplica"
    assert p.colunas_mudadas(ativo, ativo.celulas()) == []


def test_nome_de_ativo_que_existe_so_leitura():
    ativo = _ativo()
    p.conferir_so_leitura(ativo, ativo.celulas())
    with pytest.raises(RegraViolada, match="nome não muda"):
        p.conferir_so_leitura(ativo, ativo.celulas() | {"nome": "Outro nome"})


def test_ca406_sem_coluna_camada_e_com_ela_numa_planilha_antiga():
    assert "camada" not in p.POR_CHAVE
    rotulos = [c.rotulo for c in p.COLUNAS]
    antigo = [*rotulos, "Camada (não editar)", "Pergunta que saiu (a2)", "", "Notas"]
    indices = p.indices_do_cabecalho(antigo)
    ignoradas = p.colunas_ignoradas(antigo, indices)
    assert ignoradas == {
        "Camada (não editar)": len(rotulos),
        "Pergunta que saiu (a2)": len(rotulos) + 1,
        "Notas": len(rotulos) + 3,
    }
    so_camada = [""] * len(rotulos) + ["Dados", "", "", ""]
    aviso = p.aviso_das_colunas_ignoradas(p.celulas_da_linha(ignoradas, so_camada))
    assert "Camada (não editar)" in aviso
    com_nota = [""] * len(rotulos) + ["Dados", "", "", "minha nota"]
    aviso = p.aviso_das_colunas_ignoradas(p.celulas_da_linha(ignoradas, com_nota))
    assert aviso == p.COLUNAS_IGNORADAS_SEM_NOME, "coluna desconhecida não tem o nome citado"
    assert p.aviso_das_colunas_ignoradas(p.celulas_da_linha(ignoradas, [""] * 30)) is None


def test_ca406_o_aviso_das_ignoradas_se_junta_ao_aviso_da_linha():
    item = ItemDaPlanilha(2, None, "Novo", p.CRIA, aviso="Primeiro.")
    assert item.com_aviso(None) is item
    assert item.com_aviso("Segundo.").aviso == "Primeiro. Segundo."
    assert ItemDaPlanilha(3, "a", "A", p.SEM_MUDANCA).com_aviso("Só.").aviso == "Só."


def test_ca383_versao_diferente_da_do_portal_e_recusada_com_o_motivo():
    p.conferir_versao(3, {"versao": "3"})
    with pytest.raises(RegraViolada, match="Alterado no portal depois do download"):
        p.conferir_versao(4, {"versao": "3"})
    with pytest.raises(RegraViolada, match="Versão"):
        p.conferir_versao(3, {"versao": ""})


def test_codigo_repetido():
    assert p.codigos_repetidos(["a", "b", "a", "c", "a"]) == {"a"}


# -- traduzir as células (CA-383) ----------------------------------------------------------------


def test_cada_celula_vira_o_campo_da_ficha():
    celulas = {
        "descricao": "Novo texto",
        "situacao": "Em implantação",
        "criticidade": "média",
        "tolerancia": "Até 1 dia",
        "cmdb_codigo": "CI9",
        "acesso": "outro canal",
        "torre": "Infra",
        "n2": "Redes",
        "lider": "Ana Líder",
        "bp": "BP Comercial",
        "owner": "olga@exemplo.invalid",
        "tecnico": "tec@exemplo.invalid",
        "negocio": "Nara Negócio",
    }
    g = p.gravacao_da_linha(celulas, celulas, _listas(), torre_atual=None)
    assert g.campos == {
        "descricao": "Novo texto",
        "situacao": "implementacao",
        "criticidade": "Média",
        "tolerancia": "Até 1 dia",
        "cmdb_codigo": "CI9",
        "acesso_canal": "outros",
        "torre_id": "infra",
        "n2_id": "infra-redes",
        "lider_da_torre_id": "lid-1",
        "bp_n2_id": "bp-1",
        "owner_id": "id-owner",
        "responsavel_tecnico_id": "id-tec",
        "responsavel_negocio_informado": {"nome": "Nara Negócio", "email": None},
    }
    assert g.marcas == frozenset()
    assert {"criticidade", "torre", "n2", "responsavel_tecnico"} <= g.respondidos


def test_n2_e_lider_sao_os_da_torre_do_ativo_ou_da_nova():
    listas = _listas()
    g = p.gravacao_da_linha(["n2"], {"n2": "Redes"}, listas, torre_atual="infra")
    assert g.campos == {"n2_id": "infra-redes"}
    with pytest.raises(RegraViolada, match="escolha a torre"):
        p.gravacao_da_linha(["n2"], {"n2": "Redes"}, listas, torre_atual=None)
    with pytest.raises(RegraViolada, match="N2 ou BP"):
        p.gravacao_da_linha(
            ["torre", "n2"], {"torre": "Dados", "n2": "Redes"}, listas, torre_atual="infra"
        )


@pytest.mark.parametrize(
    ("chave", "texto", "frase"),
    [
        ("criticidade", "Altíssima", "Criticidade: “Altíssima” não está na lista"),
        ("torre", "Torre que não existe", "Torre:"),
        ("situacao", "Parado", "Situação:"),
        ("acesso", "Telefone", "Acesso ou suporte:"),
        ("owner", "alguem@sem-cadastro.invalid", "Owner: o e-mail"),
        ("tecnico", "alguem@sem-cadastro.invalid", "não está no cadastro de pessoas"),
    ],
)
def test_ca383_valor_fora_da_lista_recusa_a_linha_com_o_motivo(chave, texto, frase):
    with pytest.raises(RegraViolada, match=frase):
        p.gravacao_da_linha([chave], {chave: texto}, _listas(), torre_atual="infra")


def test_nao_sei_marca_o_campo_e_so_vale_onde_a_coluna_aceita():
    g = p.gravacao_da_linha(
        ["tecnico", "bp"], {"tecnico": "Não sei", "bp": "NÃO SEI"}, _listas(), torre_atual=None
    )
    assert g.marcas == {"responsavel_tecnico", "bp"}
    assert g.campos == {}
    for chave in ("descricao", "owner", "situacao", "cmdb_codigo"):
        with pytest.raises(RegraViolada, match="não aceita “Não sei”"):
            p.gravacao_da_linha([chave], {chave: "Não sei"}, _listas(), torre_atual=None)


def test_nao_se_aplica_so_no_bp_e_no_responsavel_de_negocio():
    g = p.gravacao_da_linha(
        ["bp", "negocio"],
        {"bp": "Não se aplica", "negocio": "Não se aplica"},
        _listas(),
        torre_atual=None,
    )
    assert g.campos == {"bp_nao_se_aplica": True, "responsavel_negocio_nao_se_aplica": True}
    with pytest.raises(RegraViolada, match="não aceita “Não se aplica”"):
        p.gravacao_da_linha(["tecnico"], {"tecnico": "Não se aplica"}, _listas(), torre_atual=None)


def test_ca403_owner_segue_a_regra_do_tecnico_pessoa_cadastrada_ou_digitada():
    listas = _listas()
    g = p.gravacao_da_linha(["owner"], {"owner": "OLGA@exemplo.invalid"}, listas, torre_atual=None)
    assert g.campos == {"owner_id": "id-owner"}
    g = p.gravacao_da_linha(["owner"], {"owner": "Qualquer Nome"}, listas, torre_atual=None)
    assert g.campos == {"owner_informado": {"nome": "Qualquer Nome", "email": None}}


def test_responsavel_novo_vai_por_nome_e_email_para_a_ficha_cadastrar():
    g = p.gravacao_da_linha(
        ["tecnico"], {"tecnico": "Novo Nome <novo@exemplo.invalid>"}, _listas(), torre_atual=None
    )
    assert g.campos == {
        "responsavel_tecnico_informado": {"nome": "Novo Nome", "email": "novo@exemplo.invalid"}
    }


# -- linha nova (CA-382) -------------------------------------------------------------------------


def test_ca405_linha_nova_exige_so_nome_e_o_que_faz():
    minima = {"nome": "Sistema Novo", "descricao": "Faz algo útil"}
    p.conferir_linha_nova(minima)
    p.conferir_linha_nova(minima | {"torre": "", "owner": ""})
    with pytest.raises(RegraViolada, match="sem O que faz") as recusa:
        p.conferir_linha_nova({"nome": "Sistema Novo"})
    assert "Camada" not in str(recusa.value)
    with pytest.raises(RegraViolada, match="sem Nome"):
        p.conferir_linha_nova(minima | {"nome": "Não sei"})
    with pytest.raises(RegraViolada, match="ao menos 5"):
        p.conferir_linha_nova(minima | {"descricao": "abc"})
    with pytest.raises(RegraViolada, match="Versão só vale"):
        p.conferir_linha_nova(minima | {"versao": "2"})


def test_ca382_o_corpo_do_ativo_novo_deixa_a_classificacao_a_confirmar():
    g = p.gravacao_da_linha(
        ["torre", "tecnico"], {"torre": "Infra", "tecnico": "Não sei"}, _listas(), torre_atual=None
    )
    corpo = p.corpo_do_ativo_novo("Sistema Novo", g)
    assert corpo["respostas_do_registro"] == {"campo": "ns"}
    assert corpo["modelo_gestao"] == "ns"
    assert corpo["triagem"] == ["nao_sei"] * 4
    assert corpo["situacao"] is None
    assert corpo["campos_nao_sei"] == ["responsavel_tecnico"]
    assert corpo["nome"] == "Sistema Novo" and corpo["torre_id"] == "infra"


def test_ca400_o_fornecedor_do_ativo_novo_vai_nas_respostas_do_registro():
    celulas = {"fornecedor": "Fornecedor X"}
    g = p.gravacao_da_linha(["fornecedor"], celulas, _listas(), torre_atual=None)
    corpo = p.corpo_do_ativo_novo("Sistema Novo", g)
    assert corpo["respostas_do_registro"] == {"campo": "ns", "fornecedor": "Fornecedor X"}
    assert "fornecedor" not in corpo


def test_ca400_varias_escolhas_valem_sem_ordem_caixa_nem_acento():
    ativo = _ativo(funcoes="Faturamento; Cobrança")
    celulas = ativo.celulas() | {"funcoes": "cobranca ;FATURAMENTO"}
    assert p.colunas_mudadas(ativo, celulas) == []
    assert p.colunas_mudadas(ativo, ativo.celulas() | {"funcoes": "Cobrança"}) == ["funcoes"]


# -- as perguntas da ficha (CA-401, CA-402) ------------------------------------------------------


def _colunas_das_perguntas(**ajustes):
    """As colunas de pergunta do catálogo antigo, que tem perguntas ativas fora do modal.

    Args:
        ajustes: o id da pergunta e os campos que mudam nela (destino, restrita_a).
    """
    from tests.apoio_de_perguntas import CATALOGO_ANTES_DA_0042

    # O rótulo do complemento da o2 vem de uma migration, não do perguntas.json.
    ajustes = {"o2": {"rotulo_do_complemento": "Qual empresa terceira?"}} | ajustes
    catalogo = [replace(q, **ajustes.get(q.id, {})) for q in CATALOGO_ANTES_DA_0042]
    return p.colunas_das_perguntas(catalogo)


def test_ca404_so_as_perguntas_do_modal_sem_integracoes_e_o_complemento_ao_lado():
    colunas = _colunas_das_perguntas()
    chaves = [c.chave for c in colunas]
    assert chaves == [
        "pergunta_o2", "complemento_o2", "pergunta_s4", "pergunta_o3", "pergunta_i8",
        "pergunta_i10",
    ]  # fmt: skip
    assert next(c for c in colunas if c.chave == "complemento_o2").nao_sei == "empresa_terceira"


@pytest.mark.parametrize("pid", ["i8", "i10", "s4", "o3"])
def test_ca404_so_a_o2_tem_complemento_mesmo_que_o_catalogo_de_outro(pid):
    colunas = _colunas_das_perguntas(**{pid: {"rotulo_do_complemento": "Complemento do teste"}})
    complementos = [c.chave for c in colunas if c.complemento]
    assert complementos == ["complemento_o2"]


@pytest.mark.parametrize(
    "cabecalho", ["Texto antigo da pergunta (o9)", "Pergunta que saiu (a2)", "Notas minhas"]
)
def test_ca406_o_aviso_nunca_repete_cabecalho_de_pergunta_nem_desconhecido(cabecalho):
    celulas = {"Camada (não editar)": "Dados", cabecalho: "algo"}
    aviso = p.aviso_das_colunas_ignoradas(celulas)
    assert aviso == p.COLUNAS_IGNORADAS_SEM_NOME
    assert cabecalho not in aviso and "Camada" not in aviso


def test_ca404_a_pergunta_do_modal_retirada_no_catalogo_fica_fora():
    chaves = [c.chave for c in _colunas_das_perguntas(i8={"destino": "retirada"})]
    assert "pergunta_i8" not in chaves and "pergunta_o3" in chaves


def test_ca402_a_restrita_so_fica_com_o_papel_de_restrita_a():
    restrita = {"destino": "restrita", "restrita_a": ("superusuario",)}
    colunas = _colunas_das_perguntas(o3=restrita)
    lidas, restritas = p.colunas_que_o_papel_le(colunas, "comum")
    assert "pergunta_o3" in {c.chave for c in restritas}
    assert "pergunta_o3" not in {c.chave for c in lidas}
    celulas = {"pergunta_o3": "2031-07"}
    with pytest.raises(NaoAutorizado) as recusa:
        p.conferir_colunas_restritas(celulas, restritas)
    assert str(recusa.value) == p.COLUNA_QUE_O_PAPEL_NAO_GRAVA
    assert "o3" not in str(recusa.value)
    p.conferir_colunas_restritas({"pergunta_o3": ""}, restritas)  # vazia não recusa
    p.conferir_colunas_restritas(celulas, [c for c in lidas if c.chave != "pergunta_o3"])
    lidas, restritas = p.colunas_que_o_papel_le(colunas, "superusuario")
    assert "pergunta_o3" in {c.chave for c in lidas} and not restritas
    p.conferir_colunas_restritas(celulas, restritas)  # o superusuário grava a o3


def test_ca401_complemento_sem_resposta_pede_a_resposta_antes():
    colunas = _colunas_das_perguntas()
    with pytest.raises(RegraViolada, match="preencha antes"):
        p.gravacao_da_linha(
            ["complemento_o2"],
            {"complemento_o2": "Empresa"},
            _listas(),
            torre_atual=None,
            perguntas=colunas,
        )


# -- o relatório ---------------------------------------------------------------------------------


def test_resumo_traz_as_quatro_acoes_sempre():
    itens = [
        ItemDaPlanilha(2, "a", "A", p.ATUALIZA, ("Torre",)),
        ItemDaPlanilha(3, None, "B", p.CRIA),
        ItemDaPlanilha(4, "c", "C", p.RECUSADA, motivo="x"),
    ]
    assert p.resumo_dos_itens(itens) == {"atualiza": 1, "cria": 1, "sem_mudanca": 0, "recusada": 1}
    assert p.resumo_dos_itens([]) == dict.fromkeys(p.ACOES, 0)


def test_ca383_relatorio_em_csv_diz_o_motivo_e_protege_formula():
    itens = [
        ItemDaPlanilha(2, "erp", "=cmd|' /C calc'!A0", p.RECUSADA, motivo=p.VERSAO_VELHA),
        ItemDaPlanilha(3, "crm", "CRM", p.ATUALIZA, ("Criticidade", "Torre")),
    ]
    texto = p.relatorio_em_csv(itens).decode("utf-8-sig")
    linhas = texto.splitlines()
    assert linhas[0] == "linha;codigo;nome;acao;campos;motivo;aviso"
    assert "Alterado no portal depois do download" in linhas[1]
    assert ";'=cmd" in linhas[1]
    assert linhas[2] == "3;crm;CRM;atualiza;Criticidade, Torre;;"


def test_rotulos_das_colunas_na_ordem_da_planilha():
    assert p.rotulos_das_colunas(["torre", "criticidade"]) == ("Criticidade", "Torre")
