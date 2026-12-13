"""O Owner atribuído pelo superusuário (OWN-1): o perfil, a edição, o registro, a troca do
Owner e a sugestão de quem pode virar Owner (CA-278 a CA-282)."""

# ruff: noqa: F811

from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, select, text

from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_ativos import Ativo, AtivoEvento
from app.banco.tabelas_organizacao import Pessoa
from app.dominio.identidade import BANDEIRAS
from app.seguranca.cache_de_autorizacao import limpar_todos
from tests import apoio_de_ativos as apoio
from tests.test_reclassificacao import _cache_limpo, cliente, sessao  # noqa: F401

MIGRATION_0047 = (
    Path(__file__).resolve().parents[1] / "app/banco/migrations/0047_perfil_owner.sql"
).read_text("utf-8")

FORA_DA_LISTA = "Escolha o Owner entre os usuários com perfil Owner."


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
    p_tecnico = apoio.pessoa(sessao, usuario=tecnico)
    h = apoio.entra(cliente, dono)
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "responsavel_tecnico_id": str(p_tecnico.id)},
        headers=h,
    )
    assert r.status_code == 200, r.text

    h = apoio.entra(cliente, tecnico)
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": r.json()["versao"], "familia": "Do técnico"},
        headers=h,
    )
    assert r.status_code == 403, r.text


# -- CA-280: o registro ------------------------------------------------------------------


def test_ca280_owner_registra_escolhendo_outro_owner_da_lista(cliente, sessao):
    quem = apoio.usuario_com_papel(sessao, "owner")
    h = apoio.entra(cliente, quem)
    escolhido = apoio.pessoa_owner(sessao)

    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(owner_id=str(escolhido.id)),
        headers=h,
    )

    assert r.status_code == 201, r.text
    ficha = r.json()
    assert ficha["paisagem"]["owner_id"] == str(escolhido.id)
    assert ficha["paisagem"]["responsavel_tecnico_id"] is None
    assert ficha["permissoes"]["editar_ficha"] is False
    assert sessao.scalar(select(Pessoa).where(Pessoa.usuario_id == quem.id)) is None


def test_ca280_o_superusuario_pode_ser_o_owner_que_escolhe(cliente, sessao):
    su = apoio.usuario_com_papel(sessao, "superusuario")
    p = apoio.pessoa(sessao, usuario=su)
    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(owner_id=str(p.id)),
        headers=apoio.entra(cliente, su),
    )
    assert r.status_code == 201, r.text


def test_ca280_owner_fora_da_lista_ou_ausente_e_422(cliente, sessao):
    h = apoio.entra_com_papel(cliente, sessao, "owner")
    sem_conta = apoio.pessoa(sessao)
    comum = apoio.pessoa(sessao, usuario=apoio.usuario_com_papel(sessao, "comum"))
    desativada = apoio.usuario_com_papel(sessao, "owner")
    desativada.ativo = False
    de_conta_desativada = apoio.pessoa(sessao, usuario=desativada)
    antes = sessao.scalar(select(func.count()).select_from(Ativo))

    for fora in (sem_conta, comum, de_conta_desativada):
        r = cliente.post(
            "/api/ativos", json=apoio.corpo_do_registro(owner_id=str(fora.id)), headers=h
        )
        assert r.status_code == 422, r.text
        assert r.json()["detalhe"] == FORA_DA_LISTA
    r = cliente.post("/api/ativos", json=apoio.corpo_do_registro(owner_id=None), headers=h)
    assert r.status_code == 422, r.text
    assert sessao.scalar(select(func.count()).select_from(Ativo)) == antes


def test_ca280_owner_por_nome_no_registro_e_422(cliente, sessao):
    h = apoio.entra_com_papel(cliente, sessao, "owner")
    corpo = apoio.corpo_do_registro(
        owner_informado={"nome": "Pessoa Qualquer", "email": "qualquer@exemplo.invalid"}
    )
    corpo.pop("owner_id")
    r = cliente.post("/api/ativos", json=corpo, headers=h)
    assert r.status_code == 422, r.text
    assert "escolha-o na lista de usuários com perfil Owner" in r.json()["detalhe"]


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
    ja_owner = apoio.pessoa_owner(sessao)
    sem_conta = apoio.pessoa(sessao)
    x = _ativo_com_responsaveis(cliente, sessao, admin, tecnico=p_comum, negocio=ja_owner)
    y = _ativo_com_responsaveis(cliente, sessao, admin, negocio=p_comum, owner=p_comum)
    z = _ativo_com_responsaveis(cliente, sessao, admin, tecnico=sem_conta)

    r = cliente.get("/api/acessos/sugestoes-de-owner", headers=admin)

    assert r.status_code == 200, r.text
    por_conta = {s["usuario_id"]: s for s in r.json()}
    sugestao = por_conta[str(comum.id)]
    assert (sugestao["nome"], sugestao["email"], sugestao["perfil"]) == (
        comum.nome,
        comum.email,
        "comum",
    )
    como = {a["id"]: a["como"] for a in sugestao["ativos"]}
    assert como == {str(x.id): "tecnico", str(y.id): "owner_do_registro"}
    assert str(ja_owner.usuario_id) not in por_conta
    assert str(z.id) not in {a["id"] for s in r.json() for a in s["ativos"]}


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
