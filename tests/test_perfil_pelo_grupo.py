"""O perfil pelo grupo do Entra: a regra pura, sem banco (CA-290, CA-296)."""

from app.dominio.identidade import Perfil
from app.dominio.perfil_pelo_grupo import GruposDosPerfis, perfil_do_token

GRUPOS = GruposDosPerfis(superusuario="g-super", owner="g-owner", comum="g-comum")


def test_ca290_o_maior_grupo_vence_na_ordem_superusuario_owner_comum():
    assert perfil_do_token(["g-comum", "g-owner", "g-super"], GRUPOS) is Perfil.SUPERUSUARIO
    assert perfil_do_token(["g-comum", "g-owner"], GRUPOS) is Perfil.OWNER
    assert perfil_do_token(["g-comum"], GRUPOS) is Perfil.COMUM


def test_ca290_quem_nao_esta_em_nenhum_dos_tres_grupos_fica_sem_perfil():
    assert perfil_do_token(["outro"], GRUPOS) is None
    assert perfil_do_token([], GRUPOS) is None


def test_ca290_o_identificador_do_grupo_nao_depende_de_caixa_nem_de_espaco():
    assert perfil_do_token(["G-OWNER"], GRUPOS) is Perfil.OWNER
    espacado = GruposDosPerfis(" G-SUPER ", "x", "y")
    assert perfil_do_token(["g-super"], espacado) is Perfil.SUPERUSUARIO


def test_ca290_grupo_nao_configurado_nao_casa_com_nada():
    sem_owner = GruposDosPerfis(superusuario="g-super", owner=None, comum="g-comum")
    assert perfil_do_token(["", "None"], sem_owner) is None
    assert perfil_do_token(["g-owner"], sem_owner) is None
