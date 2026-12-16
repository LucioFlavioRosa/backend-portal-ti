"""A regra de quem altera um ativo, sem banco: superusuário, Owner do ativo e comum (CA-279)."""

from datetime import date
from uuid import uuid4

import pytest

from app.dominio.erros import NaoAutorizado
from app.dominio.identidade import BANDEIRAS, Papel, UsuarioAtual
from app.dominio.politica import (
    PENDENCIAS_DE_TODOS,
    PENDENCIAS_PROPRIAS,
    AlvoDaEdicao,
    alcance_das_pendencias,
    e_owner_do_ativo,
    e_superusuario,
    exigir_aprovar_selo,
    owner_sem_quem_edite,
    pode_aprovar_selo,
    pode_editar_ficha,
)

SUPERUSUARIO = Papel(codigo="superusuario", nome="Superusuário", **dict.fromkeys(BANDEIRAS, True))
OWNER = Papel(
    codigo="owner",
    nome="Owner",
    le_inventario=True,
    registra_ativo=True,
    edita_ficha_propria=True,
)
COMUM = Papel(codigo="comum", nome="Comum", le_inventario=True)


def pessoa(papel: Papel | None = COMUM, *, ativa: bool = True) -> UsuarioAtual:
    return UsuarioAtual(
        id=uuid4(), nome="Pessoa", email="p@exemplo.invalid", papel=papel, ativo=ativa
    )


def test_superusuario_altera_qualquer_ativo_mesmo_sem_owner():
    u = pessoa(SUPERUSUARIO)
    assert e_superusuario(u)
    assert pode_editar_ficha(u, AlvoDaEdicao())


def test_ca279_owner_com_perfil_altera_o_ativo_de_que_e_owner():
    u = pessoa(OWNER)
    assert e_owner_do_ativo(u, AlvoDaEdicao(usuario_owner=u.id))
    assert pode_editar_ficha(u, AlvoDaEdicao(usuario_owner=u.id))


def test_ca366_owner_do_ativo_sem_perfil_edita_pela_conta_ligada():
    """O perfil não é pedido: a pessoa do campo Owner edita mesmo com o perfil Comum."""
    u = pessoa(COMUM)
    assert e_owner_do_ativo(u, AlvoDaEdicao(usuario_owner=u.id))
    assert pode_editar_ficha(u, AlvoDaEdicao(usuario_owner=u.id))


def test_ca279_owner_nao_edita_o_ativo_de_outro_owner():
    assert not pode_editar_ficha(pessoa(OWNER), AlvoDaEdicao(usuario_owner=uuid4()))
    assert not pode_editar_ficha(pessoa(OWNER), AlvoDaEdicao(email_owner="outra@exemplo.invalid"))


def test_ca385_pessoa_ligada_a_uma_conta_so_essa_conta_edita_e_o_e_mail_nao_conta():
    """Uma fonte só: com `usuario_owner`, o e-mail igual de outra conta (ou o da própria,
    com a pessoa ligada a outra) não dá a edição, e a ligada edita sem e-mail algum."""
    ligada, outra = pessoa(COMUM), pessoa(COMUM)
    for email in (None, "", "outro@exemplo.invalid", outra.email):
        alvo = AlvoDaEdicao(usuario_owner=ligada.id, email_owner=email)
        assert pode_editar_ficha(ligada, alvo), email
        assert not pode_editar_ficha(outra, alvo), email


def test_ca366_o_e_mail_de_login_e_o_da_pessoa_do_owner_sem_caixa_nem_espaco():
    """A conta que entra depois com o e-mail da pessoa digitada é o Owner, sem conta ligada."""
    u = pessoa(COMUM)
    for email in ("p@exemplo.invalid", "  P@Exemplo.INVALID ", "p@exemplo.invalid\n"):
        assert e_owner_do_ativo(u, AlvoDaEdicao(email_owner=email)), email
    assert pode_editar_ficha(u, AlvoDaEdicao(email_owner="P@EXEMPLO.invalid"))
    assert pode_aprovar_selo(u, AlvoDaEdicao(email_owner="p@exemplo.invalid"))


def test_ca367_so_o_e_mail_inteiro_vale():
    """Parte do e-mail, outro domínio e o nome não dão a edição."""
    u = pessoa(COMUM)
    for email in ("p@exemplo.invalid.br", "xp@exemplo.invalid", "p@outro.invalid", "Pessoa"):
        assert not e_owner_do_ativo(u, AlvoDaEdicao(email_owner=email)), email


def test_ca367_owner_sem_e_mail_nem_conta_so_o_superusuario_edita():
    """Sem e-mail ninguém casa, nem a conta de e-mail vazio; o superusuário edita."""
    alvo = AlvoDaEdicao()
    assert not pode_editar_ficha(pessoa(OWNER), alvo)
    sem_email = UsuarioAtual(id=uuid4(), nome="Pessoa", email="", papel=OWNER)
    assert not pode_editar_ficha(sem_email, AlvoDaEdicao(email_owner=""))
    assert not pode_editar_ficha(sem_email, AlvoDaEdicao(email_owner=None))
    assert pode_editar_ficha(pessoa(SUPERUSUARIO), alvo)


@pytest.mark.parametrize("papel,ativa", [(None, True), (OWNER, False)])
def test_sem_perfil_ou_conta_desativada_nao_e_owner(papel, ativa):
    u = pessoa(papel, ativa=ativa)
    assert not pode_editar_ficha(u, AlvoDaEdicao(usuario_owner=u.id))
    assert not pode_editar_ficha(u, AlvoDaEdicao(email_owner=u.email))


def test_ca368_acesso_vencido_nao_edita_nem_pelo_e_mail():
    u = UsuarioAtual(
        id=uuid4(),
        nome="Pessoa",
        email="p@exemplo.invalid",
        papel=COMUM,
        acesso_expira_em=date(2020, 1, 1),
    )
    assert not pode_editar_ficha(u, AlvoDaEdicao(usuario_owner=u.id))
    assert not pode_editar_ficha(u, AlvoDaEdicao(email_owner=u.email))


@pytest.mark.parametrize(
    "tem_owner,email,usuario_id,esperado",
    [
        (True, None, None, True),
        (True, "  ", None, True),
        (True, "a@exemplo.invalid", None, False),
        (True, None, uuid4(), False),
        (False, None, None, False),
    ],
)
def test_ca369_owner_sem_quem_edite_so_com_owner_sem_email_e_sem_conta(
    tem_owner, email, usuario_id, esperado
):
    assert owner_sem_quem_edite(tem_owner=tem_owner, email=email, usuario_id=usuario_id) is esperado


@pytest.mark.parametrize("papel", [COMUM, OWNER])
def test_ca279_so_o_owner_do_ativo_e_o_superusuario_aprovam_o_selo(papel):
    """Dentro ou fora da TI: o responsável técnico ou de negócio não aprova (só informação)."""
    dono = pessoa(OWNER)
    alvo = AlvoDaEdicao(usuario_owner=dono.id)
    assert pode_aprovar_selo(dono, alvo)
    assert pode_aprovar_selo(pessoa(SUPERUSUARIO), alvo)
    assert not pode_aprovar_selo(pessoa(papel), alvo)
    with pytest.raises(NaoAutorizado, match="Só o Owner deste ativo, ou um superusuário, aprova"):
        exigir_aprovar_selo(pessoa(papel), alvo)


def test_p115_o_alcance_das_pendencias_vem_do_perfil():
    assert alcance_das_pendencias(pessoa(SUPERUSUARIO)) == PENDENCIAS_DE_TODOS
    assert alcance_das_pendencias(pessoa(OWNER)) == PENDENCIAS_PROPRIAS
    assert alcance_das_pendencias(pessoa(COMUM)) is None
    assert alcance_das_pendencias(pessoa(None)) is None
    assert alcance_das_pendencias(pessoa(OWNER, ativa=False)) is None
