"""A torre dos BPs sem banco: o BP no lugar do N2 e o BP de negócio que vale (CA-350 a CA-352)."""

from dataclasses import replace

from app.dominio.completude import (
    FALTA,
    NAO_SEI_NO_CAMPO,
    OK,
    PaisagemDoAtivo,
    campos_em_falta,
    nome_do_campo,
    situacao_dos_campos,
)
from app.dominio.dados_do_registro import FALTA_BP, FALTA_N2, faltas_do_registro
from app.dominio.torre_dos_bps import TorreDosBps
from tests.test_nao_sei_nos_campos import RESPONDIDO

MARCADA = TorreDosBps(torre_id="bps", itens=frozenset({"bp-a", "bp-b"}))
SEM_MARCA = TorreDosBps()


def _campos(faltas) -> list[str]:
    return [f.campo for f in faltas]


# -- CA-350: o que vale como BP de negócio -----------------------------------------------


def test_ca350_o_bp_de_negocio_vale_so_se_for_item_da_torre_marcada():
    assert MARCADA.bp_que_vale("bp-a") == "bp-a"
    assert MARCADA.bp_que_vale("item-de-outra-torre") is None
    assert MARCADA.bp_que_vale(None) is None


def test_ca350_sem_torre_marcada_nenhum_bp_de_negocio_vale():
    assert SEM_MARCA.bp_que_vale("bp-a") is None
    assert not SEM_MARCA.e_a_torre("bps")
    assert not SEM_MARCA.e_a_torre(None)


def test_ca362_o_bp_de_negocio_vale_tambem_para_ativo_da_torre_dos_bps():
    """CA-362 (era CA-350: o ativo da torre dos BPs não tinha BP de negócio). Agora o valor
    não depende da torre do ativo: `bp_que_vale` nem recebe mais a torre."""
    assert MARCADA.e_a_torre("bps")
    assert MARCADA.bp_que_vale("bp-a") == "bp-a"


# -- CA-351: o BP toma o lugar do N2 no registro -----------------------------------------


def test_ca351_na_torre_dos_bps_falta_o_bp_no_campo_n2_com_texto_de_bp():
    registro = replace(RESPONDIDO, torre_dos_bps=True, n2_id=None)
    [falta] = faltas_do_registro(registro)
    assert falta.campo == "n2"
    assert "BP" in falta.detalhe and "N2" not in falta.detalhe


def test_ca351_na_torre_dos_bps_o_bp_pode_ser_nao_sei_como_o_n2():
    registro = replace(RESPONDIDO, torre_dos_bps=True, n2_id=None, nao_sei=frozenset({"n2"}))
    assert faltas_do_registro(registro) == []


def test_ca362_na_torre_dos_bps_o_bp_de_negocio_e_pedido_como_nas_outras_torres():
    """CA-362 (era CA-351: na torre dos BPs o BP de negócio não era pedido)."""
    sem_bp = replace(RESPONDIDO, torre_dos_bps=True, bp_n2_id=None, bp_nao_se_aplica=False)
    [falta] = faltas_do_registro(sem_bp)
    assert (falta.campo, falta.detalhe) == ("bp", FALTA_BP)
    assert faltas_do_registro(replace(sem_bp, bp_nao_se_aplica=True)) == []
    assert faltas_do_registro(replace(sem_bp, bp_n2_id="bp-a")) == []


def test_ca351_em_outra_torre_continua_o_n2_e_o_bp_de_negocio():
    sem_n2 = replace(RESPONDIDO, n2_id=None)
    [falta] = faltas_do_registro(sem_n2)
    assert (falta.campo, falta.detalhe) == ("n2", FALTA_N2)
    sem_bp = replace(RESPONDIDO, bp_n2_id=None, bp_nao_se_aplica=False)
    [falta] = faltas_do_registro(sem_bp)
    assert (falta.campo, falta.detalhe) == ("bp", FALTA_BP)


# -- CA-352: a completude e a pendência ---------------------------------------------------

_PAISAGEM = PaisagemDoAtivo(
    natureza="produto_mercado", gestao="ti", tem_funcoes=True, torre="t", n2="n2"
)


def test_ca362_na_torre_dos_bps_o_bp_de_negocio_conta_na_completude_como_nas_outras():
    """CA-362 (era CA-352: na torre dos BPs o BP de negócio era "na" e não faltava)."""
    paisagem = replace(_PAISAGEM, torre_dos_bps=True, bp=None, bp_nao_se_aplica=False)
    assert situacao_dos_campos(paisagem)["bp"] == FALTA
    assert "bp" in campos_em_falta(paisagem)
    assert situacao_dos_campos(replace(paisagem, bp="bp-a"))["bp"] == OK
    assert situacao_dos_campos(replace(paisagem, bp_nao_se_aplica=True))["bp"] == OK


def test_ca352_em_outra_torre_o_bp_de_negocio_sem_resposta_e_falta():
    paisagem = replace(_PAISAGEM, bp=None, bp_nao_se_aplica=False)
    assert situacao_dos_campos(paisagem)["bp"] == FALTA
    com_valor = replace(_PAISAGEM, bp="bp-a")
    assert situacao_dos_campos(com_valor)["bp"] == OK


def test_ca362_a_marca_nao_sei_do_bp_de_negocio_vale_tambem_na_torre_dos_bps():
    """CA-362 (era CA-352: a marca "Não sei" do BP de negócio não contava na torre dos BPs)."""
    paisagem = replace(_PAISAGEM, torre_dos_bps=True, nao_sei=frozenset({"bp"}))
    assert situacao_dos_campos(paisagem)["bp"] == NAO_SEI_NO_CAMPO


def test_ca352_o_campo_n2_se_chama_bp_na_torre_dos_bps():
    assert "BP" in nome_do_campo("n2", replace(_PAISAGEM, torre_dos_bps=True))
    assert "N2" in nome_do_campo("n2", _PAISAGEM)
    assert nome_do_campo("familia", _PAISAGEM) == "Família do produto"
