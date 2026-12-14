"""A função `aplicar_perfil_do_grupo` da 0052, pela conta restrita da aplicação."""

# ruff: noqa: F401, F811

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import InternalError, OperationalError, ProgrammingError

from tests.test_papel_restrito import _conceder, _dois_usuarios, engine_restrito, sessao_restrita

ASSINATURA = "aplicar_perfil_do_grupo(uuid, text, boolean, boolean)"


def _aplicar(sessao, alvo, codigo, *, segue=True, convidado=None):
    return sessao.execute(
        text("select aplicar_perfil_do_grupo(:a, cast(:c as text), :s, cast(:x as boolean))"),
        {"a": alvo, "c": codigo, "s": segue, "x": convidado},
    ).scalar()


def _linha(sessao, alvo):
    return sessao.execute(
        text(
            "select p.codigo, u.externo, u.convidado, u.papel_concedido_por, u.acesso_expira_em "
            "from usuario u left join papel p on p.id = u.papel_id where u.id = :a"
        ),
        {"a": alvo},
    ).one()


def _codigo(sessao, alvo):
    return _linha(sessao, alvo).codigo


def _trilha(sessao, alvo):
    return sessao.execute(
        text(
            "select campo, valor_anterior, valor_novo, concedido_por from usuario_auditoria "
            "where usuario_id = :a order by id"
        ),
        {"a": alvo},
    ).all()


def _retido(sessao, alvo):
    return [linha for linha in _trilha(sessao, alvo) if linha.campo == "perfil_do_grupo_retido"]


def _novo(sessao, **colunas):
    s = uuid4().hex[:8]
    valores = {"convidado": False, "ativo": True, "expira": None} | colunas
    return sessao.execute(
        text(
            "insert into usuario "
            "(entra_object_id, email, nome, convidado, ativo, acesso_expira_em) "
            "values (:o, :e, 'Do grupo', :convidado, :ativo, :expira) returning id"
        ),
        {"o": f"g-{s}", "e": f"g.{s}@exemplo.invalid", **valores},
    ).scalar()


def _manual(sessao, alvo, papel="comum", *, externo=True):
    concedente = sessao.execute(
        text(
            "select u.id from usuario u join papel p on p.id = u.papel_id "
            "where u.ativo and p.administra_acessos and u.id <> :a limit 1"
        ),
        {"a": alvo},
    ).scalar()
    if concedente is None:
        concedente, _ = _dois_usuarios(sessao)
    sessao.execute(
        text(
            "select conceder_acesso(:a, :q, :p, not :x, :x, current_date + 30, '{}'::text[])"
        ),
        {"a": alvo, "q": concedente, "p": papel, "x": externo},
    )
    return concedente


def _so_o_alvo_administra(sessao, alvo):
    """Tira o perfil de todos os outros superusuários nesta transação (desfeita no fim)."""
    outros = sessao.execute(
        text(
            "select u.id from usuario u join papel p on p.id = u.papel_id "
            "where u.ativo and p.administra_acessos and u.id <> :a"
        ),
        {"a": alvo},
    ).scalars().all()
    for outro in outros:
        _aplicar(sessao, outro, None)
    restantes = sessao.execute(
        text(
            "select count(*) from usuario u join papel p on p.id = u.papel_id "
            "where u.ativo and p.ativo and p.administra_acessos and u.id <> :a "
            "and (u.acesso_expira_em is null or u.acesso_expira_em >= current_date)"
        ),
        {"a": alvo},
    ).scalar()
    if restantes:
        pytest.skip("há superusuário manual na base de teste: o alvo não é o último")


def test_ca290_poe_o_perfil_do_grupo_e_grava_a_trilha_sem_autor(sessao_restrita):
    alvo = _novo(sessao_restrita)
    assert _aplicar(sessao_restrita, alvo, "owner") is True
    assert _codigo(sessao_restrita, alvo) == "owner"
    campos = {linha.campo for linha in _trilha(sessao_restrita, alvo)}
    assert "papel_id" in campos
    assert all(linha.concedido_por is None for linha in _trilha(sessao_restrita, alvo))
    assert _linha(sessao_restrita, alvo).papel_concedido_por is None


def test_ca291_troca_e_tira_o_perfil(sessao_restrita):
    _dois_usuarios(sessao_restrita)  # outro superusuário: o alvo não é o último
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "superusuario")
    assert _aplicar(sessao_restrita, alvo, "comum") is True
    assert _codigo(sessao_restrita, alvo) == "comum"
    assert _aplicar(sessao_restrita, alvo, None) is True
    assert _codigo(sessao_restrita, alvo) is None
    assert [linha.campo for linha in _trilha(sessao_restrita, alvo)].count("papel_id") == 3


def test_o_mesmo_perfil_nao_escreve_de_novo(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "comum")
    antes = len(_trilha(sessao_restrita, alvo))
    assert _aplicar(sessao_restrita, alvo, "comum") is False
    assert len(_trilha(sessao_restrita, alvo)) == antes


@pytest.mark.parametrize("codigo", ["leitura", "inexistente", ""])
def test_so_aceita_os_tres_perfis_do_grupo(sessao_restrita, codigo):
    alvo = _novo(sessao_restrita)
    fora = pytest.raises(InternalError, match="Perfil fora dos grupos")
    with fora, sessao_restrita.begin_nested():
        _aplicar(sessao_restrita, alvo, codigo)


def test_o_login_grava_a_marca_de_convidado_do_token_com_trilha(sessao_restrita):
    alvo = _novo(sessao_restrita)
    assert _aplicar(sessao_restrita, alvo, None, segue=False, convidado=True) is True
    assert _linha(sessao_restrita, alvo).convidado is True
    assert ("convidado", "false", "true") in {
        (t.campo, t.valor_anterior, t.valor_novo) for t in _trilha(sessao_restrita, alvo)
    }
    assert _aplicar(sessao_restrita, alvo, None, segue=False, convidado=True) is False


def test_ca295_nunca_rebaixa_o_ultimo_superusuario_ativo(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "superusuario")
    _so_o_alvo_administra(sessao_restrita, alvo)

    assert _aplicar(sessao_restrita, alvo, "comum") is False
    assert _codigo(sessao_restrita, alvo) == "superusuario"
    retido = _retido(sessao_restrita, alvo)
    assert [(r.valor_anterior, r.valor_novo) for r in retido] == [("superusuario", "comum")]

    # A segunda releitura não repete a linha: uma por episódio, não a cada 5 minutos.
    # Sair de todos os grupos (perfil nulo) também não tira o último superusuário.
    assert _aplicar(sessao_restrita, alvo, None) is False
    assert _codigo(sessao_restrita, alvo) == "superusuario"
    assert len(_retido(sessao_restrita, alvo)) == 1


def test_ca295_superusuario_com_acesso_vencido_nao_conta_como_outro(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "superusuario")
    _so_o_alvo_administra(sessao_restrita, alvo)
    # Outro superusuário, dado à mão com o prazo já vencido: não administra mais nada.
    vencido = _novo(sessao_restrita)
    sessao_restrita.execute(
        text(
            "select conceder_acesso(:v, :a, 'superusuario', true, false, date '2000-01-01', "
            "'{}'::text[])"
        ),
        {"v": vencido, "a": alvo},
    )
    assert _linha(sessao_restrita, vencido).codigo == "superusuario"
    assert _aplicar(sessao_restrita, alvo, "comum") is False
    assert _codigo(sessao_restrita, alvo) == "superusuario"


def test_com_outro_superusuario_o_grupo_rebaixa_sem_linha_de_retencao(sessao_restrita):
    _dois_usuarios(sessao_restrita)
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "superusuario")
    assert _aplicar(sessao_restrita, alvo, "comum") is True
    assert _codigo(sessao_restrita, alvo) == "comum"
    assert _retido(sessao_restrita, alvo) == []


def test_nao_reativa_nem_mexe_em_conta_desativada(sessao_restrita):
    alvo = _novo(sessao_restrita, ativo=False)
    assert _aplicar(sessao_restrita, alvo, "comum", convidado=True) is False
    linha = _linha(sessao_restrita, alvo)
    assert (linha.codigo, linha.convidado) == (None, False)


def test_ca293_mantem_o_perfil_manual_do_externo_de_outro_dominio(sessao_restrita):
    alvo = _novo(sessao_restrita, convidado=True)
    _manual(sessao_restrita, alvo)
    assert _aplicar(sessao_restrita, alvo, None, segue=False, convidado=True) is False
    linha = _linha(sessao_restrita, alvo)
    assert linha.codigo == "comum" and linha.acesso_expira_em is not None


def test_ca293_externo_de_outro_dominio_perde_o_perfil_que_veio_do_grupo(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "owner")
    assert _aplicar(sessao_restrita, alvo, None, segue=False, convidado=True) is True
    linha = _linha(sessao_restrita, alvo)
    assert (linha.codigo, linha.convidado) == (None, True)


def test_ca293_sem_seguir_o_grupo_nunca_recebe_perfil(sessao_restrita):
    alvo = _novo(sessao_restrita, convidado=True)
    assert _aplicar(sessao_restrita, alvo, "comum", segue=False) is False
    assert _codigo(sessao_restrita, alvo) is None


def test_ca293_parceiro_com_perfil_manual_passa_a_seguir_o_grupo_sem_prazo(sessao_restrita):
    alvo = _novo(sessao_restrita, convidado=True)
    _manual(sessao_restrita, alvo, "comum")
    assert _aplicar(sessao_restrita, alvo, "comum", convidado=True) is True
    linha = _linha(sessao_restrita, alvo)
    assert linha.codigo == "comum" and linha.convidado is True
    assert linha.papel_concedido_por is None and linha.acesso_expira_em is None
    assert linha.externo is False  # a marca do acesso manual com prazo sai junto


def test_a_aplicacao_nao_escreve_a_marca_de_convidado(sessao_restrita):
    alvo = _novo(sessao_restrita)
    with pytest.raises(ProgrammingError, match="permission denied"), sessao_restrita.begin_nested():
        sessao_restrita.execute(
            text("update usuario set convidado = true where id = :a"), {"a": alvo}
        )


def test_perfil_legado_dado_a_mao_passa_a_vir_do_grupo(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _manual(sessao_restrita, alvo, "owner", externo=False)
    assert _linha(sessao_restrita, alvo).papel_concedido_por is not None
    assert _aplicar(sessao_restrita, alvo, "owner") is True
    assert _linha(sessao_restrita, alvo).papel_concedido_por is None


def test_o_cadeado_dos_administradores_e_esperado_nao_recusado(engine_restrito):
    """Duas releituras ao mesmo tempo se enfileiram: a segunda espera a primeira."""
    with engine_restrito.connect() as primeira, engine_restrito.connect() as segunda:
        t1 = primeira.begin()
        t2 = segunda.begin()
        try:
            alvo = _novo(primeira)
            _aplicar(primeira, alvo, "comum")
            segunda.execute(text("set local statement_timeout = '400ms'"))
            with pytest.raises(OperationalError, match="statement timeout"):
                _aplicar(segunda, uuid4(), None)
        finally:
            t2.rollback()
            t1.rollback()


def test_so_a_aplicacao_executa_a_funcao(sessao_restrita):
    publico = sessao_restrita.execute(
        text("select has_function_privilege('public', :f, 'EXECUTE')"), {"f": ASSINATURA}
    ).scalar()
    aplicacao = sessao_restrita.execute(
        text("select has_function_privilege('painel_app', :f, 'EXECUTE')"), {"f": ASSINATURA}
    ).scalar()
    dono = sessao_restrita.execute(
        text(
            "select r.rolname, p.prosecdef from pg_proc p join pg_roles r on r.oid = p.proowner "
            "where p.proname = 'aplicar_perfil_do_grupo'"
        )
    ).one()
    assert (publico, aplicacao) == (False, True)
    assert dono == ("painel_concessao", True)


def test_a_aplicacao_continua_sem_poder_escrever_na_trilha(sessao_restrita):
    with pytest.raises(ProgrammingError, match="permission denied"), sessao_restrita.begin_nested():
        sessao_restrita.execute(
            text(
                "insert into usuario_auditoria (usuario_id, campo) "
                "select id, 'x' from usuario limit 1"
            )
        )
    assert _conceder is not None


def test_a_concessao_so_le_e_insere_na_trilha(sessao_restrita):
    direitos = {
        direito: sessao_restrita.execute(
            text("select has_table_privilege('painel_concessao', 'usuario_auditoria', :d)"),
            {"d": direito},
        ).scalar()
        for direito in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")
    }
    assert direitos == {
        "SELECT": True, "INSERT": True, "UPDATE": False, "DELETE": False, "TRUNCATE": False
    }
