"""O texto do histórico dos dados guardados que entraram (CA-4), sem banco."""

from app.dominio.dados_que_entraram import texto_das_contagens


def test_ca4_a_fonte_e_as_contagens_por_grupo_com_nome_de_gente():
    texto = texto_das_contagens({
        "illumio": {"uso_illumio": 3, "ligacao_illumio": 1},
        "databricks": {"detalhe_databricks": 2, "ligacao_databricks": 2},
    })
    assert texto == "Databricks: 2 detalhes, 2 ligações; Illumio: 1 ligação, 3 registros de uso"


def test_ca4_grupo_sem_nome_conhecido_sai_pelo_codigo_e_zero_nao_aparece():
    assert texto_das_contagens({"entra": {"login_entra": 1, "outro": 0}}) == (
        "Entra ID: 1 registro de login"
    )
    assert texto_das_contagens({"azure": {"novo_grupo": 2}}) == "Azure: 2 novo_grupo"
    assert texto_das_contagens({"azure": {"uso_azure": 0}}) == ""
