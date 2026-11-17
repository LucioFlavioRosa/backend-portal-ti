"""Leitura para quem chega (README de refinamento de campos, PR 7, item 3)."""

# ruff: noqa: F401, F811

from app.banco.tabelas_acesso import Papel, Usuario
from app.casos_de_uso.provisionar_usuario import pre_cadastrar, provisionar
from app.seguranca.oidc import grupos_e_externo
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, sessao


def _novo(sessao, **kw):
    s = apoio.sufixo()
    return provisionar(
        sessao,
        entra_object_id=f"oid-{s}",
        email=f"p.{s}@exemplo.invalid",
        nome=f"Pessoa {s}",
        **kw,
    )


def _papel(sessao, u) -> str | None:
    registro = sessao.get(Usuario, u.id)
    return sessao.get(Papel, registro.papel_id).codigo if registro.papel_id else None


def test_membro_do_grupo_e_interno_entra_com_leitura_em_todas_as_torres(sessao):
    u = _novo(sessao, membro_do_grupo=True, externo=False)
    assert _papel(sessao, u) == "leitura"
    assert sessao.get(Usuario, u.id).acesso_irrestrito is True


def test_convidado_externo_nasce_sem_papel(sessao):
    assert _papel(sessao, _novo(sessao, membro_do_grupo=True, externo=True)) is None


def test_quem_nao_e_do_grupo_nasce_sem_papel(sessao):
    assert _papel(sessao, _novo(sessao, membro_do_grupo=False, externo=False)) is None


def test_pre_cadastrado_sem_papel_recebe_leitura_no_primeiro_login(sessao):
    s = apoio.sufixo()
    oid, email = f"oid-{s}", f"p.{s}@exemplo.invalid"
    pre_cadastrar(sessao, entra_object_id=oid, email=email, nome=f"Pessoa {s}")
    u = provisionar(
        sessao, entra_object_id=oid, email=email, nome=f"Pessoa {s}", membro_do_grupo=True
    )
    assert _papel(sessao, u) == "leitura"


def test_papel_ja_concedido_nao_e_trocado(sessao):
    u = _novo(sessao, membro_do_grupo=False)
    registro = sessao.get(Usuario, u.id)
    registro.papel_id = sessao.query(Papel).filter_by(codigo="arquitetura").one().id
    sessao.flush()
    u = provisionar(
        sessao,
        entra_object_id=registro.entra_object_id,
        email=registro.email,
        nome=registro.nome,
        membro_do_grupo=True,
    )
    assert _papel(sessao, u) == "arquitetura"


def test_conta_desativada_nao_ganha_leitura(sessao):
    u = _novo(sessao, membro_do_grupo=False)
    registro = sessao.get(Usuario, u.id)
    registro.ativo = False
    sessao.flush()
    provisionar(
        sessao,
        entra_object_id=registro.entra_object_id,
        email=registro.email,
        nome=registro.nome,
        membro_do_grupo=True,
    )
    assert registro.papel_id is None


def test_as_claims_dizem_o_grupo_e_se_e_convidado():
    assert grupos_e_externo({"groups": ["g1", "g2"]}) == (("g1", "g2"), False)
    assert grupos_e_externo({"acct": 1}) == ((), True)
    assert grupos_e_externo({"upn": "pessoa_exemplo.com#EXT#@aegea.onmicrosoft.com"}) == ((), True)
    assert grupos_e_externo({}) == ((), False)


def test_quem_teve_o_papel_revogado_nao_ganha_leitura_de_novo(sessao):
    """Revisão do Codex do PR 7: a regra vale para quem nunca teve papel concedido."""
    from datetime import UTC, datetime

    u = _novo(sessao, membro_do_grupo=True, externo=False)
    registro = sessao.get(Usuario, u.id)
    registro.papel_id = None  # revogado por quem administra acessos
    registro.papel_concedido_em = datetime.now(UTC)
    sessao.flush()
    provisionar(
        sessao,
        entra_object_id=registro.entra_object_id,
        email=registro.email,
        nome=registro.nome,
        membro_do_grupo=True,
    )
    assert registro.papel_id is None
