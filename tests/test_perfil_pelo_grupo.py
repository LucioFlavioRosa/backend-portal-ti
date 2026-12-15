"""A regra pura do perfil pelo grupo do Entra. Sem banco."""

import pytest

from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import Perfil
from app.dominio.perfil_pelo_grupo import (
    FRASE_DA_CONTA_NAO_CLASSIFICADA,
    FRASE_DO_PERFIL_PELO_ENTRA,
    GruposDosPerfis,
    OrigemDoPerfil,
    PerfilDoGrupo,
    e_convidado,
    exigir_concessao_manual,
    origem_do_perfil,
    perfil_pelo_grupo,
    pode_editar_perfil,
    segue_o_grupo,
)

GRUPOS = GruposDosPerfis(
    superusuario="G-Super",
    owner="g-owner",
    comum="g-comum",
    dominios_de_parceiros=frozenset({"Parceiro.com.br"}),
    dominios_da_aegea=frozenset({"Aegea.com.br"}),
)


def _perfil(grupos, *, convidado=False, email="pessoa@aegea.com.br", modo=GRUPOS):
    return perfil_pelo_grupo(grupos, convidado=convidado, email=email, modo=modo)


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


# -- quem é convidado: interno só com domínio da casa e sem marca de convidado ----------


@pytest.mark.parametrize(
    ("email", "marca", "esperado"),
    [
        ("pessoa@Aegea.com.br", False, False),
        ("pessoa@aegea.com.br", True, True),  # `acct=1` ou `#EXT#`
        ("pessoa@outra.com", False, True),  # sem as declarações opcionais, o domínio decide
        ("pessoa@x.aegea.com.br", False, True),  # subdomínio não é da casa
        ("sem-arroba", False, True),
    ],
)
def test_interno_so_com_dominio_da_casa_e_sem_marca_de_convidado(email, marca, esperado):
    assert e_convidado(email, marca_de_convidado=marca, modo=GRUPOS) is esperado


def test_sem_dominios_da_aegea_ninguem_e_interno():
    sem_casa = GruposDosPerfis(superusuario="g-super", owner="g-owner", comum="g-comum")
    assert e_convidado("pessoa@aegea.com.br", marca_de_convidado=False, modo=sem_casa)


def test_b2b_sem_classificacao_no_grupo_dos_superusuarios_nao_recebe_o_perfil():
    """Token sem `acct` nem `#EXT#`, de domínio que não é da casa nem parceiro."""
    convidado = e_convidado("ana@outra.com", marca_de_convidado=False, modo=GRUPOS)
    decisao = _perfil(("g-super",), convidado=convidado, email="ana@outra.com")
    assert decisao == PerfilDoGrupo(segue_o_grupo=False, perfil=None)


def test_ca293_convidado_de_dominio_parceiro_segue_o_grupo():
    decisao = _perfil(("g-owner",), convidado=True, email="Ana@PARCEIRO.com.br")
    assert decisao == PerfilDoGrupo(segue_o_grupo=True, perfil=Perfil.OWNER)


def test_ca293_convidado_de_outro_dominio_nao_recebe_perfil_do_grupo():
    decisao = _perfil(("g-super",), convidado=True, email="ana@outra.com")
    assert decisao == PerfilDoGrupo(segue_o_grupo=False, perfil=None)


def test_ca293_sem_dominios_de_parceiros_nenhum_convidado_segue_o_grupo():
    sem_parceiros = GruposDosPerfis(superusuario="g-super", owner="g-owner", comum="g-comum")
    decisao = _perfil(("g-comum",), convidado=True, email="ana@parceiro.com.br", modo=sem_parceiros)
    assert decisao == PerfilDoGrupo(segue_o_grupo=False, perfil=None)


def test_conta_ainda_nao_classificada_nao_recebe_nem_perde_nada():
    assert segue_o_grupo(None, "ana@aegea.com.br", GRUPOS) is None
    assert _perfil(("g-super",), convidado=None) is None


def test_subdominio_nao_conta_como_dominio_parceiro():
    assert not _perfil(("g-comum",), convidado=True, email="ana@x.parceiro.com.br").segue_o_grupo


def test_grupo_nao_configurado_nao_casa_com_nada():
    sem_owner = GruposDosPerfis(
        superusuario="g-super",
        owner=None,
        comum="g-comum",
        dominios_da_aegea=frozenset({"aegea.com.br"}),
    )
    assert _perfil(("",), modo=sem_owner) == PerfilDoGrupo(segue_o_grupo=True, perfil=None)


def test_ids_dos_grupos_configurados_sem_repetir():
    repetido = GruposDosPerfis(superusuario="ABC", owner="g-owner", comum="abc")
    assert repetido.ids() == ("abc", "g-owner")


# -- de onde vem o perfil e quem a tela edita --------------------------------------------


@pytest.mark.parametrize(
    ("modo", "convidado", "email", "concedido_por", "esperado"),
    [
        (GRUPOS, False, "a@aegea.com.br", None, OrigemDoPerfil.GRUPO),
        (GRUPOS, True, "a@parceiro.com.br", None, OrigemDoPerfil.GRUPO),
        (GRUPOS, False, "a@aegea.com.br", "u-1", OrigemDoPerfil.PORTAL),
        (GRUPOS, True, "a@outra.com", None, OrigemDoPerfil.SISTEMA),
        (GRUPOS, None, "a@aegea.com.br", None, OrigemDoPerfil.SISTEMA),
        (None, False, "a@aegea.com.br", None, OrigemDoPerfil.PORTAL),
        (None, False, "a@aegea.com.br", "u-1", OrigemDoPerfil.PORTAL),
    ],
)
def test_a_origem_do_perfil_e_a_real(modo, convidado, email, concedido_por, esperado):
    origem = origem_do_perfil(
        modo=modo, convidado=convidado, email=email, concedido_por=concedido_por
    )
    assert origem is esperado


@pytest.mark.parametrize(
    ("modo", "convidado", "email", "esperado"),
    [
        (None, False, "a@aegea.com.br", True),
        (GRUPOS, True, "a@outra.com", True),
        (GRUPOS, True, "a@parceiro.com.br", False),
        (GRUPOS, False, "a@aegea.com.br", False),
        (GRUPOS, False, "a@outra.com", True),  # marca falsa, mas o domínio não é da casa
        (GRUPOS, None, "a@outra.com", False),
    ],
)
def test_quem_a_tela_edita_e_a_mesma_regra_do_put(modo, convidado, email, esperado):
    assert pode_editar_perfil(modo=modo, convidado=convidado, email=email) is esperado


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


def test_ca293_convidado_de_outro_dominio_recebe_perfil_com_prazo():
    _manual()
    _manual(modo=GruposDosPerfis(None, None, None))


def test_ca292_conta_interna_e_conflito_mesmo_pedindo_externo():
    with pytest.raises(Conflito) as erro:
        _manual(conta_convidada=False, email="pessoa@aegea.com.br")
    assert str(erro.value) == FRASE_DO_PERFIL_PELO_ENTRA


def test_conta_nao_classificada_e_conflito_com_a_frase_do_primeiro_login():
    with pytest.raises(Conflito) as erro:
        _manual(conta_convidada=None)
    assert str(erro.value) == FRASE_DA_CONTA_NAO_CLASSIFICADA
    assert FRASE_DA_CONTA_NAO_CLASSIFICADA == (
        "A pessoa precisa entrar uma vez para o portal saber se é convidada."
    )


def test_ca293_convidado_de_dominio_parceiro_e_conflito():
    with pytest.raises(Conflito):
        _manual(email="ana@parceiro.com.br")


def test_a_tela_nao_desliga_o_externo_que_veio_do_token():
    with pytest.raises(RegraViolada, match="login do Entra"):
        _manual(externo_pedido=False)


def test_ca293_revogar_o_acesso_dado_pela_tela_vale():
    _manual(papel_pedido=None, externo_pedido=False)
    with pytest.raises(Conflito):
        _manual(
            papel_pedido=None, externo_pedido=False, conta_convidada=False, email="a@aegea.com.br"
        )


def test_externo_pela_tela_nao_vira_superusuario():
    with pytest.raises(RegraViolada, match="Superusuário"):
        _manual(papel_administra=True)
