"""Varreduras brutas: a regra pura do casamento e do uso por fonte, sem banco.

CA-456 (casamento por identificador e por nome parecido) e CA-458 (uso em 90 dias combinado).
Dados sintéticos: nenhum nome, valor ou data vem de varredura real.
"""

from datetime import date
from uuid import uuid4

import pytest

from app.dominio.casamento_da_varredura import (
    SEM_CORRESPONDENCIA,
    ChaveTecnica,
    NomeDeSistema,
    ResultadoDoCasamento,
    casar_por_identificador,
    chave_em_texto,
    chaves_pendentes,
    conferir_nome_de_sistema,
    escolher_o_mais_parecido,
    fontes_dos_tipos,
    ler_chave_em_texto,
    substitui_a_sugestao,
    texto_da_sugestao,
)
from app.dominio.erros import RegraViolada
from app.dominio.leitor_de_varredura import Casamento as CasamentoDaPonta
from app.dominio.leitor_de_varredura import espera_sugestao
from app.dominio.uso import (
    Medicao,
    SituacaoDoUso,
    UsoDaFonte,
    conferir_da_fonte,
    grava_a_coleta,
    medicao_combinada,
    situacao_do_uso,
    vale_a_coleta,
    vale_a_combinada,
)

A, B = uuid4(), uuid4()
SCHEMA = ChaveTecnica("databricks_schema", "Vendas.Bronze_X")
CATALOGO = ChaveTecnica("databricks_catalogo", "vendas")
APP = ChaveTecnica("entra_app_id", "00000000-0000-4000-8000-000000000001")


# -- CA-456: identificador igual casa na hora ----------------------------------------------


def test_ca456_identificador_igual_casa_sem_diferenca_de_grafia():
    indice = {("databricks_schema", "vendas.bronze_x"): frozenset({A})}
    c = casar_por_identificador(indice, [ChaveTecnica("databricks_schema", "  VENDAS.bronze_x ")])
    assert (c.resultado, c.ativo_id, c.recebe_dados) == (ResultadoDoCasamento.CASADA, A, True)


def test_ca456_chaves_de_ativos_diferentes_nao_casam_em_ordem_nenhuma():
    indice = {
        ("databricks_schema", "vendas.bronze_x"): frozenset({A}),
        ("databricks_catalogo", "vendas"): frozenset({B}),
    }
    for chaves in ([SCHEMA, CATALOGO], [CATALOGO, SCHEMA]):
        c = casar_por_identificador(indice, chaves)
        assert c.resultado is ResultadoDoCasamento.COMPARTILHADO and not c.recebe_dados


def test_ca456_chaves_do_mesmo_ativo_casam():
    indice = {
        ("databricks_schema", "vendas.bronze_x"): frozenset({A}),
        ("databricks_catalogo", "vendas"): frozenset({A}),
    }
    assert casar_por_identificador(indice, [CATALOGO, SCHEMA]).ativo_id == A


def test_ca456_o_tipo_vem_sem_espacos_e_em_minusculas():
    indice = {("databricks_schema", "vendas.bronze_x"): frozenset({A})}
    chave = ChaveTecnica(" Databricks_SCHEMA ", "vendas.bronze_x")
    assert chave.tipo == "databricks_schema"
    assert casar_por_identificador(indice, [chave]).ativo_id == A


def test_ca456_identificador_de_varios_ativos_nao_casa_e_conta_compartilhado():
    indice = {("databricks_catalogo", "vendas"): frozenset({A, B})}
    c = casar_por_identificador(indice, [CATALOGO])
    assert c.resultado is ResultadoDoCasamento.COMPARTILHADO
    assert c.ativo_id is None and not c.recebe_dados


def test_ca456_sem_identificador_nao_decide():
    assert casar_por_identificador({}, [SCHEMA, CATALOGO]) is None


# -- CA-456: nome parecido só sugere ---------------------------------------------------------


NOME = NomeDeSistema(texto="Portal de Vendas", sugere=APP)


def test_ca456_o_mais_parecido_recebe_so_a_sugestao():
    c = escolher_o_mais_parecido([(B, 0.41), (A, 0.73)], NOME)
    assert c.resultado is ResultadoDoCasamento.POR_NOME_PARECIDO
    assert (c.ativo_id, c.semelhanca, c.sugestao, c.nome_na_varredura) == (
        A,
        0.73,
        APP,
        "Portal de Vendas",
    )
    assert not c.recebe_dados


def test_ca456_empate_no_primeiro_lugar_so_conta():
    c = escolher_o_mais_parecido([(A, 0.5), (B, 0.5)], NOME)
    assert c.resultado is ResultadoDoCasamento.EMPATE
    assert c.ativo_id is None


def test_ca456_sem_parecido_e_sem_correspondencia():
    assert escolher_o_mais_parecido([], NOME).resultado is ResultadoDoCasamento.SEM_CORRESPONDENCIA


def test_ca456_o_tipo_outro_nao_vira_sugestao():
    with pytest.raises(RegraViolada, match="Outro"):
        conferir_nome_de_sistema(NomeDeSistema("Portal", ChaveTecnica("outro", "x")))
    with pytest.raises(RegraViolada, match="nome"):
        conferir_nome_de_sistema(NomeDeSistema("  ", APP))
    conferir_nome_de_sistema(NOME)


def test_ca456_nome_com_arroba_nao_e_nome_de_sistema():
    with pytest.raises(RegraViolada, match="e-mail"):
        conferir_nome_de_sistema(NomeDeSistema("pessoa.ficticia@exemplo.test", APP))


def test_ca456_a_frase_diz_a_fonte_e_o_que_achou():
    assert texto_da_sugestao("entra_app_id", "Portal de Vendas", "entra") == (
        "A varredura do Entra ID achou o aplicativo “Portal de Vendas”, parecido com este "
        "ativo. É ele?"
    )
    assert texto_da_sugestao("azure_tag_aplicacao", "VND", "azure").startswith(
        "A varredura da Azure achou a tag de aplicação “VND”, parecida"
    )


def test_ca457_o_descarte_guarda_tipo_e_valor_normalizado():
    esperado = "databricks_catalogo:vendas"
    assert chave_em_texto("databricks_catalogo", "  Vendas ") == esperado


def test_a_chave_em_texto_se_le_de_volta_com_o_valor_que_tem_dois_pontos():
    texto = chave_em_texto("entra_app_id", "urn:App:X")
    assert ler_chave_em_texto(texto) == ChaveTecnica("entra_app_id", "urn:app:x")


# -- CA-458: as fontes que cobrem e a regra combinada ----------------------------------------


def test_ca458_a_plataforma_do_identificador_cobre():
    assert fontes_dos_tipos(
        ["databricks_schema", "databricks_catalogo", "entra_app_id", "outro"]
    ) == frozenset({"databricks", "entra"})


QUATRO_NOV, NOVE_DEZ = date(2026, 11, 4), date(2026, 12, 9)


def _f(fonte, ativo, em=QUATRO_NOV, acessos=None):
    return UsoDaFonte(fonte=fonte, com_atividade_90d=ativo, acessos=acessos, coletado_em=em)


def _curta(fonte, ativo, em=QUATRO_NOV):
    return UsoDaFonte(fonte, ativo, 0, em, janela_de_30_dias=True)


@pytest.mark.parametrize(
    ("por_fonte", "cobrem", "esperado"),
    [
        # qualquer fonte com atividade: sim, mesmo que outra diga que não
        ([_f("databricks", True), _f("entra", False)], {"databricks", "entra"}, "sim"),
        # todas as que cobrem sem atividade: não
        ([_f("databricks", False), _f("entra", False)], {"databricks", "entra"}, "nao"),
        # uma das que cobrem ainda sem coleta: sem informação
        ([_f("databricks", False)], {"databricks", "entra"}, "sem_informacao"),
        # nenhuma fonte cobre: sem informação
        ([], set(), "sem_informacao"),
        # coleta de fonte que já não cobre não conta para o "não"
        ([_f("illumio", False)], set(), "sem_informacao"),
        # mas atividade é atividade
        ([_f("illumio", True)], set(), "sim"),
        # 30 dias sem atividade não negam os 90
        ([_curta("azure", False)], {"azure"}, "sem_informacao"),
        ([_curta("azure", True)], {"azure"}, "sim"),
    ],
)
def test_ca458_a_tabela_da_regra(por_fonte, cobrem, esperado):
    assert situacao_do_uso(por_fonte, cobrem) is SituacaoDoUso(esperado)


def test_ca458_a_medicao_combinada_marca_a_origem_e_a_fonte():
    sim = medicao_combinada(
        [_f("databricks", True, QUATRO_NOV), _f("entra", True, NOVE_DEZ)], {"databricks"}
    )
    assert sim == Medicao(None, None, False, NOVE_DEZ, "varredura", "entra", combinada=True)
    nao = medicao_combinada(
        [_f("databricks", False, QUATRO_NOV), _f("entra", False, NOVE_DEZ)],
        {"databricks", "entra"},
    )
    # o "não" vale até a coleta mais velha das que cobrem: só até ali todas concordam
    assert nao == Medicao(None, None, True, QUATRO_NOV, "varredura", "databricks", combinada=True)
    assert medicao_combinada([_f("databricks", False)], {"databricks", "entra"}) is None


def test_ca458_declarada_mais_nova_que_a_coleta_nao_muda():
    declarada = Medicao(10, 5, False, NOVE_DEZ, "declarada")
    da_coleta = Medicao(None, None, True, QUATRO_NOV, "varredura", "entra")
    assert not vale_a_combinada(declarada, da_coleta)
    assert vale_a_combinada(Medicao(10, 5, False, QUATRO_NOV, "declarada"), da_coleta) is False
    assert vale_a_combinada(
        Medicao(10, 5, False, date(2026, 11, 1), "declarada"), da_coleta
    )
    # a do CSV do conciliador cede à combinação da mesma data ou mais nova
    do_csv = Medicao(30, 0, False, QUATRO_NOV, "varredura", "entra")
    assert vale_a_combinada(do_csv, da_coleta)
    assert not vale_a_combinada(Medicao(30, 0, False, NOVE_DEZ, "varredura", "entra"), da_coleta)
    assert vale_a_combinada(None, da_coleta)


def test_ca458_a_declarada_entre_as_coletas_nao_cede_ao_nao():
    """A Entra nega em 9/12, a pessoa declara uso em 1/12, a Azure nega em 4/11: fica a pessoa."""
    declarada = Medicao(None, None, False, date(2026, 12, 1), "declarada")
    nao = medicao_combinada(
        [_f("entra", False, NOVE_DEZ), _f("azure", False, QUATRO_NOV)], {"entra", "azure"}
    )
    assert not vale_a_combinada(declarada, nao)


def test_ca458_a_combinacao_corrige_o_que_ela_mesma_gravou():
    mais_velha = Medicao(None, None, False, QUATRO_NOV, "varredura", "illumio", combinada=True)
    gravada = Medicao(None, None, True, NOVE_DEZ, "varredura", "entra", combinada=True)
    assert vale_a_combinada(gravada, mais_velha)
    # a do CSV sem contagens não é confundida com a da combinação
    sem_contagens = Medicao(None, None, True, NOVE_DEZ, "varredura", "entra")
    assert not vale_a_combinada(sem_contagens, mais_velha)
    declarada = Medicao(1, 1, False, NOVE_DEZ, "declarada")
    assert not vale_a_combinada(declarada, mais_velha)


def test_ca456_a_sugestao_so_muda_com_coleta_mais_nova():
    nome = "nome_parecido"
    assert substitui_a_sugestao(QUATRO_NOV, NOVE_DEZ, nome, nome)
    assert not substitui_a_sugestao(NOVE_DEZ, NOVE_DEZ, nome, nome)
    assert not substitui_a_sugestao(NOVE_DEZ, QUATRO_NOV, nome, nome)


def test_ca4_na_mesma_coleta_a_ligacao_entre_fontes_vence_o_nome_parecido():
    ligacao, nome = "ligacao_entre_fontes", "nome_parecido"
    assert substitui_a_sugestao(NOVE_DEZ, NOVE_DEZ, nome, ligacao)
    assert not substitui_a_sugestao(NOVE_DEZ, NOVE_DEZ, ligacao, nome)
    assert not substitui_a_sugestao(NOVE_DEZ, QUATRO_NOV, nome, ligacao)


# -- CA-458: a gravação da coleta da fonte (veio da 1B com o primeiro leitor que a chama) ------


def test_ca458_coleta_mais_nova_da_mesma_fonte_substitui():
    velha, nova = _f("entra", True, QUATRO_NOV), _f("entra", False, NOVE_DEZ)
    assert vale_a_coleta(None, velha)
    assert vale_a_coleta(velha, nova)
    assert not vale_a_coleta(nova, velha)
    assert not vale_a_coleta(nova, nova)
    # a janela não é gravada: a mesma coleta curta de novo é igual à lida do banco
    assert not vale_a_coleta(_f("azure", True, NOVE_DEZ, 0), _curta("azure", True, NOVE_DEZ))


def test_ca458_a_coleta_da_fonte_e_conferida():
    hoje = date(2026, 12, 20)
    with pytest.raises(RegraViolada, match="fonte"):
        conferir_da_fonte(_f("aws", True), hoje)
    with pytest.raises(RegraViolada, match="futuro"):
        conferir_da_fonte(_f("entra", True, date(2026, 12, 21)), hoje)
    with pytest.raises(RegraViolada, match="negativ"):
        conferir_da_fonte(_f("entra", True, acessos=-1), hoje)
    conferir_da_fonte(_f("entra", True, acessos=0), hoje)


def test_ca458_a_janela_de_30_dias_so_grava_com_atividade():
    assert grava_a_coleta(UsoDaFonte("azure", True, 1, NOVE_DEZ, janela_de_30_dias=True))
    assert not grava_a_coleta(UsoDaFonte("azure", False, 0, NOVE_DEZ, janela_de_30_dias=True))
    assert grava_a_coleta(_f("entra", False))


# -- envio único: a ponta pendente (CA-1, CA-5) -----------------------------------------------


def test_ca1_nome_parecido_deixa_a_ponta_pendente_com_todos_os_identificadores():
    c = escolher_o_mais_parecido([(A, 0.8)], NomeDeSistema("Vendas X", CATALOGO))
    assert chaves_pendentes([CATALOGO, SCHEMA], c) == (
        "databricks_catalogo:vendas",
        "databricks_schema:vendas.bronze_x",
    )


def test_ca1_identificador_que_o_grafo_liga_deixa_a_ponta_pendente_sem_nome_parecido():
    assert chaves_pendentes([SCHEMA, CATALOGO], SEM_CORRESPONDENCIA) == (
        "databricks_schema:vendas.bronze_x",
        "databricks_catalogo:vendas",
    )


def test_ca5_casada_compartilhada_ou_sem_tipo_sugerivel_nao_fica_pendente():
    casada = casar_por_identificador({SCHEMA.normalizada: frozenset({A})}, [SCHEMA])
    compartilhada = casar_por_identificador(
        {SCHEMA.normalizada: frozenset({A}), CATALOGO.normalizada: frozenset({B})},
        [SCHEMA, CATALOGO],
    )
    rotulo = ChaveTecnica("illumio_rotulo_app", "app-x")
    assert chaves_pendentes([SCHEMA], casada) == ()
    assert chaves_pendentes([SCHEMA, CATALOGO], compartilhada) == ()
    assert chaves_pendentes([rotulo], SEM_CORRESPONDENCIA) == ()


def test_ca1_achado_espera_a_sugestao_quando_cada_ponta_casou_ou_esta_pendente():
    casada = CasamentoDaPonta(A, "identificador")
    pendente = CasamentoDaPonta(None, "nome_parecido", ("entra_app_id:x",))
    sem_par = CasamentoDaPonta(None, "sem_correspondencia")
    assert espera_sugestao([pendente])
    assert espera_sugestao([casada, pendente])
    assert espera_sugestao([pendente, pendente])
    assert not espera_sugestao([casada])
    assert not espera_sugestao([casada, sem_par])
    assert not espera_sugestao([pendente, sem_par])
