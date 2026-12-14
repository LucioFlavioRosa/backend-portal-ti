"""A função `aplicar_perfil_do_grupo` da 0052, pela conta restrita da aplicação (etapa GRP)."""

# ruff: noqa: F401, F811

from uuid import uuid4

import pytest
from sqlalchemy import text

from tests.test_papel_restrito import _conceder, _dois_usuarios, engine_restrito, sessao_restrita


def _aplicar(sessao, alvo, codigo):
    return sessao.execute(
        text("select aplicar_perfil_do_grupo(:a, :c)"), {"a": alvo, "c": codigo}
    ).scalar()


def _codigo(sessao, alvo):
    return sessao.execute(
        text(
            "select p.codigo from usuario u left join papel p on p.id = u.papel_id "
            "where u.id = :a"
        ),
        {"a": alvo},
    ).scalar()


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
    valores = {"externo": False, "ativo": True, "expira": None} | colunas
    return sessao.execute(
        text(
            "insert into usuario (entra_object_id, email, nome, externo, ativo, acesso_expira_em) "
            "values (:o, :e, 'Do grupo', :externo, :ativo, :expira) returning id"
        ),
        {"o": f"g-{s}", "e": f"g.{s}@exemplo.invalid", **valores},
    ).scalar()


def test_ca290_poe_o_perfil_do_grupo_e_grava_a_trilha_sem_autor(sessao_restrita):
    alvo = _novo(sessao_restrita)
    assert _aplicar(sessao_restrita, alvo, "owner") is True
    assert _codigo(sessao_restrita, alvo) == "owner"
    campos = {linha.campo for linha in _trilha(sessao_restrita, alvo)}
    assert "papel_id" in campos
    assert all(linha.concedido_por is None for linha in _trilha(sessao_restrita, alvo))
    concedido = sessao_restrita.execute(
        text("select papel_concedido_em, papel_concedido_por from usuario where id = :a"),
        {"a": alvo},
    ).one()
    assert concedido.papel_concedido_em is not None and concedido.papel_concedido_por is None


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


def test_ca295_nunca_rebaixa_o_ultimo_superusuario_ativo(sessao_restrita):
    """Todos os outros superusuários perdem o perfil nesta transação; o alvo fica sendo o último."""
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "superusuario")
    outros = sessao_restrita.execute(
        text(
            "select u.id from usuario u join papel p on p.id = u.papel_id "
            "where u.ativo and p.administra_acessos and u.id <> :a"
        ),
        {"a": alvo},
    ).scalars().all()
    for outro in outros:
        sessao_restrita.execute(
            text("select aplicar_perfil_do_grupo(:o, null)"), {"o": outro}
        )
    restantes = sessao_restrita.execute(
        text(
            "select count(*) from usuario u join papel p on p.id = u.papel_id "
            "where u.ativo and p.administra_acessos and u.id <> :a"
        ),
        {"a": alvo},
    ).scalar()
    if restantes:
        pytest.skip("há superusuário externo na base de teste: o alvo não é o último")

    assert _aplicar(sessao_restrita, alvo, "comum") is False
    assert _codigo(sessao_restrita, alvo) == "superusuario"
    retido = _retido(sessao_restrita, alvo)
    assert [(r.valor_anterior, r.valor_novo) for r in retido] == [("superusuario", "comum")]

    # A segunda releitura não repete a linha: a trilha não vira um relógio de 5 minutos.
    # Sair de todos os grupos (perfil nulo) também não tira o último superusuário.
    assert _aplicar(sessao_restrita, alvo, None) is False
    assert _codigo(sessao_restrita, alvo) == "superusuario"
    retido = _retido(sessao_restrita, alvo)
    assert len(retido) == 1


def test_com_outro_superusuario_o_grupo_rebaixa(sessao_restrita):
    concedente, _ = _dois_usuarios(sessao_restrita)
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "superusuario")
    assert _aplicar(sessao_restrita, alvo, "comum") is True
    assert _codigo(sessao_restrita, alvo) == "comum"
    assert concedente is not None


def test_nao_reativa_nem_mexe_em_conta_desativada(sessao_restrita):
    alvo = _novo(sessao_restrita, ativo=False)
    assert _aplicar(sessao_restrita, alvo, "comum") is False
    assert _codigo(sessao_restrita, alvo) is None
    assert sessao_restrita.execute(
        text("select ativo from usuario where id = :a"), {"a": alvo}
    ).scalar() is False


def test_ca293_nao_mexe_no_externo_do_fluxo_manual(sessao_restrita):
    concedente, alvo = _dois_usuarios(sessao_restrita)
    sessao_restrita.execute(
        text(
            "select conceder_acesso(:a, :q, 'comum', false, true, current_date + 30, "
            "'{}'::text[])"
        ),
        {"a": alvo, "q": concedente},
    )
    assert _aplicar(sessao_restrita, alvo, None) is False
    assert _codigo(sessao_restrita, alvo) == "comum"


def test_perfil_desconhecido_e_recusado(sessao_restrita):
    from sqlalchemy.exc import InternalError

    alvo = _novo(sessao_restrita)
    with pytest.raises(InternalError, match="Perfil desconhecido"), sessao_restrita.begin_nested():
        _aplicar(sessao_restrita, alvo, "inexistente")


def test_so_a_aplicacao_executa_a_funcao(sessao_restrita):
    funcao = "aplicar_perfil_do_grupo(uuid, text)"
    publico = sessao_restrita.execute(
        text("select has_function_privilege('public', :f, 'EXECUTE')"), {"f": funcao}
    ).scalar()
    aplicacao = sessao_restrita.execute(
        text("select has_function_privilege('painel_app', :f, 'EXECUTE')"), {"f": funcao}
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
    from sqlalchemy.exc import ProgrammingError

    with pytest.raises(ProgrammingError, match="permission denied"), sessao_restrita.begin_nested():
        sessao_restrita.execute(
            text(
                "insert into usuario_auditoria (usuario_id, campo) "
                "select id, 'x' from usuario limit 1"
            )
        )
    assert _conceder is not None
