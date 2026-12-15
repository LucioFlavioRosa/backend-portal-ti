"""Responsável da ficha informado por nome (e e-mail, quando veio de uma conta de acesso).

O campo da ficha funciona como o da estrutura: sugere pessoas e contas, e aceita um nome
digitado. A ficha guarda o vínculo com o cadastro de pessoas, então o servidor acha ou cria
a pessoa; com o e-mail de uma conta, a pessoa nasce ligada a ela e a permissão passa a valer.
"""

# ruff: noqa: F401, F811

from sqlalchemy import func, select

from app.banco.tabelas_organizacao import Pessoa
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, _paisagem, cliente, ficha, sessao


def _quantas(sessao, **filtro) -> int:
    consulta = select(func.count()).select_from(Pessoa)
    for campo, valor in filtro.items():
        consulta = consulta.where(getattr(Pessoa, campo) == valor)
    return sessao.scalar(consulta)


def test_ca279_conta_informada_vira_pessoa_ligada_mas_o_tecnico_nao_edita(cliente, sessao, ficha):
    conta = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    r = _paisagem(
        cliente,
        plataforma,
        ficha,
        responsavel_tecnico_informado={"nome": conta.nome, "email": conta.email},
    )
    assert r.status_code == 200, r.text
    criada = sessao.scalars(select(Pessoa).where(Pessoa.email == conta.email)).one()
    assert criada.usuario_id == conta.id
    assert r.json()["paisagem"]["responsavel_tecnico_id"] == str(criada.id)

    csrf = apoio.entra(cliente, conta)
    assert _paisagem(cliente, csrf, r.json(), descricao="Editada pelo técnico").status_code == 403


def test_email_de_pessoa_ja_cadastrada_usa_o_cadastro(cliente, sessao, ficha):
    conta = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    existente = apoio.pessoa(sessao, usuario=conta)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    r = _paisagem(
        cliente,
        plataforma,
        ficha,
        responsavel_negocio_informado={"nome": "Outro Nome", "email": conta.email.upper()},
    )
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["responsavel_negocio_id"] == str(existente.id)
    assert _quantas(sessao, email=conta.email) == 1


def test_nome_sem_email_e_recusado_e_nao_cria_pessoa(cliente, sessao, ficha):
    """Refinamento de campos, PR 8 (substitui o nome livre do PR #30): o responsável é uma
    pessoa com e-mail. Vale para nome novo, para quem já existe sem e-mail e para homônimos."""
    marca = apoio.sufixo()
    sessao.add(Pessoa(nome=f"Ana Lima {marca}", versao=1))
    sessao.flush()
    plataforma = apoio.entra_com_papel(cliente, sessao)
    for nome in (f"Fulana Digitada {marca}", f"ana lima {marca}"):
        r = _paisagem(cliente, plataforma, ficha, responsavel_tecnico_informado={"nome": nome})
        assert r.status_code == 422, r.text
        assert "e-mail" in r.json()["detalhe"]
    assert _quantas(sessao, nome=f"Fulana Digitada {marca}") == 0


def test_o_mesmo_responsavel_novo_nos_dois_campos_cadastra_uma_pessoa(cliente, sessao, ficha):
    plataforma = apoio.entra_com_papel(cliente, sessao)
    # D20: a pessoa vem da lista: uma conta do portal ainda sem cadastro de pessoa.
    conta = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    nome, email = conta.nome, conta.email
    r = _paisagem(
        cliente,
        plataforma,
        ficha,
        responsavel_tecnico_informado={"nome": nome, "email": email},
        responsavel_negocio_informado={"nome": nome.upper(), "email": email.upper()},
    )
    assert r.status_code == 200, r.text
    p = r.json()["paisagem"]
    assert p["responsavel_tecnico_id"] == p["responsavel_negocio_id"]
    assert _quantas(sessao, email=email) == 1


def test_id_e_nome_juntos_sao_recusados(cliente, sessao, ficha):
    plataforma = apoio.entra_com_papel(cliente, sessao)
    p = apoio.pessoa(sessao)
    r = _paisagem(
        cliente,
        plataforma,
        ficha,
        responsavel_tecnico_id=str(p.id),
        responsavel_tecnico_informado={"nome": "Outra"},
    )
    assert r.status_code == 422, r.text


def test_quem_nao_e_owner_deste_ativo_nao_cria_pessoa(cliente, sessao, ficha):
    """Owner de outro ativo é recusado antes de a pessoa informada ser cadastrada."""
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    dono = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    outro = apoio.registrar(cliente, plataforma)
    _paisagem(cliente, plataforma, outro, owner_id=str(dono.id))
    atual = cliente.get(f"/api/ativos/{ficha['id']}").json()

    csrf = apoio.entra(cliente, u)
    nome = f"Tentativa {apoio.sufixo()}"
    email = f"tentativa.{apoio.sufixo()}@exemplo.invalid"
    r = _paisagem(
        cliente, csrf, atual, responsavel_negocio_informado={"nome": nome, "email": email}
    )
    assert r.status_code == 403, r.text
    assert _quantas(sessao, nome=nome) == 0


def test_owner_escolhe_pessoa_cadastrada_mas_nao_cadastra_nova(cliente, sessao, ficha):
    """Escolher para o ativo é do owner; cadastrar a pessoa (organização) é do superusuário."""
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    dono = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    atual = _paisagem(cliente, plataforma, ficha, owner_id=str(dono.id)).json()

    csrf = apoio.entra(cliente, u)
    # D20: a pessoa vem da lista: uma conta do portal ainda sem cadastro de pessoa.
    conta = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    nome = conta.nome
    nova = {"nome": nome, "email": conta.email}
    r = _paisagem(cliente, csrf, atual, responsavel_negocio_informado=nova)
    assert r.status_code == 403, r.text
    assert "só um superusuário cadastra pessoa nova" in r.json()["detalhe"]
    assert _quantas(sessao, nome=nome) == 0

    ja = apoio.pessoa(sessao)
    existente = {"nome": ja.nome, "email": ja.email}
    r = _paisagem(cliente, csrf, atual, responsavel_negocio_informado=existente)
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["responsavel_negocio_nome"] == ja.nome


# -- CA-301: o erro de pessoa diz o campo, no técnico e no negócio (C.2) ------------------

import pytest  # noqa: E402

from tests.test_registro_unico import _dono_comum  # noqa: E402


@pytest.mark.parametrize("campo", ["responsavel_tecnico", "responsavel_negocio"])
@pytest.mark.parametrize(
    ("caso", "valor", "status"),
    [
        ("nome-sem-email", {"_informado": {"nome": "Fulano", "email": None}}, 422),
        ("pessoa-nao-cadastrada", {"_id": "00000000-0000-0000-0000-0000000000ff"}, 422),
    ],
)
def test_ca301_erro_de_pessoa_sai_com_o_campo_certo(cliente, sessao, campo, caso, valor, status):
    csrf = apoio.entra_com_papel(cliente, sessao)
    [(sufixo, dado)] = valor.items()
    corpo = apoio.corpo_do_registro(**{f"{campo}{sufixo}": dado})
    # O outro campo fica certo: o erro tem de apontar só para este.
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert r.status_code == status, r.text
    assert r.json()["campo"] == campo


@pytest.mark.parametrize("campo", ["responsavel_tecnico", "responsavel_negocio"])
def test_ca301_403_de_pessoa_nova_sai_com_o_campo_certo(cliente, sessao, campo):
    dono = _dono_comum(cliente, sessao)
    conta = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    nova = {"nome": conta.nome, "email": conta.email}
    corpo = apoio.corpo_do_registro(**{f"{campo}_informado": nova})
    corpo["owner_id"] = None
    r = cliente.post("/api/ativos", json=corpo, headers=dono)
    assert r.status_code == 403, r.text
    assert r.json()["campo"] == campo
