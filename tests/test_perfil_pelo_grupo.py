"""A regra pura do perfil pelo grupo do Entra (etapa GRP). Sem banco."""

import pytest

from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import Perfil
from app.dominio.perfil_pelo_grupo import (
    FRASE_DO_PERFIL_PELO_ENTRA,
    GruposDosPerfis,
    OrigemDoPerfil,
    PerfilDoGrupo,
    exigir_concessao_manual,
    origem_do_perfil,
    perfil_pelo_grupo,
)

GRUPOS = GruposDosPerfis(
    superusuario="G-Super",
    owner="g-owner",
    comum="g-comum",
    dominios_de_parceiros=frozenset({"Parceiro.com.br"}),
)


def _perfil(grupos, *, externo=False, email="pessoa@aegea.com.br", modo=GRUPOS):
    return perfil_pelo_grupo(grupos, externo=externo, email=email, modo=modo)


@pytest.mark.parametrize(
    ("grupos", "esperado"),
    [
        (("g-comum",), Perfil.COMUM),
        (("g-owner",), Perfil.OWNER),
        (("g-super",), Perfil.SUPERUSUARIO),
        (("g-comum", "g-owner"), Perfil.OWNER),
        (("g-owner", "g-super", "g-comum"), Perfil.SUPERUSUARIO),
        (("outro", "g-comum"), Perfil.COMUM),
    ],
)
def test_ca290_o_maior_perfil_dos_grupos_vence(grupos, esperado):
    assert _perfil(grupos) == PerfilDoGrupo(segue_o_grupo=True, perfil=esperado)


@pytest.mark.parametrize("grupos", [(), ("outro-grupo",)])
def test_ca290_sem_grupo_do_portal_fica_sem_perfil(grupos):
    assert _perfil(grupos) == PerfilDoGrupo(segue_o_grupo=True, perfil=None)


def test_os_ids_dos_grupos_se_comparam_sem_diferenca_de_caixa():
    assert _perfil(("G-OWNER",)).perfil is Perfil.OWNER
    assert _perfil(("g-super",)).perfil is Perfil.SUPERUSUARIO
    assert GRUPOS.ids() == ("g-super", "g-owner", "g-comum")


def test_ca293_externo_de_dominio_parceiro_segue_o_grupo():
    decisao = _perfil(("g-owner",), externo=True, email="Ana@PARCEIRO.com.br")
    assert decisao == PerfilDoGrupo(segue_o_grupo=True, perfil=Perfil.OWNER)


def test_ca293_externo_de_outro_dominio_nao_recebe_perfil_do_grupo():
    """O banco mantém o perfil dado à mão e tira o que veio do grupo."""
    decisao = _perfil(("g-super",), externo=True, email="ana@outra.com")
    assert decisao == PerfilDoGrupo(segue_o_grupo=False, perfil=None)


def test_ca293_sem_dominios_de_parceiros_nenhum_externo_segue_o_grupo():
    sem_parceiros = GruposDosPerfis(superusuario="g-super", owner="g-owner", comum="g-comum")
    decisao = _perfil(("g-comum",), externo=True, email="ana@parceiro.com.br", modo=sem_parceiros)
    assert decisao == PerfilDoGrupo(segue_o_grupo=False, perfil=None)


def test_subdominio_nao_conta_como_dominio_parceiro():
    assert not _perfil(("g-comum",), externo=True, email="ana@x.parceiro.com.br").segue_o_grupo


def test_grupo_nao_configurado_nao_casa_com_nada():
    sem_owner = GruposDosPerfis(superusuario="g-super", owner=None, comum="g-comum")
    assert _perfil(("",), modo=sem_owner) == PerfilDoGrupo(segue_o_grupo=True, perfil=None)


def test_ids_dos_grupos_configurados_sem_repetir_e_os_repetidos():
    assert not GRUPOS.tem_grupo_repetido()
    repetido = GruposDosPerfis(superusuario="ABC", owner="g-owner", comum="abc")
    assert repetido.tem_grupo_repetido()
    assert repetido.ids() == ("abc", "g-owner")


# -- de onde vem o perfil de cada linha da tela -----------------------------------------


@pytest.mark.parametrize(
    ("ligado", "concedido_por", "esperado"),
    [
        (True, None, OrigemDoPerfil.GRUPO),
        (True, "u-1", OrigemDoPerfil.PORTAL),
        (False, None, OrigemDoPerfil.PORTAL),
        (False, "u-1", OrigemDoPerfil.PORTAL),
    ],
)
def test_a_origem_do_perfil_e_a_real(ligado, concedido_por, esperado):
    assert origem_do_perfil(modo_ligado=ligado, concedido_por=concedido_por) is esperado


# -- o que a tela de Acessos ainda concede com o modo ligado ----------------------------


def _manual(**ajustes):
    pedido = {
        "conta_convidada": True,
        "email": "ana@outra.com",
        "papel_pedido": "comum",
        "externo_pedido": True,
        "papel_administra": False,
        "modo": GRUPOS,
    }
    pedido.update(ajustes)
    exigir_concessao_manual(**pedido)


def test_ca293_externo_do_token_de_outro_dominio_recebe_perfil_com_prazo():
    _manual()
    _manual(papel_administra=False, modo=GruposDosPerfis(None, None, None))


def test_ca292_conta_interna_e_conflito_mesmo_pedindo_externo():
    with pytest.raises(Conflito) as erro:
        _manual(conta_convidada=False, email="pessoa@aegea.com.br")
    assert str(erro.value) == FRASE_DO_PERFIL_PELO_ENTRA
    assert FRASE_DO_PERFIL_PELO_ENTRA == (
        "O perfil vem do grupo do Entra: peça a mudança a quem administra o Entra."
    )


def test_ca293_externo_de_dominio_parceiro_e_conflito():
    with pytest.raises(Conflito):
        _manual(email="ana@parceiro.com.br")


def test_a_tela_nao_desliga_o_externo_que_veio_do_token():
    with pytest.raises(RegraViolada, match="login do Entra"):
        _manual(externo_pedido=False)


def test_ca293_revogar_o_acesso_dado_pela_tela_vale():
    _manual(papel_pedido=None, externo_pedido=False)
    with pytest.raises(Conflito):
        _manual(papel_pedido=None, externo_pedido=False, conta_convidada=False)


def test_externo_pela_tela_nao_vira_superusuario():
    with pytest.raises(RegraViolada, match="Superusuário"):
        _manual(papel_administra=True)
