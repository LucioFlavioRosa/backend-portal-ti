"""O Owner atribuído pelo superusuário (OWN-1): o perfil, a edição, o registro, a troca do
Owner e a sugestão de quem pode virar Owner (CA-278 a CA-282)."""

# ruff: noqa: F811

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text

from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_ativos import Ativo, AtivoEvento, SeloAprovacao, SeloQuebra
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso import provisionar_usuario
from app.dominio.identidade import BANDEIRAS
from app.seguranca.cache_de_autorizacao import limpar_todos
from tests import apoio_de_ativos as apoio
from tests.test_reclassificacao import _cache_limpo, cliente, sessao  # noqa: F401

MIGRATION_0047 = (
    Path(__file__).resolve().parents[1] / "app/banco/migrations/0047_perfil_owner.sql"
).read_text("utf-8")

FORA_DA_LISTA = (
    "Escolha o Owner na lista de usuários com perfil Owner. "
    "Quem não está nela pede o perfil Owner a um superusuário."
)
EM_NOME_PROPRIO = (
    "Quem tem o perfil Owner registra o ativo em seu próprio nome. "
    "Para outro Owner, peça a troca a um superusuário."
)


def _ativo_do_owner(cliente, sessao):
    """Um ativo registrado pelo superusuário cujo Owner é uma conta com o perfil Owner."""
    admin = apoio.entra_com_papel(cliente, sessao)
    dono = apoio.pessoa_owner(sessao)
    ficha = apoio.registrar(cliente, admin, owner_id=str(dono.id))
    return ficha, admin, sessao.get(Usuario, dono.usuario_id)


def _conceder(cliente, csrf, conta: Usuario, papel: str | None):
    return cliente.put(
        f"/api/acessos/{conta.id}",
        json={
            "papel": papel,
            "acesso_irrestrito": True,
            "versao_vista": (
                conta.papel_concedido_em.isoformat() if conta.papel_concedido_em else None
            ),
        },
        headers=csrf,
    )


# -- CA-278: o perfil Owner ---------------------------------------------------------------


def test_ca278_a_0047_cria_o_owner_com_as_bandeiras_certas(sessao):
    owner = sessao.scalars(select(Papel).where(Papel.codigo == "owner")).one()
    ligadas = {b for b in BANDEIRAS if getattr(owner, b)}
    assert (owner.nome, owner.ativo) == ("Owner", True)
    assert ligadas == {"le_inventario", "registra_ativo", "edita_ficha_propria"}


def test_ca278_rodar_a_0047_de_novo_nao_muda_o_perfil_de_ninguem(sessao):
    apoio.usuario_com_papel(sessao, "comum")
    apoio.usuario_com_papel(sessao, "superusuario")
    contar = select(Usuario.papel_id, func.count()).group_by(Usuario.papel_id)
    antes = dict(sessao.execute(contar).tuples().all())
    sessao.execute(text(MIGRATION_0047))
    assert dict(sessao.execute(contar).tuples().all()) == antes
    assert sessao.scalar(select(func.count()).where(Papel.codigo == "owner")) == 1


def test_ca278_o_superusuario_da_e_tira_o_perfil_owner(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    papeis = {p["codigo"] for p in cliente.get("/api/acessos/papeis", headers=csrf).json()}
    assert "owner" in papeis
    conta = apoio.usuario_com_papel(sessao, "comum")

    r = _conceder(cliente, csrf, conta, "owner")

    assert r.status_code == 204, r.text
    sessao.refresh(conta)
    assert conta.papel_id == sessao.scalars(select(Papel.id).where(Papel.codigo == "owner")).one()
    # Quem recebe o perfil passa a estar na lista de Owners, pela pessoa ligada à conta.
    ligada = sessao.scalar(select(Pessoa).where(Pessoa.usuario_id == conta.id))
    owners = cliente.get("/api/pessoas/owners", headers=csrf).json()
    assert {"pessoa_id": str(ligada.id), "nome": conta.nome, "email": conta.email} in owners

    assert _conceder(cliente, csrf, conta, "comum").status_code == 204, r.text
    owners = cliente.get("/api/pessoas/owners", headers=csrf).json()
    assert str(ligada.id) not in {o["pessoa_id"] for o in owners}


def test_ca278_owner_e_comum_nao_dao_o_perfil_owner(cliente, sessao):
    alvo = apoio.usuario_com_papel(sessao, "comum")
    for papel in ("owner", "comum"):
        csrf = apoio.entra_com_papel(cliente, sessao, papel)
        r = _conceder(cliente, csrf, alvo, "owner")
        assert r.status_code == 403, r.text
    sessao.refresh(alvo)
    assert alvo.papel_id == sessao.scalars(select(Papel.id).where(Papel.codigo == "comum")).one()


def test_ca278_eu_do_owner_registra_pela_bandeira(cliente, sessao):
    apoio.entra_com_papel(cliente, sessao, "owner")
    eu = cliente.get("/api/eu").json()
    assert eu["papel"] == {"codigo": "owner", "nome": "Owner"}
    assert eu["bandeiras"]["registra_ativo"] is True
    assert eu["bandeiras"]["edita_ficha_propria"] is True
    assert eu["bandeiras"]["administra_acessos"] is False


# -- CA-279: a edição pelo Owner do ativo ---------------------------------------------------


def test_ca279_o_owner_do_ativo_edita_e_o_de_outro_nao(cliente, sessao):
    ficha, _admin, dono = _ativo_do_owner(cliente, sessao)
    outro = apoio.usuario_com_papel(sessao, "owner")
    corpo = {"versao": ficha["versao"], "familia": "Família do Owner"}

    apoio.entra(cliente, outro)
    vista = cliente.get(f"/api/ativos/{ficha['id']}").json()
    assert vista["permissoes"]["editar_ficha"] is False
    h = apoio.entra(cliente, outro)
    r = cliente.patch(f"/api/ativos/{ficha['id']}/paisagem", json=corpo, headers=h)
    assert r.status_code == 403, r.text

    h = apoio.entra(cliente, dono)
    vista = cliente.get(f"/api/ativos/{ficha['id']}").json()
    assert vista["permissoes"]["editar_ficha"] is True
    assert vista["permissoes"]["definir_responsaveis"] is True
    r = cliente.patch(f"/api/ativos/{ficha['id']}/paisagem", json=corpo, headers=h)
    assert r.status_code == 200, r.text


def test_ca279_quem_perde_o_perfil_perde_a_edicao_e_o_ativo_fica_com_o_owner(cliente, sessao):
    ficha, admin, dono = _ativo_do_owner(cliente, sessao)
    owner_id = ficha["paisagem"]["owner_id"]
    assert _conceder(cliente, admin, dono, "comum").status_code == 204
    limpar_todos()

    h = apoio.entra(cliente, dono)
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "familia": "Outra"},
        headers=h,
    )

    assert r.status_code == 403, r.text
    assert cliente.get(f"/api/ativos/{ficha['id']}").json()["paisagem"]["owner_id"] == owner_id


def test_ca279_ca281_o_owner_troca_tecnico_e_negocio_sem_dar_edicao(cliente, sessao):
    ficha, _admin, dono = _ativo_do_owner(cliente, sessao)
    tecnico = apoio.usuario_com_papel(sessao, "owner")
    negocio = apoio.usuario_com_papel(sessao, "owner")
    p_tecnico = apoio.pessoa(sessao, usuario=tecnico)
    p_negocio = apoio.pessoa(sessao, usuario=negocio)
    h = apoio.entra(cliente, dono)
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={
            "versao": ficha["versao"],
            "responsavel_tecnico_id": str(p_tecnico.id),
            "responsavel_negocio_id": str(p_negocio.id),
        },
        headers=h,
    )
    assert r.status_code == 200, r.text
    paisagem = r.json()["paisagem"]
    assert (paisagem["responsavel_tecnico_id"], paisagem["responsavel_negocio_id"]) == (
        str(p_tecnico.id),
        str(p_negocio.id),
    )

    versao = r.json()["versao"]
    for conta in (tecnico, negocio):
        h = apoio.entra(cliente, conta)
        r = cliente.patch(
            f"/api/ativos/{ficha['id']}/paisagem",
            json={"versao": versao, "familia": "Do responsável"},
            headers=h,
        )
        assert r.status_code == 403, r.text


def test_ca279_quem_perde_o_perfil_perde_outras_escritas_alem_da_paisagem(cliente, sessao):
    ficha, admin, dono = _ativo_do_owner(cliente, sessao)
    h = apoio.entra(cliente, dono)
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/hospedagem",
        json={"versao": ficha["versao"], "hospedagens": ["azure"], "hospedagem_confirmada": True},
        headers=h,
    )
    assert r.status_code == 200, r.text
    admin = apoio.entra_com_papel(cliente, sessao)
    assert _conceder(cliente, admin, dono, "comum").status_code == 204
    limpar_todos()

    h = apoio.entra(cliente, dono)
    atual = cliente.get(f"/api/ativos/{ficha['id']}").json()
    escritas = [
        cliente.put(
            f"/api/ativos/{ficha['id']}/hospedagem",
            json={
                "versao": atual["versao"],
                "hospedagens": ["onprem"],
                "hospedagem_confirmada": True,
            },
            headers=h,
        ),
        cliente.post(
            f"/api/ativos/{ficha['id']}/desativacao", json={"versao": atual["versao"]}, headers=h
        ),
        cliente.post(f"/api/ativos/{ficha['id']}/selo", headers=h),
    ]
    assert [r.status_code for r in escritas] == [403, 403, 403], [r.text for r in escritas]


def test_ca279_pessoa_ja_no_owner_passa_a_editar_ao_receber_o_perfil(cliente, sessao):
    """Decisão de 13/12/2026 (P106): vale na hora, sem "Tornar Owner destes ativos"."""
    admin = apoio.entra_com_papel(cliente, sessao)
    conta = apoio.usuario_com_papel(sessao, "comum")
    ficha = apoio.registrar(cliente, admin)
    x = sessao.get(Ativo, ficha["id"])
    x.owner_id = apoio.pessoa(sessao, usuario=conta).id
    sessao.flush()
    corpo = {"versao": x.versao, "familia": "Do Owner"}

    h = apoio.entra(cliente, conta)
    assert cliente.patch(f"/api/ativos/{x.id}/paisagem", json=corpo, headers=h).status_code == 403

    admin = apoio.entra_com_papel(cliente, sessao)
    assert _conceder(cliente, admin, conta, "owner").status_code == 204
    limpar_todos()
    h = apoio.entra(cliente, conta)
    r = cliente.patch(f"/api/ativos/{x.id}/paisagem", json=corpo, headers=h)
    assert r.status_code == 200, r.text
    assert _eventos_de_owner(sessao, x.id) == []


def test_ca279_a_pessoa_ligada_no_login_pelo_email_edita_onde_ja_e_owner(cliente, sessao):
    admin = apoio.entra_com_papel(cliente, sessao)
    conta = apoio.usuario_com_papel(sessao, "owner")
    sem_ligacao = apoio.pessoa(sessao, email=conta.email.upper())
    ficha = apoio.registrar(cliente, admin)
    sessao.get(Ativo, ficha["id"]).owner_id = sem_ligacao.id
    sessao.flush()

    provisionar_usuario.provisionar(
        sessao, entra_object_id=conta.entra_object_id, email=conta.email, nome=conta.nome
    )

    sessao.refresh(sem_ligacao)
    assert sem_ligacao.usuario_id == conta.id
    apoio.entra(cliente, conta)
    assert cliente.get(f"/api/ativos/{ficha['id']}").json()["permissoes"]["editar_ficha"] is True


def test_ca278_o_login_cadastra_a_pessoa_de_quem_tem_o_perfil_owner(cliente, sessao):
    conta = apoio.usuario_com_papel(sessao, "owner")
    assert sessao.scalar(select(Pessoa).where(Pessoa.email == conta.email)) is None

    provisionar_usuario.provisionar(
        sessao, entra_object_id=conta.entra_object_id, email=conta.email, nome=conta.nome
    )

    nova = sessao.scalar(select(Pessoa).where(Pessoa.usuario_id == conta.id))
    assert (nova.nome, nova.email) == (conta.nome, conta.email)
    apoio.entra(cliente, conta)
    owners = cliente.get("/api/pessoas/owners").json()
    assert {"pessoa_id": str(nova.id), "nome": nova.nome, "email": conta.email} in owners


def test_o_login_nao_cadastra_pessoa_de_quem_nao_pode_ser_owner(sessao):
    conta = apoio.usuario_com_papel(sessao, "comum")
    provisionar_usuario.provisionar(
        sessao, entra_object_id=conta.entra_object_id, email=conta.email, nome=conta.nome
    )
    assert sessao.scalar(select(Pessoa).where(Pessoa.usuario_id == conta.id)) is None


# -- CA-280: o registro ------------------------------------------------------------------


def test_ca280_quem_tem_o_perfil_owner_registra_em_nome_proprio_e_edita(cliente, sessao):
    quem = apoio.usuario_com_papel(sessao, "owner")
    h = apoio.entra(cliente, quem)
    corpo = apoio.corpo_do_registro()
    corpo.pop("owner_id")

    r = cliente.post("/api/ativos", json=corpo, headers=h)

    assert r.status_code == 201, r.text
    ficha = r.json()
    propria = sessao.scalar(select(Pessoa).where(Pessoa.usuario_id == quem.id))
    assert ficha["paisagem"]["owner_id"] == str(propria.id)
    assert ficha["paisagem"]["responsavel_tecnico_id"] is None
    assert ficha["paisagem"]["responsavel_negocio_id"] is None
    assert ficha["permissoes"]["editar_ficha"] is True
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "familia": "Logo depois"},
        headers=h,
    )
    assert r.status_code == 200, r.text


def test_ca280_quem_tem_o_perfil_owner_pode_mandar_o_proprio_owner(cliente, sessao):
    dono = apoio.pessoa_owner(sessao)
    h = apoio.entra(cliente, sessao.get(Usuario, dono.usuario_id))
    r = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(owner_id=str(dono.id)), headers=h
    )
    assert r.status_code == 201, r.text
    assert r.json()["paisagem"]["owner_id"] == str(dono.id)


def test_ca280_quem_tem_o_perfil_owner_nao_registra_para_outro_owner(cliente, sessao):
    h = apoio.entra_com_papel(cliente, sessao, "owner")
    outro = apoio.pessoa_owner(sessao)
    antes = sessao.scalar(select(func.count()).select_from(Ativo))
    r = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(owner_id=str(outro.id)), headers=h
    )
    assert r.status_code == 422, r.text
    assert r.json()["detalhe"] == EM_NOME_PROPRIO
    assert sessao.scalar(select(func.count()).select_from(Ativo)) == antes


def test_ca280_o_superusuario_pode_ser_o_owner_que_escolhe(cliente, sessao):
    su = apoio.usuario_com_papel(sessao, "superusuario")
    p = apoio.pessoa(sessao, usuario=su)
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(owner_id=str(p.id)),
        headers=apoio.entra(cliente, su),
    )
    assert r.status_code == 201, r.text
    assert r.json()["paisagem"]["owner_id"] == str(p.id)


def test_ca280_o_superusuario_escolhe_da_lista_e_sem_owner_e_422(cliente, sessao):
    h = apoio.entra_com_papel(cliente, sessao)
    sem_conta = apoio.pessoa(sessao)
    comum = apoio.pessoa(sessao, usuario=apoio.usuario_com_papel(sessao, "comum"))
    desativada = apoio.usuario_com_papel(sessao, "owner")
    desativada.ativo = False
    de_conta_desativada = apoio.pessoa(sessao, usuario=desativada)
    vencida = apoio.usuario_com_papel(sessao, "owner")
    vencida.acesso_expira_em = date.today() - timedelta(days=1)
    de_conta_vencida = apoio.pessoa(sessao, usuario=vencida)
    antes = sessao.scalar(select(func.count()).select_from(Ativo))

    for fora in (sem_conta, comum, de_conta_desativada, de_conta_vencida):
        r = cliente.post(
            "/api/ativos", json=apoio.corpo_do_registro(owner_id=str(fora.id)), headers=h
        )
        assert r.status_code == 422, r.text
        assert r.json()["detalhe"] == FORA_DA_LISTA
    sem = apoio.corpo_do_registro()
    sem.pop("owner_id")
    r = cliente.post("/api/ativos", json=sem, headers=h)
    assert r.status_code == 422, r.text
    assert "Escolha o owner do ativo." in r.json()["detalhe"]
    assert sessao.scalar(select(func.count()).select_from(Ativo)) == antes


@pytest.mark.parametrize("papel", ["owner", "superusuario"])
def test_ca280_owner_por_nome_no_registro_e_422(cliente, sessao, papel):
    h = apoio.entra_com_papel(cliente, sessao, papel)
    corpo = apoio.corpo_do_registro(
        owner_informado={"nome": "Pessoa Qualquer", "email": "qualquer@exemplo.invalid"}
    )
    if papel == "owner":
        corpo.pop("owner_id")
    r = cliente.post("/api/ativos", json=corpo, headers=h)
    assert r.status_code == 422, r.text
    assert "escolha-o na lista de usuários com perfil Owner" in r.json()["detalhe"]


def test_ca280_comum_tecnico_de_um_ativo_nao_registra_nem_edita(cliente, sessao):
    admin = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, admin)
    h = apoio.entra(cliente, apoio.responsavel(sessao, ficha["id"]))
    r = cliente.post("/api/ativos", json=apoio.corpo_do_registro(), headers=h)
    assert r.status_code == 403, r.text
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "familia": "Do técnico"},
        headers=h,
    )
    assert r.status_code == 403, r.text
    assert "Só o Owner deste ativo" in r.json()["detalhe"]

def test_ca280_comum_nao_ve_a_lista_de_owners_e_anonimo_e_401(cliente, sessao):
    assert cliente.get("/api/pessoas/owners").status_code == 401
    apoio.entra_com_papel(cliente, sessao, "comum")
    assert cliente.get("/api/pessoas/owners").status_code == 403


# -- CA-281: trocar o Owner --------------------------------------------------------------


def test_ca281_so_o_superusuario_troca_o_owner(cliente, sessao):
    ficha, admin, dono = _ativo_do_owner(cliente, sessao)
    novo = apoio.pessoa_owner(sessao)
    corpo = {"versao": ficha["versao"], "owner_id": str(novo.id)}

    h = apoio.entra(cliente, dono)
    r = cliente.patch(f"/api/ativos/{ficha['id']}/paisagem", json=corpo, headers=h)
    assert r.status_code == 403, r.text
    assert "Só um superusuário troca o Owner" in r.json()["detalhe"]
    # Reenviar o mesmo Owner não é troca.
    igual = {"versao": ficha["versao"], "owner_id": ficha["paisagem"]["owner_id"]}
    r = cliente.patch(f"/api/ativos/{ficha['id']}/paisagem", json=igual, headers=h)
    assert r.status_code == 200, r.text

    admin = apoio.entra_com_papel(cliente, sessao)
    corpo["versao"] = r.json()["versao"]
    r = cliente.patch(f"/api/ativos/{ficha['id']}/paisagem", json=corpo, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["owner_id"] == str(novo.id)


def test_ca281_o_owner_novo_precisa_ser_da_lista(cliente, sessao):
    ficha, admin, _dono = _ativo_do_owner(cliente, sessao)
    admin = apoio.entra_com_papel(cliente, sessao)
    fora = apoio.pessoa(sessao, usuario=apoio.usuario_com_papel(sessao, "comum"))
    for owner_id in (str(fora.id), None):
        r = cliente.patch(
            f"/api/ativos/{ficha['id']}/paisagem",
            json={"versao": ficha["versao"], "owner_id": owner_id},
            headers=admin,
        )
        assert r.status_code == 422, r.text
        assert r.json()["detalhe"] == FORA_DA_LISTA


# -- CA-282: quem pode virar Owner -------------------------------------------------------


def _ativo_com_responsaveis(cliente, sessao, admin, *, tecnico=None, negocio=None, owner=None):
    ficha = apoio.registrar(cliente, admin)
    a = sessao.get(Ativo, ficha["id"])
    a.responsavel_tecnico_id = tecnico.id if tecnico else None
    a.responsavel_negocio_id = negocio.id if negocio else None
    if owner is not None:
        a.owner_id = owner.id
    sessao.flush()
    return a


def test_ca282_a_sugestao_lista_quem_responde_e_nao_tem_o_perfil(cliente, sessao):
    admin = apoio.entra_com_papel(cliente, sessao)
    comum = apoio.usuario_com_papel(sessao, "comum")
    p_comum = apoio.pessoa(sessao, usuario=comum)
    so_negocio = apoio.usuario_com_papel(sessao, None)
    p_negocio = apoio.pessoa(sessao, usuario=so_negocio)
    ja_owner = apoio.pessoa_owner(sessao)
    vencida = apoio.usuario_com_papel(sessao, "comum")
    vencida.acesso_expira_em = date.today() - timedelta(days=1)
    p_vencida = apoio.pessoa(sessao, usuario=vencida)
    sem_conta = apoio.pessoa(sessao)
    x = _ativo_com_responsaveis(cliente, sessao, admin, tecnico=p_comum, negocio=ja_owner)
    y = _ativo_com_responsaveis(cliente, sessao, admin, negocio=p_comum, owner=p_comum)
    w = _ativo_com_responsaveis(cliente, sessao, admin, negocio=p_negocio, tecnico=p_vencida)
    z = _ativo_com_responsaveis(cliente, sessao, admin, tecnico=sem_conta)

    r = cliente.get("/api/acessos/sugestoes-de-owner", headers=admin)

    assert r.status_code == 200, r.text
    lista = r.json()
    contas = [s["usuario_id"] for s in lista]
    assert len(contas) == len(set(contas))
    [sugestao] = [s for s in lista if s["usuario_id"] == str(comum.id)]
    assert (sugestao["nome"], sugestao["email"], sugestao["perfil"]) == (
        comum.nome,
        comum.email,
        "comum",
    )
    assert sorted((a["id"], a["como"]) for a in sugestao["ativos"]) == sorted(
        [(str(x.id), "tecnico"), (str(y.id), "owner_sem_perfil")]
    )
    [negocio] = [s for s in lista if s["usuario_id"] == str(so_negocio.id)]
    assert negocio["perfil"] is None
    assert [(a["id"], a["como"]) for a in negocio["ativos"]] == [(str(w.id), "negocio")]
    assert str(ja_owner.usuario_id) not in contas
    assert str(vencida.id) not in contas
    assert str(z.id) not in {a["id"] for s in lista for a in s["ativos"]}


def test_com_o_perfil_pelo_grupo_a_sugestao_traz_o_owner_com_ativos_por_atribuir(
    cliente, sessao
):
    """O grupo deu o perfil Owner; faltam os ativos de que a pessoa responde."""
    from app.configuracao import obter_configuracao
    from main import app
    from tests.test_acesso_http import configuracao_real

    admin = apoio.entra_com_papel(cliente, sessao)
    ja_owner = apoio.pessoa_owner(sessao)
    comum = apoio.usuario_com_papel(sessao, "comum")
    p_comum = apoio.pessoa(sessao, usuario=comum)
    x = _ativo_com_responsaveis(cliente, sessao, admin, tecnico=ja_owner, negocio=p_comum)
    y = _ativo_com_responsaveis(cliente, sessao, admin, negocio=ja_owner, owner=ja_owner)

    def contas():
        r = cliente.get("/api/acessos/sugestoes-de-owner", headers=admin)
        assert r.status_code == 200, r.text
        return {s["usuario_id"]: s for s in r.json()}

    assert str(ja_owner.usuario_id) not in contas()
    app.dependency_overrides[obter_configuracao] = lambda: configuracao_real().model_copy(
        update={"perfis_pelo_entra": True}
    )
    limpar_todos()
    ligado = contas()
    owner = ligado[str(ja_owner.usuario_id)]
    assert owner["perfil"] == "owner"
    assert [(a["id"], a["como"]) for a in owner["ativos"]] == [(str(x.id), "tecnico")]
    assert str(y.id) not in {a["id"] for a in owner["ativos"]}
    assert [(a["id"], a["como"]) for a in ligado[str(comum.id)]["ativos"]] == [
        (str(x.id), "negocio")
    ]

def test_ca282_tornar_owner_destes_ativos_grava_o_owner_e_o_evento(cliente, sessao):
    su = apoio.usuario_com_papel(sessao, "superusuario")
    admin = apoio.entra(cliente, su)
    conta = apoio.usuario_com_papel(sessao, "comum")
    p = apoio.pessoa(sessao, usuario=conta)
    x = _ativo_com_responsaveis(cliente, sessao, admin, tecnico=p)
    versao = x.versao
    rota = f"/api/acessos/{conta.id}/ativos-do-owner"

    r = cliente.put(rota, json={"ativo_ids": [str(x.id)]}, headers=admin)
    assert r.status_code == 422, r.text
    assert "não tem o perfil Owner" in r.json()["detalhe"]

    assert _conceder(cliente, admin, conta, "owner").status_code == 204
    r = cliente.put(rota, json={"ativo_ids": [str(x.id), str(x.id)]}, headers=admin)

    assert r.status_code == 204, r.text
    sessao.refresh(x)
    assert (x.owner_id, x.versao) == (p.id, versao + 1)
    eventos = sessao.scalars(
        select(AtivoEvento).where(
            AtivoEvento.ativo_id == x.id, AtivoEvento.tipo == "owner_atribuido"
        )
    ).all()
    assert [e.por for e in eventos] == [su.id]
    assert str(conta.id) not in {
        s["usuario_id"] for s in cliente.get("/api/acessos/sugestoes-de-owner").json()
    }
    limpar_todos()
    apoio.entra(cliente, conta)
    assert cliente.get(f"/api/ativos/{x.id}").json()["permissoes"]["editar_ficha"] is True


def test_ca282_ativo_que_nao_existe_e_404_e_nada_muda(cliente, sessao):
    admin = apoio.entra_com_papel(cliente, sessao)
    conta = apoio.usuario_com_papel(sessao, "owner")
    p = apoio.pessoa(sessao, usuario=conta)
    x = _ativo_com_responsaveis(cliente, sessao, admin)
    r = cliente.put(
        f"/api/acessos/{conta.id}/ativos-do-owner",
        json={"ativo_ids": [str(x.id), str(uuid4())]},
        headers=admin,
    )
    assert r.status_code == 404, r.text
    sessao.refresh(x)
    assert x.owner_id != p.id


def test_ca282_so_o_superusuario_ve_a_sugestao_e_atribui(cliente, sessao):
    assert cliente.get("/api/acessos/sugestoes-de-owner").status_code == 401
    alvo = apoio.usuario_com_papel(sessao, "owner")
    for papel in ("owner", "comum"):
        h = apoio.entra_com_papel(cliente, sessao, papel)
        assert cliente.get("/api/acessos/sugestoes-de-owner").status_code == 403
        r = cliente.put(
            f"/api/acessos/{alvo.id}/ativos-do-owner",
            json={"ativo_ids": [str(uuid4())]},
            headers=h,
        )
        assert r.status_code == 403, r.text


def _rota(conta):
    return f"/api/acessos/{conta.id}/ativos-do-owner"


def _eventos_de_owner(sessao, ativo_id):
    return sessao.scalars(
        select(AtivoEvento).where(
            AtivoEvento.ativo_id == ativo_id, AtivoEvento.tipo == "owner_atribuido"
        )
    ).all()


@pytest.mark.parametrize("quantos,status", [(0, 422), (500, 404), (501, 422)])
def test_ca282_de_1_a_500_ativos_por_pedido(cliente, sessao, quantos, status):
    admin = apoio.entra_com_papel(cliente, sessao)
    conta = apoio.usuario_com_papel(sessao, "owner")
    corpo = {"ativo_ids": [str(uuid4()) for _ in range(quantos)]}
    r = cliente.put(_rota(conta), json=corpo, headers=admin)
    assert r.status_code == status, r.text


def test_ca282_repetir_o_pedido_nao_grava_de_novo(cliente, sessao):
    admin = apoio.entra_com_papel(cliente, sessao)
    conta = apoio.usuario_com_papel(sessao, "owner")
    x = _ativo_com_responsaveis(cliente, sessao, admin)
    corpo = {"ativo_ids": [str(x.id)]}
    assert cliente.put(_rota(conta), json=corpo, headers=admin).status_code == 204
    sessao.refresh(x)
    versao = x.versao
    assert cliente.put(_rota(conta), json=corpo, headers=admin).status_code == 204
    sessao.refresh(x)
    assert x.versao == versao
    assert len(_eventos_de_owner(sessao, x.id)) == 1


@pytest.mark.parametrize("estado", ["desativada", "vencida"])
def test_ca282_conta_desativada_ou_vencida_nao_vira_owner(cliente, sessao, estado):
    admin = apoio.entra_com_papel(cliente, sessao)
    conta = apoio.usuario_com_papel(sessao, "owner")
    p = apoio.pessoa(sessao, usuario=conta)
    if estado == "desativada":
        conta.ativo = False
    else:
        conta.acesso_expira_em = date.today() - timedelta(days=1)
    sessao.flush()
    x = _ativo_com_responsaveis(cliente, sessao, admin)
    r = cliente.put(_rota(conta), json={"ativo_ids": [str(x.id)]}, headers=admin)
    assert r.status_code == 422, r.text
    assert "não tem o perfil Owner" in r.json()["detalhe"]
    assert str(p.id) not in {o["pessoa_id"] for o in cliente.get("/api/pessoas/owners").json()}


def test_ca282_trocar_um_owner_que_existia_quebra_o_selo_e_grava_o_evento(cliente, sessao):
    admin = apoio.entra_com_papel(cliente, sessao)
    antigo = apoio.pessoa_owner(sessao)
    x = _ativo_com_responsaveis(cliente, sessao, admin, owner=antigo)
    sessao.add(
        SeloAprovacao(
            ativo_id=x.id,
            profundidade=x.profundidade or "basica",
            aprovado_por=antigo.usuario_id,
            papel_do_aprovador="Owner",
            aprovado_em=datetime.now(UTC) - timedelta(days=1),
        )
    )
    sessao.flush()
    conta = apoio.usuario_com_papel(sessao, "owner")

    r = cliente.put(_rota(conta), json={"ativo_ids": [str(x.id)]}, headers=admin)

    assert r.status_code == 204, r.text
    [evento] = _eventos_de_owner(sessao, x.id)
    assert evento.dados["antes"] == str(antigo.id)
    motivos = sessao.scalars(select(SeloQuebra.motivo).where(SeloQuebra.ativo_id == x.id)).all()
    assert "Owner alterado" in motivos
    assert cliente.get(f"/api/ativos/{x.id}").json()["selo"]["estado"] == "verificar"


def test_ca282_anonimo_nao_atribui(cliente, sessao):
    conta = apoio.usuario_com_papel(sessao, "owner")
    cliente.cookies.clear()
    r = cliente.put(_rota(conta), json={"ativo_ids": [str(uuid4())]})
    assert r.status_code == 401, r.text


# -- A pessoa de quem pode ser Owner ------------------------------------------------------


def test_o_superusuario_sem_pessoa_entra_na_lista_ao_entrar(cliente, sessao):
    su = apoio.usuario_com_papel(sessao, "superusuario")
    assert sessao.scalar(select(Pessoa).where(Pessoa.usuario_id == su.id)) is None

    provisionar_usuario.provisionar(
        sessao, entra_object_id=su.entra_object_id, email=su.email, nome=su.nome
    )

    ligada = sessao.scalar(select(Pessoa).where(Pessoa.usuario_id == su.id))
    apoio.entra(cliente, su)
    owners = cliente.get("/api/pessoas/owners").json()
    assert {"pessoa_id": str(ligada.id), "nome": ligada.nome, "email": su.email} in owners


def test_o_login_nao_cai_quando_o_email_e_de_pessoa_de_outra_conta(sessao):
    outra = apoio.usuario_com_papel(sessao, "comum")
    conta = apoio.usuario_com_papel(sessao, "owner")
    apoio.pessoa(sessao, usuario=outra, email=conta.email)

    u = provisionar_usuario.provisionar(
        sessao, entra_object_id=conta.entra_object_id, email=conta.email, nome=conta.nome
    )

    assert u.id == conta.id
    assert sessao.scalar(select(Pessoa).where(Pessoa.usuario_id == conta.id)) is None


def test_ca278_dar_o_perfil_com_email_de_pessoa_de_outra_conta_e_409(cliente, sessao):
    admin = apoio.entra_com_papel(cliente, sessao)
    outra = apoio.usuario_com_papel(sessao, "comum")
    conta = apoio.usuario_com_papel(sessao, "comum")
    apoio.pessoa(sessao, usuario=outra, email=conta.email)
    r = _conceder(cliente, admin, conta, "owner")
    assert r.status_code == 409, r.text
    assert "ligado a outra conta" in r.json()["detalhe"]


def test_ca278_dar_o_perfil_reusa_a_pessoa_do_email_em_outra_caixa(cliente, sessao):
    admin = apoio.entra_com_papel(cliente, sessao)
    conta = apoio.usuario_com_papel(sessao, "comum")
    existente = apoio.pessoa(sessao, email=conta.email.upper())
    assert _conceder(cliente, admin, conta, "owner").status_code == 204
    sessao.refresh(existente)
    assert existente.usuario_id == conta.id
    assert sessao.scalar(select(func.count()).where(Pessoa.usuario_id == conta.id)) == 1
