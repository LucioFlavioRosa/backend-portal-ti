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


def test_conta_de_acesso_vira_pessoa_ligada_e_ganha_a_edicao_da_ficha(cliente, sessao, ficha):
    conta = apoio.usuario_com_papel(sessao, "responsavel", irrestrito=False)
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
    assert _paisagem(cliente, csrf, r.json(), descricao="Editada pelo dono").status_code == 200


def test_email_de_pessoa_ja_cadastrada_usa_o_cadastro(cliente, sessao, ficha):
    conta = apoio.usuario_com_papel(sessao, "responsavel", irrestrito=False)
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


def test_nome_digitado_que_nao_existe_cria_a_pessoa_sem_email(cliente, sessao, ficha):
    plataforma = apoio.entra_com_papel(cliente, sessao)
    nome = f"Fulana Digitada {apoio.sufixo()}"
    r = _paisagem(cliente, plataforma, ficha, responsavel_tecnico_informado={"nome": f"  {nome} "})
    assert r.status_code == 200, r.text
    criada = sessao.scalars(select(Pessoa).where(Pessoa.nome == nome)).one()
    assert criada.email is None and criada.usuario_id is None
    assert r.json()["paisagem"]["responsavel_tecnico_nome"] == nome


def test_nome_digitado_de_quem_ja_existe_usa_o_cadastro_sem_acento_nem_caixa(
    cliente, sessao, ficha
):
    marca = apoio.sufixo()
    existente = Pessoa(nome=f"João Conceição {marca}", versao=1)
    sessao.add(existente)
    sessao.flush()
    plataforma = apoio.entra_com_papel(cliente, sessao)
    informado = {"nome": f"joao conceicao {marca}"}
    r = _paisagem(cliente, plataforma, ficha, responsavel_tecnico_informado=informado)
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["responsavel_tecnico_id"] == str(existente.id)


def test_o_mesmo_nome_novo_nos_dois_campos_cadastra_uma_pessoa(cliente, sessao, ficha):
    plataforma = apoio.entra_com_papel(cliente, sessao)
    nome = f"Mesma Pessoa {apoio.sufixo()}"
    r = _paisagem(
        cliente,
        plataforma,
        ficha,
        responsavel_tecnico_informado={"nome": nome},
        responsavel_negocio_informado={"nome": nome.upper()},
    )
    assert r.status_code == 200, r.text
    p = r.json()["paisagem"]
    assert p["responsavel_tecnico_id"] == p["responsavel_negocio_id"]
    assert _quantas(sessao, nome=nome) == 1


def test_homonimos_pedem_escolher_na_lista(cliente, sessao, ficha):
    marca = apoio.sufixo()
    sessao.add_all([Pessoa(nome=f"Ana Lima {marca}", versao=1) for _ in range(2)])
    sessao.flush()
    plataforma = apoio.entra_com_papel(cliente, sessao)
    informado = {"nome": f"Ana Lima {marca}"}
    r = _paisagem(cliente, plataforma, ficha, responsavel_tecnico_informado=informado)
    assert r.status_code == 422, r.text
    assert "escolha na lista" in r.json()["detalhe"]
    assert _quantas(sessao, nome=f"Ana Lima {marca}") == 2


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


def test_quem_nao_define_responsaveis_nao_cria_pessoa(cliente, sessao, ficha):
    u = apoio.usuario_com_papel(sessao, "responsavel", irrestrito=False)
    dono = apoio.pessoa(sessao, usuario=u)
    plataforma = apoio.entra_com_papel(cliente, sessao)
    atual = _paisagem(cliente, plataforma, ficha, responsavel_tecnico_id=str(dono.id)).json()

    csrf = apoio.entra(cliente, u)
    nome = f"Tentativa {apoio.sufixo()}"
    r = _paisagem(cliente, csrf, atual, responsavel_negocio_informado={"nome": nome})
    assert r.status_code == 403, r.text
    assert _quantas(sessao, nome=nome) == 0
