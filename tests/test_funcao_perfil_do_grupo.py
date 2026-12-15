"""A função `aplicar_perfil_do_grupo` da 0052, pela conta restrita da aplicação."""

# ruff: noqa: F401, F811

import threading
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import InternalError, OperationalError, ProgrammingError

from tests.test_e2e_postgres import URL
from tests.test_papel_restrito import _conceder, _dois_usuarios, engine_restrito, sessao_restrita

ASSINATURA = "aplicar_perfil_do_grupo(uuid, text, boolean, boolean, boolean, text)"


def _aplicar(sessao, alvo, codigo, *, segue=True, convidado=None, visto=None, email=None):
    return sessao.execute(
        text(
            "select aplicar_perfil_do_grupo(:a, cast(:c as text), cast(:s as boolean), "
            "cast(:x as boolean), cast(:v as boolean), cast(:e as text))"
        ),
        {"a": alvo, "c": codigo, "s": segue, "x": convidado, "v": visto, "e": email},
    ).scalar()


def _classificar(sessao, alvo, convidado):
    """O login grava a marca sem decidir perfil (a Graph não deu os grupos)."""
    return _aplicar(sessao, alvo, None, segue=None, convidado=convidado)


def _linha(sessao, alvo):
    return sessao.execute(
        text(
            "select p.codigo, u.externo, u.convidado, u.papel_concedido_por, u.acesso_expira_em, "
            "u.email from usuario u left join papel p on p.id = u.papel_id where u.id = :a"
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


def _novo(sessao, *, ativo=True):
    """Cria a conta como o provisionamento: sem a marca de convidado."""
    s = uuid4().hex[:8]
    return sessao.execute(
        text(
            "insert into usuario (entra_object_id, email, nome, ativo) "
            "values (:o, :e, 'Do grupo', :ativo) returning id"
        ),
        {"o": f"g-{s}", "e": f"g.{s}@exemplo.invalid", "ativo": ativo},
    ).scalar()


def _manual(sessao, alvo, papel="comum", *, externo=True, prazo=True):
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
            "select conceder_acesso(:a, :q, :p, not :x, :x, "
            "case when :prazo then current_date + 30 end, '{}'::text[])"
        ),
        {"a": alvo, "q": concedente, "p": papel, "x": externo, "prazo": prazo},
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
    assert _aplicar(sessao_restrita, alvo, "owner") == "mudou"
    assert _codigo(sessao_restrita, alvo) == "owner"
    campos = {linha.campo for linha in _trilha(sessao_restrita, alvo)}
    assert "papel_id" in campos
    assert all(linha.concedido_por is None for linha in _trilha(sessao_restrita, alvo))
    assert _linha(sessao_restrita, alvo).papel_concedido_por is None


def test_ca291_troca_e_tira_o_perfil(sessao_restrita):
    _dois_usuarios(sessao_restrita)  # outro superusuário: o alvo não é o último
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "superusuario")
    assert _aplicar(sessao_restrita, alvo, "comum") == "mudou"
    assert _codigo(sessao_restrita, alvo) == "comum"
    assert _aplicar(sessao_restrita, alvo, None) == "mudou"
    assert _codigo(sessao_restrita, alvo) is None
    assert [linha.campo for linha in _trilha(sessao_restrita, alvo)].count("papel_id") == 3


def test_o_mesmo_perfil_nao_escreve_de_novo(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "comum")
    antes = len(_trilha(sessao_restrita, alvo))
    assert _aplicar(sessao_restrita, alvo, "comum") == "igual"
    assert len(_trilha(sessao_restrita, alvo)) == antes


@pytest.mark.parametrize("codigo", ["leitura", "inexistente", ""])
def test_so_aceita_os_tres_perfis_do_grupo(sessao_restrita, codigo):
    alvo = _novo(sessao_restrita)
    fora = pytest.raises(InternalError, match="Perfil fora dos grupos")
    with fora, sessao_restrita.begin_nested():
        _aplicar(sessao_restrita, alvo, codigo)


def test_a_conta_nasce_sem_classificacao_e_o_login_grava_a_marca_com_trilha(sessao_restrita):
    alvo = _novo(sessao_restrita)
    assert _linha(sessao_restrita, alvo).convidado is None
    assert _classificar(sessao_restrita, alvo, True) == "mudou"
    assert _linha(sessao_restrita, alvo).convidado is True
    assert ("convidado", None, "true") in {
        (t.campo, t.valor_anterior, t.valor_novo) for t in _trilha(sessao_restrita, alvo)
    }
    assert _classificar(sessao_restrita, alvo, True) == "igual"


def test_ca295_nunca_rebaixa_o_ultimo_superusuario_ativo(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "superusuario")
    _so_o_alvo_administra(sessao_restrita, alvo)

    assert _aplicar(sessao_restrita, alvo, "comum") == "retido"
    assert _codigo(sessao_restrita, alvo) == "superusuario"
    retido = _retido(sessao_restrita, alvo)
    assert [(r.valor_anterior, r.valor_novo) for r in retido] == [("superusuario", "comum")]

    # Uma linha por episódio: outra linha na trilha (a marca de convidado) não abre outro.
    _classificar(sessao_restrita, alvo, False)
    assert _aplicar(sessao_restrita, alvo, None) == "retido"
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
    assert _aplicar(sessao_restrita, alvo, "comum") == "retido"
    assert _codigo(sessao_restrita, alvo) == "superusuario"


def test_com_outro_superusuario_o_grupo_rebaixa_sem_linha_de_retencao(sessao_restrita):
    _dois_usuarios(sessao_restrita)
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "superusuario")
    assert _aplicar(sessao_restrita, alvo, "comum") == "mudou"
    assert _codigo(sessao_restrita, alvo) == "comum"
    assert _retido(sessao_restrita, alvo) == []


def test_nao_reativa_nem_mexe_em_conta_desativada(sessao_restrita):
    alvo = _novo(sessao_restrita, ativo=False)
    assert _aplicar(sessao_restrita, alvo, "comum", convidado=True) == "ausente"
    linha = _linha(sessao_restrita, alvo)
    assert (linha.codigo, linha.convidado) == (None, None)


def test_ca293_mantem_o_acesso_externo_com_prazo_do_convidado_de_outro_dominio(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _classificar(sessao_restrita, alvo, True)
    _manual(sessao_restrita, alvo)
    assert _aplicar(sessao_restrita, alvo, None, segue=False) == "igual"
    linha = _linha(sessao_restrita, alvo)
    assert linha.codigo == "comum" and linha.acesso_expira_em is not None


def test_convidado_de_outro_dominio_perde_o_perfil_dado_a_mao_sem_prazo(sessao_restrita):
    """Só o acesso externo com prazo fica: o legado sem prazo sai."""
    alvo = _novo(sessao_restrita)
    _classificar(sessao_restrita, alvo, True)
    _manual(sessao_restrita, alvo, "owner", externo=False, prazo=False)
    assert _aplicar(sessao_restrita, alvo, None, segue=False) == "mudou"
    assert _codigo(sessao_restrita, alvo) is None


def test_ca293_convidado_de_outro_dominio_perde_o_perfil_que_veio_do_grupo(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _aplicar(sessao_restrita, alvo, "owner")
    assert _aplicar(sessao_restrita, alvo, None, segue=False, convidado=True) == "mudou"
    linha = _linha(sessao_restrita, alvo)
    assert (linha.codigo, linha.convidado) == (None, True)


def test_ca293_sem_seguir_o_grupo_nunca_recebe_perfil(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _classificar(sessao_restrita, alvo, True)
    assert _aplicar(sessao_restrita, alvo, "comum", segue=False) == "igual"
    assert _codigo(sessao_restrita, alvo) is None


def test_ca293_parceiro_com_perfil_manual_passa_a_seguir_o_grupo_sem_prazo(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _classificar(sessao_restrita, alvo, True)
    _manual(sessao_restrita, alvo, "comum")
    assert _aplicar(sessao_restrita, alvo, "comum") == "mudou"
    linha = _linha(sessao_restrita, alvo)
    assert linha.codigo == "comum" and linha.convidado is True
    assert linha.papel_concedido_por is None and linha.acesso_expira_em is None
    assert linha.externo is False


def test_perfil_legado_dado_a_mao_a_quem_segue_o_grupo_e_substituido(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _manual(sessao_restrita, alvo, "owner", externo=False)
    assert _linha(sessao_restrita, alvo).acesso_expira_em is not None
    assert _aplicar(sessao_restrita, alvo, "owner") == "mudou"
    linha = _linha(sessao_restrita, alvo)
    assert (linha.papel_concedido_por, linha.acesso_expira_em, linha.externo) == (None, None, False)


def test_a_decisao_tomada_sobre_outra_conta_nao_se_aplica(sessao_restrita):
    alvo = _novo(sessao_restrita)
    _classificar(sessao_restrita, alvo, False)
    email = _linha(sessao_restrita, alvo).email
    assert _aplicar(sessao_restrita, alvo, "owner", visto=True, email=email) == "obsoleta"
    assert _aplicar(sessao_restrita, alvo, "owner", visto=False, email="outro@x.invalid") == (
        "obsoleta"
    )
    assert _codigo(sessao_restrita, alvo) is None
    assert _aplicar(sessao_restrita, alvo, "owner", visto=False, email=email.upper()) == "mudou"


@pytest.mark.parametrize(
    "comando",
    [
        "update usuario set convidado = true where id = :a",
        "insert into usuario (entra_object_id, email, nome, convidado) "
        "select 'x-' || :a, 'x' || :a || '@exemplo.invalid', 'X', true",
    ],
)
def test_a_aplicacao_nao_insere_nem_muda_a_marca_de_convidado(sessao_restrita, comando):
    alvo = _novo(sessao_restrita)
    with pytest.raises(ProgrammingError, match="permission denied"), sessao_restrita.begin_nested():
        sessao_restrita.execute(text(comando), {"a": str(alvo)})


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


# -- duas conexões de verdade, com dado confirmado --------------------------------------

_admin = create_engine(URL, pool_pre_ping=True)


@pytest.fixture
def confirmado():
    """Contas confirmadas para duas conexões; no fim, apaga-as e devolve os superusuários."""
    criadas: list = []
    with _admin.begin() as c:
        antes = c.execute(
            text(
                "select id, papel_id, acesso_irrestrito, externo, acesso_expira_em, "
                "papel_concedido_por, papel_concedido_em from usuario where papel_id is not null"
            )
        ).all()
    yield criadas
    with _admin.begin() as c:
        c.execute(text("set local session_replication_role = replica"))
        for linha in antes:
            c.execute(
                text(
                    "update usuario set papel_id = :papel_id, acesso_irrestrito = "
                    ":acesso_irrestrito, externo = :externo, acesso_expira_em = "
                    ":acesso_expira_em, papel_concedido_por = :papel_concedido_por, "
                    "papel_concedido_em = :papel_concedido_em where id = :id"
                ),
                linha._asdict(),
            )
        for alvo in criadas:
            c.execute(text("delete from usuario_auditoria where usuario_id = :a"), {"a": alvo})
            c.execute(text("delete from usuario where id = :a"), {"a": alvo})


def _criar_confirmado(criadas, codigo=None):
    with _admin.begin() as c:
        alvo = _novo(c)
        criadas.append(alvo)
        if codigo:
            _aplicar(c, alvo, codigo, convidado=False)
    return alvo


def _em_paralelo(engine, primeira, segunda):
    """Roda `primeira` e, com a transação dela aberta, `segunda` numa thread que espera."""
    resultado = {}
    with engine.connect() as a, engine.connect() as b:
        ta = a.begin()
        resultado["primeira"] = primeira(a)

        def rodar():
            with b.begin():
                resultado["segunda"] = segunda(b)

        thread = threading.Thread(target=rodar)
        thread.start()
        thread.join(0.5)
        assert thread.is_alive(), "a segunda não esperou o cadeado"
        ta.commit()
        thread.join(10)
    return resultado


def test_a_releitura_que_esperou_o_login_mudar_a_marca_nao_aplica_a_decisao_velha(
    engine_restrito, confirmado
):
    alvo = _criar_confirmado(confirmado)
    with _admin.begin() as c:
        _classificar(c, alvo, False)
        email = _linha(c, alvo).email
    resultado = _em_paralelo(
        engine_restrito,
        lambda a: _classificar(a, alvo, True),  # o login: o token diz convidado
        lambda b: _aplicar(b, alvo, "superusuario", visto=False, email=email),  # releitura
    )
    assert resultado == {"primeira": "mudou", "segunda": "obsoleta"}
    with _admin.connect() as c:
        assert _codigo(c, alvo) is None


def test_dois_rebaixamentos_ao_mesmo_tempo_dos_dois_ultimos_superusuarios(
    engine_restrito, confirmado
):
    x = _criar_confirmado(confirmado, "superusuario")
    y = _criar_confirmado(confirmado, "superusuario")
    with _admin.begin() as c:
        outros = c.execute(
            text("select id from usuario where id not in (:x, :y) and administra_em_vigor(id)"),
            {"x": x, "y": y},
        ).scalars().all()
        for outro in outros:
            c.execute(text("set local session_replication_role = replica"))
            c.execute(text("update usuario set papel_id = null where id = :o"), {"o": outro})
    resultado = _em_paralelo(
        engine_restrito,
        lambda a: _aplicar(a, x, "comum"),
        lambda b: _aplicar(b, y, "comum"),
    )
    assert resultado == {"primeira": "mudou", "segunda": "retido"}
    with _admin.connect() as c:
        assert (_codigo(c, x), _codigo(c, y)) == ("comum", "superusuario")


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
