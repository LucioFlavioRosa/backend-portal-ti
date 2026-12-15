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


def test_d20_rev_nome_sem_email_cria_a_pessoa_e_o_mesmo_nome_a_reaproveita(cliente, sessao, ficha):
    """D20-rev: o responsável digitado só pelo nome entra no cadastro sem e-mail; digitar de
    novo o mesmo nome (sem acento nem caixa) acha essa pessoa, e uma com e-mail não conta."""
    marca = apoio.sufixo()
    com_email = Pessoa(nome=f"Ana Lima {marca}", email=f"ana.{marca}@exemplo.invalid", versao=1)
    sessao.add(com_email)
    sessao.flush()
    plataforma = apoio.entra_com_papel(cliente, sessao)
    nome = f"Fulana Digitada {marca}"
    r = _paisagem(cliente, plataforma, ficha, responsavel_tecnico_informado={"nome": nome})
    assert r.status_code == 200, r.text
    criada = sessao.scalars(select(Pessoa).where(Pessoa.nome == nome)).one()
    assert criada.email is None
    assert criada.criado_por is not None
    assert r.json()["paisagem"]["responsavel_tecnico_id"] == str(criada.id)
    outra = _paisagem(
        cliente, plataforma, r.json(), responsavel_negocio_informado={"nome": nome.upper()}
    )
    assert outra.status_code == 200, outra.text
    assert outra.json()["paisagem"]["responsavel_negocio_id"] == str(criada.id)
    assert _quantas(sessao, nome=nome) == 1
    # Sem acento: "José" e "Jose" são a mesma pessoa.
    acentuada = _paisagem(
        cliente, plataforma, outra.json(), responsavel_tecnico_informado={"nome": f"José {marca}"}
    )
    assert acentuada.status_code == 200, acentuada.text
    sem_acento = _paisagem(
        cliente,
        plataforma,
        acentuada.json(),
        responsavel_negocio_informado={"nome": f"jose {marca}"},
    )
    assert sem_acento.status_code == 200, sem_acento.text
    p = sem_acento.json()["paisagem"]
    assert p["responsavel_tecnico_id"] == p["responsavel_negocio_id"]
    assert p["responsavel_tecnico_id"] != str(criada.id)
    assert _quantas(sessao, nome=f"José {marca}") == 1
    outra = sem_acento
    # O mesmo nome de quem tem e-mail não é a mesma pessoa: cria uma sem e-mail.
    homonima = _paisagem(
        cliente, plataforma, outra.json(), responsavel_tecnico_informado={"nome": com_email.nome}
    )
    assert homonima.status_code == 200, homonima.text
    assert _quantas(sessao, nome=com_email.nome) == 2
    assert homonima.json()["paisagem"]["responsavel_tecnico_id"] != str(com_email.id)


def test_d20_rev_o_mesmo_email_reaproveita_a_pessoa_sem_duplicar(cliente, sessao, ficha):
    plataforma = apoio.entra_com_papel(cliente, sessao)
    s = apoio.sufixo()
    email = f"nova.{s}@exemplo.invalid"
    r = _paisagem(
        cliente,
        plataforma,
        ficha,
        responsavel_tecnico_informado={"nome": f"Nova {s}", "email": email},
    )
    assert r.status_code == 200, r.text
    assert _quantas(sessao, email=email) == 1
    de_novo = _paisagem(
        cliente,
        plataforma,
        r.json(),
        responsavel_negocio_informado={"nome": "Outro Nome", "email": email.upper()},
    )
    assert de_novo.status_code == 200, de_novo.text
    assert _quantas(sessao, email=email) == 1
    p = de_novo.json()["paisagem"]
    assert p["responsavel_negocio_id"] == p["responsavel_tecnico_id"]


def test_o_mesmo_responsavel_novo_nos_dois_campos_cadastra_uma_pessoa(cliente, sessao, ficha):
    plataforma = apoio.entra_com_papel(cliente, sessao)
    s = apoio.sufixo()
    nome, email = f"Mesma Pessoa {s}", f"mesma.{s}@exemplo.invalid"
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


def test_d20_rev_o_owner_tambem_cadastra_a_pessoa_nova_pelo_nome(cliente, sessao, ficha):
    """D20-rev: o responsável digitado vale para todo perfil que edita, não só o superusuário."""
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    dono = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    atual = _paisagem(cliente, plataforma, ficha, owner_id=str(dono.id)).json()

    csrf = apoio.entra(cliente, u)
    nome = f"Nova {apoio.sufixo()}"
    nova = {"nome": nome, "email": f"nova.{apoio.sufixo()}@exemplo.invalid"}
    r = _paisagem(cliente, csrf, atual, responsavel_negocio_informado=nova)
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["responsavel_negocio_nome"] == nome
    assert _quantas(sessao, nome=nome) == 1
    atual = r.json()

    ja = apoio.pessoa(sessao)
    existente = {"nome": ja.nome, "email": ja.email}
    r = _paisagem(cliente, csrf, atual, responsavel_negocio_informado=existente)
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["responsavel_negocio_nome"] == ja.nome


# -- CA-301: o erro de pessoa diz o campo, no técnico e no negócio (C.2) ------------------

import pytest  # noqa: E402

from tests.test_registro_unico import _dono_comum  # noqa: E402


@pytest.mark.parametrize("campo", ["responsavel_tecnico", "responsavel_negocio"])
def test_ca301_pessoa_que_nao_existe_sai_com_o_campo_certo(cliente, sessao, campo):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(**{f"{campo}_id": "00000000-0000-0000-0000-0000000000ff"})
    # O outro campo fica certo: o erro tem de apontar só para este.
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == campo


@pytest.mark.parametrize("campo", ["responsavel_tecnico", "responsavel_negocio"])
@pytest.mark.parametrize("rota", ["/api/registro/faltas", "/api/ativos"])
def test_d20_rev_email_invalido_e_422_com_o_campo_na_pre_checagem_e_no_envio(
    cliente, sessao, campo, rota
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    digitada = {"nome": "Fulano", "email": "sem-arroba"}
    corpo = apoio.corpo_do_registro(**{f"{campo}_informado": digitada})
    antes = _quantas(sessao)
    r = cliente.post(rota, json=corpo, headers=csrf)
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == f"{campo}_informado.email"
    assert _quantas(sessao) == antes


@pytest.mark.parametrize("campo", ["responsavel_tecnico", "responsavel_negocio"])
def test_d20_rev_perfil_owner_registra_com_pessoa_digitada_e_a_pessoa_entra_no_cadastro(
    cliente, sessao, campo
):
    dono = _dono_comum(cliente, sessao)
    s = apoio.sufixo()
    nova = {"nome": f"Digitada {s}", "email": f"digitada.{s}@exemplo.invalid"}
    corpo = apoio.corpo_do_registro(**{f"{campo}_informado": nova})
    corpo["owner_id"] = None
    previa = cliente.post("/api/registro/faltas", json=corpo, headers=dono)
    assert previa.status_code == 200, previa.text
    assert previa.json()["faltas"] == []
    assert _quantas(sessao, email=nova["email"]) == 0
    r = cliente.post("/api/ativos", json=corpo, headers=dono)
    assert r.status_code == 201, r.text
    assert _quantas(sessao, email=nova["email"]) == 1
    criada = sessao.scalars(select(Pessoa).where(Pessoa.email == nova["email"])).one()
    paisagem = r.json()["paisagem"]
    assert paisagem[f"{campo}_id"] == str(criada.id)
    # O Owner segue sendo quem registra, não a pessoa digitada.
    assert paisagem["owner_id"] != str(criada.id)
    assert paisagem["owner_id"] is not None


@pytest.mark.parametrize("campo", ["responsavel_tecnico", "responsavel_negocio"])
def test_d20_rev_pre_checagem_e_envio_concordam_com_nome_sem_email_e_nao_gravam_na_previa(
    cliente, sessao, campo
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    nome = f"Sem Email {apoio.sufixo()}"
    corpo = apoio.corpo_do_registro(**{f"{campo}_informado": {"nome": nome}})
    previa = cliente.post("/api/registro/faltas", json=corpo, headers=csrf)
    assert (previa.status_code, previa.json()["faltas"]) == (200, [])
    assert _quantas(sessao, nome=nome) == 0
    envio = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert envio.status_code == 201, envio.text
    assert _quantas(sessao, nome=nome) == 1
    criada = sessao.scalars(select(Pessoa).where(Pessoa.nome == nome)).one()
    paisagem = envio.json()["paisagem"]
    assert paisagem[f"{campo}_id"] == str(criada.id)
    assert paisagem["owner_id"] == corpo["owner_id"]


def test_d20_rev_owner_e_bp_digitados_continuam_so_da_lista(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    digitada = {"nome": "Fulano de Tal", "email": f"fulano.{apoio.sufixo()}@exemplo.invalid"}
    casos = {
        "owner": {"owner_informado": digitada, "owner_id": None},
        "bp": {"bp_n2_id": "digitado-a-mao", "bp_nao_se_aplica": False},
    }
    for campo, ajuste in casos.items():
        corpo = apoio.corpo_do_registro(**ajuste)
        if campo == "owner":
            assert corpo["owner_id"] is None and "owner_informado" in corpo
        previa = cliente.post("/api/registro/faltas", json=corpo, headers=csrf)
        envio = cliente.post("/api/ativos", json=corpo, headers=csrf)
        assert envio.status_code == 422, (campo, envio.text)
        assert previa.status_code == 200, (campo, previa.text)
        assert previa.json()["faltas"], (campo, previa.text)
        assert previa.json()["faltas"][0]["campo"] == campo, (campo, previa.text)
        assert previa.json()["faltas"][0]["detalhe"] == envio.json()["detalhe"], campo
        assert envio.json()["campo"] == campo, (campo, envio.text)
    assert _quantas(sessao, email=digitada["email"]) == 0
