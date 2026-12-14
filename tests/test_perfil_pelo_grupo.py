"""A regra pura do perfil pelo grupo do Entra (etapa GRP). Sem banco."""

import pytest

from app.dominio.erros import Conflito
from app.dominio.identidade import Perfil
from app.dominio.perfil_pelo_grupo import (
    FRASE_DO_PERFIL_PELO_ENTRA,
    NAO_DECIDE,
    GruposDosPerfis,
    PerfilDoGrupo,
    exigir_concessao_pelo_portal,
    perfil_pelo_grupo,
)

GRUPOS = GruposDosPerfis(
    superusuario="g-super",
    owner="g-owner",
    comum="g-comum",
    dominios_de_parceiros=frozenset({"parceiro.com.br"}),
)


def _perfil(grupos, *, externo=False, email="pessoa@aegea.com.br"):
    return perfil_pelo_grupo(grupos, externo=externo, email=email, grupos_dos_perfis=GRUPOS)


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
    assert _perfil(grupos) == PerfilDoGrupo(decide=True, perfil=esperado)


@pytest.mark.parametrize("grupos", [(), ("outro-grupo",)])
def test_ca290_sem_grupo_do_portal_fica_sem_perfil(grupos):
    assert _perfil(grupos) == PerfilDoGrupo(decide=True, perfil=None)


def test_ca293_externo_de_dominio_parceiro_segue_o_grupo():
    decisao = _perfil(("g-owner",), externo=True, email="Ana@Parceiro.COM.br")
    assert decisao == PerfilDoGrupo(decide=True, perfil=Perfil.OWNER)


def test_ca293_externo_de_outro_dominio_nao_e_decidido_pelo_grupo():
    assert _perfil(("g-super",), externo=True, email="ana@outra.com") == NAO_DECIDE


def test_ca293_d1_sem_dominios_de_parceiros_todo_externo_segue_o_fluxo_manual():
    sem_parceiros = GruposDosPerfis(superusuario="g-super", owner="g-owner", comum="g-comum")
    decisao = perfil_pelo_grupo(
        ("g-comum",), externo=True, email="ana@parceiro.com.br", grupos_dos_perfis=sem_parceiros
    )
    assert decisao == NAO_DECIDE


def test_subdominio_nao_conta_como_dominio_parceiro():
    assert _perfil(("g-comum",), externo=True, email="ana@x.parceiro.com.br") == NAO_DECIDE


def test_grupo_nao_configurado_nao_casa_com_nada():
    sem_owner = GruposDosPerfis(superusuario="g-super", owner=None, comum="g-comum")
    assert perfil_pelo_grupo(
        ("",), externo=False, email="a@aegea.com.br", grupos_dos_perfis=sem_owner
    ) == PerfilDoGrupo(decide=True, perfil=None)


def test_ids_dos_grupos_configurados_sem_repetir():
    assert GRUPOS.ids() == ("g-super", "g-owner", "g-comum")
    assert GruposDosPerfis(superusuario="a", owner=None, comum="a").ids() == ("a",)


# -- CA-292 e CA-293: o que a tela de Acessos ainda concede com o modo ligado ---------


def test_ca292_mudar_o_perfil_de_quem_vem_do_grupo_e_conflito():
    with pytest.raises(Conflito) as erro:
        exigir_concessao_pelo_portal(
            email_do_alvo="pessoa@aegea.com.br",
            alvo_externo=False,
            papel_pedido="superusuario",
            externo_pedido=False,
            dominios_de_parceiros=GRUPOS.dominios_de_parceiros,
        )
    assert str(erro.value) == FRASE_DO_PERFIL_PELO_ENTRA
    assert FRASE_DO_PERFIL_PELO_ENTRA == (
        "O perfil vem do grupo do Entra: peça a mudança a quem administra o Entra."
    )


def test_ca292_revogar_quem_vem_do_grupo_tambem_e_conflito():
    with pytest.raises(Conflito):
        exigir_concessao_pelo_portal(
            email_do_alvo="pessoa@aegea.com.br",
            alvo_externo=False,
            papel_pedido=None,
            externo_pedido=False,
            dominios_de_parceiros=frozenset(),
        )


def test_ca293_externo_de_outro_dominio_recebe_perfil_com_prazo_pelo_portal():
    exigir_concessao_pelo_portal(
        email_do_alvo="ana@outra.com",
        alvo_externo=False,
        papel_pedido="comum",
        externo_pedido=True,
        dominios_de_parceiros=GRUPOS.dominios_de_parceiros,
    )


def test_ca293_revogar_o_acesso_externo_dado_pelo_portal_vale():
    exigir_concessao_pelo_portal(
        email_do_alvo="ana@parceiro.com.br",
        alvo_externo=True,
        papel_pedido=None,
        externo_pedido=False,
        dominios_de_parceiros=GRUPOS.dominios_de_parceiros,
    )


def test_ca293_externo_de_dominio_parceiro_nao_recebe_perfil_pelo_portal():
    with pytest.raises(Conflito):
        exigir_concessao_pelo_portal(
            email_do_alvo="ana@parceiro.com.br",
            alvo_externo=False,
            papel_pedido="comum",
            externo_pedido=True,
            dominios_de_parceiros=GRUPOS.dominios_de_parceiros,
        )
