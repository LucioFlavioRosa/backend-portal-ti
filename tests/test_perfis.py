"""Perfis superusuário, comum e owner (PERFIS-E-PERMISSOES.md): o primeiro superusuário,
a migration 0039, as perguntas restritas, quem registra, o histórico dos responsáveis e o
relatório da troca dos papéis."""

# ruff: noqa: F811

from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import select, text

from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso.provisionar_usuario import provisionar
from app.casos_de_uso.relatorio_de_perfis import relatorio, resumo_dos_responsaveis
from app.seguranca.cache_de_autorizacao import limpar_todos
from tests import apoio_de_ativos as apoio
from tests.test_reclassificacao import _cache_limpo, cliente, csrf, sessao  # noqa: F401

MIGRATION_0039 = (
    Path(__file__).resolve().parents[1]
    / "app/banco/migrations/0039_perfis_superusuario_comum_owner.sql"
).read_text("utf-8")


def _papel(sessao, codigo: str) -> Papel:
    return sessao.scalars(select(Papel).where(Papel.codigo == codigo)).one()


def _sem_superusuario(sessao) -> None:
    """Desliga, só nesta transação, os superusuários que outro teste tenha deixado."""
    sessao.execute(
        text("update usuario set ativo = false where papel_id = :p"),
        {"p": _papel(sessao, "superusuario").id},
    )


def _entra_pelo_sso(sessao, email: str, **ajustes) -> Usuario:
    atual = provisionar(
        sessao,
        entra_object_id=ajustes.pop("oid", f"oid-{uuid4().hex}"),
        email=email,
        nome=ajustes.pop("nome", "Pessoa do SSO"),
        **ajustes,
    )
    return sessao.get(Usuario, atual.id)


# -- o primeiro superusuário -------------------------------------------------------------


def _gravar_no_banco(sessao, email: str) -> None:
    """O passo do administrador do banco no deploy (DEPLOY.md)."""
    sessao.execute(
        text(
            "insert into superusuario_inicial (email) values (:e) "
            "on conflict (unica) do update set email = excluded.email"
        ),
        {"e": email},
    )


def test_o_email_configurado_vira_superusuario_no_primeiro_login(sessao):
    _sem_superusuario(sessao)
    email = f"Primeira.{uuid4().hex[:6]}@Exemplo.Invalid"
    _gravar_no_banco(sessao, email.upper())
    u = _entra_pelo_sso(sessao, email, superusuario_inicial_email=f"  {email.lower()} ")
    assert u.papel_id == _papel(sessao, "superusuario").id
    assert u.papel_concedido_em is not None


def test_outro_email_nao_vira_superusuario(sessao):
    _sem_superusuario(sessao)
    _gravar_no_banco(sessao, "x@y.z")
    u = _entra_pelo_sso(
        sessao, f"outra.{uuid4().hex[:6]}@exemplo.invalid", superusuario_inicial_email="x@y.z"
    )
    assert u.papel_id is None


def test_com_um_superusuario_a_configuracao_nao_promove_de_novo(sessao):
    """Remover o perfil de uma conta não a faz voltar sozinha no login seguinte."""
    _sem_superusuario(sessao)
    apoio.usuario_com_papel(sessao, "superusuario")
    email = f"removida.{uuid4().hex[:6]}@exemplo.invalid"
    _gravar_no_banco(sessao, email)
    u = _entra_pelo_sso(sessao, email, superusuario_inicial_email=email)
    assert u.papel_id is None


def test_sem_nenhum_superusuario_a_configuracao_recupera_o_acesso(sessao):
    """Se todos os superusuários se perderem, reconfigurar o e-mail e entrar recupera."""
    _sem_superusuario(sessao)
    email = f"recupera.{uuid4().hex[:6]}@exemplo.invalid"
    oid = f"oid-{uuid4().hex}"
    u = _entra_pelo_sso(sessao, email, oid=oid)
    assert u.papel_id is None
    _gravar_no_banco(sessao, email)
    u = _entra_pelo_sso(sessao, email, oid=oid, superusuario_inicial_email=email)
    assert u.papel_id == _papel(sessao, "superusuario").id


def test_conta_desativada_nao_vira_superusuario(sessao):
    _sem_superusuario(sessao)
    email = f"desativada.{uuid4().hex[:6]}@exemplo.invalid"
    oid = f"oid-{uuid4().hex}"
    u = _entra_pelo_sso(sessao, email, oid=oid)
    u.ativo = False
    sessao.flush()
    _gravar_no_banco(sessao, email)
    u = _entra_pelo_sso(sessao, email, oid=oid, superusuario_inicial_email=email)
    assert u.papel_id is None


def test_sem_o_email_gravado_no_banco_a_configuracao_nao_promove(sessao):
    """O parâmetro vem da aplicação: sozinho, não promove (credencial vazada do app)."""
    _sem_superusuario(sessao)
    sessao.execute(text("delete from superusuario_inicial"))
    email = f"sem.banco.{uuid4().hex[:6]}@exemplo.invalid"
    oid = f"oid-{uuid4().hex}"
    u = _entra_pelo_sso(sessao, email, oid=oid, superusuario_inicial_email=email)
    assert u.papel_id is None
    _gravar_no_banco(sessao, f"outro.{email}")
    u = _entra_pelo_sso(sessao, email, oid=oid, superusuario_inicial_email=email)
    assert u.papel_id is None


def test_a_aplicacao_nao_le_nem_grava_o_email_do_banco(sessao):
    for direito in ("SELECT", "INSERT", "UPDATE", "DELETE"):
        assert not sessao.scalar(
            text("select has_table_privilege('painel_app', 'superusuario_inicial', :d)"),
            {"d": direito},
        )


def test_membro_do_grupo_entra_como_comum(sessao):
    u = _entra_pelo_sso(sessao, f"grupo.{uuid4().hex[:6]}@exemplo.invalid", membro_do_grupo=True)
    assert u.papel_id == _papel(sessao, "comum").id


def test_convidado_externo_continua_sem_acesso(sessao):
    u = _entra_pelo_sso(
        sessao, f"fora.{uuid4().hex[:6]}@exemplo.invalid", membro_do_grupo=True, externo=True
    )
    assert u.papel_id is None


# -- concessão e proteção --------------------------------------------------------------


def _conceder(sessao, alvo: Usuario, quem: Usuario, papel: str | None) -> None:
    sessao.flush()
    with sessao.begin_nested():
        sessao.execute(
            text(
                "select conceder_acesso(:alvo, :quem, :papel, true, false, null, '{}', "
                "(select papel_concedido_em from usuario where id = :alvo))"
            ),
            {"alvo": alvo.id, "quem": quem.id, "papel": papel},
        )


def test_superusuario_concede_e_remove_e_o_historico_guarda_quem_quando_e_para_quem(sessao):
    a = apoio.usuario_com_papel(sessao, "superusuario")
    b = apoio.usuario_com_papel(sessao, "comum")
    _conceder(sessao, b, a, "superusuario")
    _conceder(sessao, b, a, "comum")
    trilha = sessao.execute(
        text(
            "select concedido_por, valor_anterior, valor_novo, ocorrido_em from usuario_auditoria "
            "where usuario_id = :b and campo = 'papel_id' order by id"
        ),
        {"b": b.id},
    ).all()
    su, comum = str(_papel(sessao, "superusuario").id), str(_papel(sessao, "comum").id)
    assert [(t.concedido_por, t.valor_anterior, t.valor_novo) for t in trilha] == [
        (a.id, comum, su),
        (a.id, su, comum),
    ]
    assert all(t.ocorrido_em for t in trilha)


def test_ninguem_remove_o_proprio_perfil(sessao):
    a = apoio.usuario_com_papel(sessao, "superusuario")
    with pytest.raises(Exception, match="Ninguém altera o próprio acesso"):
        _conceder(sessao, a, a, "comum")


def test_o_ultimo_superusuario_nao_e_removido(sessao):
    """Só um superusuário remove outro, e ninguém remove a si mesmo: o último fica.

    A desativação da conta do último está em `test_desativar_conta.py`.
    """
    _sem_superusuario(sessao)
    a = apoio.usuario_com_papel(sessao, "superusuario")
    b = apoio.usuario_com_papel(sessao, "superusuario")
    _conceder(sessao, b, a, "comum")
    # `a` é o único: o comum `b` não concede, e `a` não se remove.
    with pytest.raises(Exception, match="precisa administrar acessos"):
        _conceder(sessao, a, b, "comum")
    with pytest.raises(Exception, match="Ninguém altera o próprio acesso"):
        _conceder(sessao, a, a, "comum")
    assert sessao.get(Usuario, a.id).papel_id == _papel(sessao, "superusuario").id


# -- a migration 0039 ------------------------------------------------------------------


def _com_papel_antigo(sessao, codigo: str, torres=()) -> Usuario:
    u = apoio.usuario_com_papel(sessao, codigo, irrestrito=not torres)
    for t in torres:
        sessao.execute(
            text(
                "insert into usuario_escopo (usuario_id, dimensao, valor) values (:u, 'torre', :t)"
            ),
            {"u": u.id, "t": t},
        )
    sessao.flush()
    return u


def _migrar(sessao) -> None:
    sessao.execute(text(MIGRATION_0039))
    sessao.expire_all()


def test_a_migration_copia_o_papel_antigo_e_deixa_comum(sessao):
    torre = apoio.torre(sessao)
    gestor = _com_papel_antigo(sessao, "gestor_torre", torres=[torre.id])
    plataforma = _com_papel_antigo(sessao, "plataforma")
    _migrar(sessao)
    comum = _papel(sessao, "comum").id
    assert sessao.get(Usuario, gestor.id).papel_id == comum
    # Ninguém vira superusuário sozinho, nem quem era Plataforma.
    assert sessao.get(Usuario, plataforma.id).papel_id == comum
    copia = sessao.execute(
        text("select papel_codigo, torres from papel_atribuicao_anterior where usuario_id = :u"),
        {"u": gestor.id},
    ).one()
    assert (copia.papel_codigo, copia.torres) == ("gestor_torre", [torre.id])
    # O escopo antigo fica guardado no banco, sem uso.
    assert (
        sessao.scalar(
            text("select count(*) from usuario_escopo where usuario_id = :u"), {"u": gestor.id}
        )
        == 1
    )


def test_a_migration_rodada_de_novo_nao_muda_nada(sessao):
    u = _com_papel_antigo(sessao, "arquitetura")
    _migrar(sessao)
    _migrar(sessao)
    n = sessao.scalar(
        text("select count(*) from papel_atribuicao_anterior where usuario_id = :u"), {"u": u.id}
    )
    assert n == 1
    assert sessao.get(Usuario, u.id).papel_id == _papel(sessao, "comum").id


def test_a_migration_nao_mexe_em_superusuario_nem_em_quem_nao_tem_papel(sessao):
    su = apoio.usuario_com_papel(sessao, "superusuario")
    sem = apoio.usuario_com_papel(sessao, None)
    _migrar(sessao)
    assert sessao.get(Usuario, su.id).papel_id == _papel(sessao, "superusuario").id
    assert sessao.get(Usuario, sem.id).papel_id is None


def test_a_aplicacao_nao_apaga_nem_altera_a_copia(sessao):
    for direito in ("INSERT", "UPDATE", "DELETE"):
        assert not sessao.scalar(
            text("select has_table_privilege('painel_app', 'papel_atribuicao_anterior', :d)"),
            {"d": direito},
        )


# -- a janela do deploy: o banco já migrado, o código antigo ainda no ar --------------

REVERSAO = (
    (Path(__file__).resolve().parents[1] / "scripts/reverter_0039.sql")
    .read_text("utf-8")
    .replace("begin;", "")
    .replace("commit;", "")
)


def test_na_janela_quem_tinha_papel_antigo_le_com_um_papel_ativo(sessao):
    """O código antigo trata papel inativo como nenhum: a Comum ativa mantém a leitura."""
    u = _com_papel_antigo(sessao, "responsavel")
    _migrar(sessao)
    papel = sessao.get(Papel, sessao.get(Usuario, u.id).papel_id)
    assert (papel.codigo, papel.ativo, papel.le_inventario) == ("comum", True, True)


@pytest.mark.papeis_do_banco
def test_na_janela_o_grupo_pelo_codigo_antigo_nao_prende_ninguem_sem_acesso(sessao):
    """A função antiga (0036) não acha a Leitura ativa e não concede nada; a nova, no
    login seguinte, ainda vê a conta como nunca concedida e dá a Comum."""
    _migrar(sessao)
    email = f"janela.{uuid4().hex[:6]}@exemplo.invalid"
    oid = f"oid-{uuid4().hex}"
    u = _entra_pelo_sso(sessao, email, oid=oid)
    sessao.flush()
    with sessao.begin_nested():
        assert not sessao.scalar(
            text("select conceder_leitura_ao_membro_do_grupo(:u)"), {"u": u.id}
        )
    sessao.expire_all()
    assert sessao.get(Usuario, u.id).papel_concedido_em is None
    u = _entra_pelo_sso(sessao, email, oid=oid, membro_do_grupo=True)
    assert u.papel_id == _papel(sessao, "comum").id


def test_a_reversao_devolve_papeis_torres_e_perguntas_restritas(sessao):
    antes = dict(
        sessao.execute(text("select id, restrita_a from pergunta where destino = 'restrita'"))
        .tuples()
        .all()
    )
    torre = apoio.torre(sessao)
    gestor = _com_papel_antigo(sessao, "gestor_torre", torres=[torre.id])
    su = apoio.usuario_com_papel(sessao, "superusuario")
    _migrar(sessao)
    sessao.execute(text(REVERSAO))
    sessao.execute(text(REVERSAO))
    sessao.expire_all()
    assert sessao.get(Usuario, gestor.id).papel_id == _papel(sessao, "gestor_torre").id
    assert _papel(sessao, "gestor_torre").ativo
    assert sessao.get(Usuario, su.id).papel_id == _papel(sessao, "superusuario").id
    depois = dict(
        sessao.execute(text("select id, restrita_a from pergunta where destino = 'restrita'"))
        .tuples()
        .all()
    )
    # A suíte já roda migrada: o "antes" daqui é o da 0039, e a reversão usa a cópia.
    copia = dict(
        sessao.execute(text("select pergunta_id, restrita_a from pergunta_restricao_anterior"))
        .tuples()
        .all()
    )
    assert depois == {k: copia.get(k, v) for k, v in antes.items()}


def test_a_reversao_preserva_o_acesso_mudado_depois_da_migration(sessao):
    """Quem foi rebaixado ou promovido depois da 0039 não volta ao papel antigo."""
    admin = apoio.usuario_com_papel(sessao, "superusuario")
    rebaixado = _com_papel_antigo(sessao, "plataforma")
    promovido = _com_papel_antigo(sessao, "responsavel")
    intacto = _com_papel_antigo(sessao, "arquitetura")
    _migrar(sessao)
    # Uma concessão nova (mesmo para Comum) muda o carimbo: é decisão posterior.
    _conceder(sessao, sessao.get(Usuario, rebaixado.id), admin, "comum")
    _conceder(sessao, sessao.get(Usuario, promovido.id), admin, "superusuario")
    sessao.execute(text(REVERSAO))
    sessao.expire_all()
    assert sessao.get(Usuario, rebaixado.id).papel_id == _papel(sessao, "comum").id
    assert sessao.get(Usuario, promovido.id).papel_id == _papel(sessao, "superusuario").id
    assert sessao.get(Usuario, intacto.id).papel_id == _papel(sessao, "arquitetura").id


def test_a_reversao_reativa_o_papel_que_devolve_mesmo_fora_da_lista(sessao):
    """Um papel antigo que não está no catálogo conhecido volta ativo com a conta."""
    codigo = f"legado_{uuid4().hex[:6]}"
    sessao.execute(
        text("insert into papel (codigo, nome, le_inventario) values (:c, :c, true)"),
        {"c": codigo},
    )
    conta = _com_papel_antigo(sessao, codigo)
    _migrar(sessao)
    assert not _papel(sessao, codigo).ativo
    sessao.execute(text(REVERSAO))
    sessao.expire_all()
    assert _papel(sessao, codigo).ativo
    assert sessao.get(Usuario, conta.id).papel_id == _papel(sessao, codigo).id


# -- perguntas restritas: só superusuário -----------------------------------------------


def test_toda_pergunta_restrita_e_so_do_superusuario(sessao):
    """Inclusive a retirada que era restrita: o histórico e as evidências dela."""
    restritas = sessao.execute(
        text("select id, restrita_a from pergunta where cardinality(restrita_a) > 0")
    ).all()
    assert {"o6"} <= {r.id for r in restritas}
    assert restritas
    assert {tuple(r.restrita_a) for r in restritas} == {("superusuario",)}
    copia = dict(
        sessao.execute(text("select pergunta_id, restrita_a from pergunta_restricao_anterior"))
        .tuples()
        .all()
    )
    # A restrição antiga fica guardada para a reversão, de Arquitetura e Plataforma.
    assert set(copia) == {r.id for r in restritas}
    assert {c for v in copia.values() for c in v} == {"arquitetura", "plataforma"}


def _versao_da(ficha, pergunta: str) -> int | None:
    for c in ficha["camadas"]:
        for p in c["perguntas"]:
            if p["id"] == pergunta:
                return p["versao"]
    return None


@pytest.mark.usefixtures("catalogo_antes_da_0042")
def test_owner_nao_ve_nem_grava_pergunta_restrita(cliente, csrf, sessao):
    a = apoio.registrar(cliente, csrf)
    assert _versao_da(cliente.get(f"/api/ativos/{a['id']}").json(), "i9") is not None
    dono = apoio.usuario_com_papel(sessao, "comum")
    x = sessao.get(Ativo, a["id"])
    x.responsavel_tecnico_id = apoio.pessoa(sessao, usuario=dono).id
    sessao.flush()
    limpar_todos()
    h = apoio.entra(cliente, dono)
    assert _versao_da(cliente.get(f"/api/ativos/{a['id']}").json(), "i9") is None
    r = cliente.put(
        f"/api/ativos/{a['id']}/respostas/i9",
        json={"valor": "Sim", "nao_sei": False, "versao": 0},
        headers=h,
    )
    assert r.status_code in (403, 404, 422), r.text
    assert (
        sessao.scalar(
            text("select count(*) from resposta where ativo_id = :a and pergunta_id = 'i9'"),
            {"a": a["id"]},
        )
        == 0
    )


# -- quem registra ---------------------------------------------------------------------


def test_ca280_quem_registra_nao_vira_responsavel_tecnico_nem_owner(cliente, sessao):
    su = apoio.usuario_com_papel(sessao, "superusuario")
    h = apoio.entra(cliente, su)
    # FN-1 (D14): sem técnico, só com "Não sei"; quem registra não vira técnico.
    a = apoio.registrar(cliente, h, campos_nao_sei=["responsavel_tecnico"])
    gravado = sessao.get(Ativo, a["id"])
    assert gravado.responsavel_tecnico_id is None
    assert sessao.get(Pessoa, gravado.owner_id).usuario_id != su.id
    assert sessao.scalar(select(Pessoa).where(Pessoa.usuario_id == su.id)) is None
    assert a["permissoes"]["editar_ficha"] is True


def test_ca280_owner_registra_escolhendo_a_si_e_edita_o_novo(cliente, sessao):
    dono = apoio.pessoa_owner(sessao)
    limpar_todos()
    h = apoio.entra(cliente, sessao.get(Usuario, dono.usuario_id))
    novo = apoio.registrar(cliente, h, owner_id=str(dono.id))
    assert novo["permissoes"]["editar_ficha"] is True


def test_ca280_comum_nao_registra_nem_sendo_responsavel(cliente, sessao):
    a = apoio.registrar(cliente, apoio.entra_com_papel(cliente, sessao))
    h = apoio.entra(cliente, apoio.responsavel(sessao, a["id"], negocio=True))
    limpar_todos()
    r = cliente.post("/api/ativos", json=apoio.corpo_do_registro(), headers=h)
    assert r.status_code == 403
    assert "Registra ativo novo quem tem o perfil Owner" in r.json()["detalhe"]


# -- o histórico dos responsáveis ------------------------------------------------------


def test_trocar_responsavel_fica_no_historico_com_quem_quando_antes_e_depois(cliente, sessao):
    su = apoio.usuario_com_papel(sessao, "superusuario")
    su.nome = "Quem Trocou"
    sessao.flush()
    h = apoio.entra(cliente, su)
    a = apoio.registrar(cliente, h, campos_nao_sei=["responsavel_tecnico"])
    antes = str(sessao.get(Ativo, a["id"]).responsavel_tecnico_id)
    nova = apoio.pessoa(sessao)
    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": a["versao"], "responsavel_tecnico_id": str(nova.id)},
        headers=h,
    )
    assert r.status_code == 200, r.text
    itens = cliente.get(f"/api/ativos/{a['id']}/historico").json()
    [troca] = [i for i in itens if i.get("campo") == "responsavel_tecnico_id"]
    assert troca["por"] == "Quem Trocou"
    assert troca["ocorrido_em"]
    assert troca["valor_novo"] and troca["valor_novo"] != troca["valor_anterior"]
    assert antes


# -- o relatório da troca dos papéis ---------------------------------------------------


def test_o_relatorio_propoe_comum_e_avisa_o_superusuario_configurado(sessao):
    antigo = _com_papel_antigo(sessao, "levantamento")
    configurado = apoio.usuario_com_papel(sessao, None)
    linhas = {x.email: x for x in relatorio(sessao, configurado.email.upper())}
    assert linhas[antigo.email].perfil_proposto == "comum"
    assert linhas[configurado.email].perfil_proposto is None
    assert "vira superusuário ao entrar" in linhas[configurado.email].observacao


def test_o_relatorio_conta_ativos_sem_owner_com_o_perfil(cliente, csrf, sessao):
    """Conta pelo campo Owner (`owner_id`) e pelo perfil da conta; o técnico não conta."""
    antes = resumo_dos_responsaveis(sessao)
    a = apoio.registrar(cliente, csrf)
    # Registrado com um Owner da lista: não entra na conta.
    depois = resumo_dos_responsaveis(sessao)
    assert (depois.ativos, depois.sem_owner) == (antes.ativos + 1, antes.sem_owner)

    x = sessao.get(Ativo, a["id"])
    x.owner_id = None
    sessao.flush()
    depois = resumo_dos_responsaveis(sessao)
    assert depois.sem_owner_no_campo == antes.sem_owner_no_campo + 1
    assert depois.sem_owner == antes.sem_owner + 1

    comum = apoio.usuario_com_papel(sessao, "comum")
    x.owner_id = apoio.pessoa(sessao, usuario=comum).id
    x.responsavel_tecnico_id = apoio.pessoa_owner(sessao).id
    sessao.flush()
    depois = resumo_dos_responsaveis(sessao)
    assert depois.owner_sem_perfil == antes.owner_sem_perfil + 1
    assert depois.sem_owner == antes.sem_owner + 1


def test_o_relatorio_diz_de_quantos_ativos_a_conta_e_owner_pelo_campo(cliente, csrf, sessao):
    dono = apoio.pessoa_owner(sessao)
    tecnico = apoio.pessoa_owner(sessao)
    a = apoio.registrar(cliente, csrf, owner_id=str(dono.id))
    sessao.get(Ativo, a["id"]).responsavel_tecnico_id = tecnico.id
    sessao.flush()
    linhas = {x.email: x for x in relatorio(sessao)}
    assert linhas[sessao.get(Usuario, dono.usuario_id).email].owner_de == 1
    assert linhas[sessao.get(Usuario, tecnico.usuario_id).email].owner_de == 0
