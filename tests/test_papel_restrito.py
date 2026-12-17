"""A aplicação funciona conectada como `painel_app`?

Único lugar que conecta como a conta restrita de produção. O resto roda como
superusuário, então um `grant` faltando só quebraria no ambiente implantado.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import InternalError, ProgrammingError
from sqlalchemy.orm import Session

from tests.test_e2e_postgres import URL

CONTA = "painel_teste_restrito"
SENHA = "somente-para-teste-local"
SUFIXO_DE_TRILHA = "_auditoria"


@pytest.fixture(scope="module")
def engine_restrito():
    """Uma conta de login com o papel da aplicação, como a identidade em produção."""
    administrativo = create_engine(URL, isolation_level="AUTOCOMMIT")
    with administrativo.connect() as conexao:
        conexao.execute(text(f"drop role if exists {CONTA}"))
        conexao.execute(text(f"create role {CONTA} login password '{SENHA}'"))
        conexao.execute(text(f"grant painel_app to {CONTA}"))

    engine = create_engine(make_url(URL).set(username=CONTA, password=SENHA))

    yield engine

    engine.dispose()
    with administrativo.connect() as conexao:
        conexao.execute(text(f"drop owned by {CONTA}"))
        conexao.execute(text(f"drop role if exists {CONTA}"))
    administrativo.dispose()


@pytest.fixture
def sessao_restrita(engine_restrito):
    conexao = engine_restrito.connect()
    transacao = conexao.begin()
    sessao = Session(bind=conexao, expire_on_commit=False)
    try:
        yield sessao
    finally:
        sessao.close()
        transacao.rollback()
        conexao.close()


def _isolado(sessao: Session):
    """Savepoint: erro de permissão aborta a transação corrente."""
    return sessao.begin_nested()


def _dois_usuarios(sessao, admin=True):
    concedente = sessao.execute(
        text(
            "insert into usuario (entra_object_id, email, nome, acesso_irrestrito, papel_id) "
            "values (:o, :e, 'Concedente', true, "
            "        (select id from papel where codigo = :papel)) returning id"
        ),
        {
            "o": f"c-{uuid4().hex[:8]}",
            "e": f"{uuid4().hex[:8]}@exemplo.invalid",
            "papel": "superusuario" if admin else "comum",
        },
    ).scalar()
    alvo = sessao.execute(
        text(
            "insert into usuario (entra_object_id, email, nome) "
            "values (:o, :e, 'Alvo') returning id"
        ),
        {"o": f"a-{uuid4().hex[:8]}", "e": f"{uuid4().hex[:8]}@exemplo.invalid"},
    ).scalar()
    return concedente, alvo


def _conceder(sessao, alvo, quem, papel="superusuario"):
    sessao.execute(
        text("select conceder_acesso(:alvo, :quem, :papel, true, false, null, '{}'::text[])"),
        {"alvo": alvo, "quem": quem, "papel": papel},
    )


def test_o_primeiro_login_funciona(sessao_restrita):
    """Criar o usuário e carimbar o acesso é o que a conta restrita precisa fazer."""
    sessao_restrita.execute(
        text(
            "insert into usuario (entra_object_id, email, nome) "
            "values ('teste-restrito', 'r@exemplo.invalid', 'R')"
        )
    )
    sessao_restrita.execute(
        text("update usuario set ultimo_acesso_em = now() where entra_object_id = 'teste-restrito'")
    )
    sessao_restrita.execute(text("insert into acesso_log (resultado) values ('sucesso')"))


def test_nao_escala_o_proprio_privilegio(sessao_restrita):
    """Autorização só muda por `conceder_acesso`, com validação e trilha."""
    with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
        sessao_restrita.execute(text("update usuario set acesso_irrestrito = true"))

    with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
        sessao_restrita.execute(text("update usuario set papel_id = 2"))

    with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
        sessao_restrita.execute(
            text(
                "insert into usuario_escopo (usuario_id, dimensao, valor) "
                "select id, 'torre', 't' from usuario limit 1"
            )
        )


def test_nao_cria_nem_derruba_estrutura(sessao_restrita):
    with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
        sessao_restrita.execute(text("create table intruso (id int)"))

    with pytest.raises(ProgrammingError), _isolado(sessao_restrita):
        sessao_restrita.execute(text("drop table usuario"))


def test_papel_da_aplicacao_executa_a_funcao_de_concessao(sessao_restrita):
    concedente, alvo = _dois_usuarios(sessao_restrita)
    _conceder(sessao_restrita, alvo, concedente, papel="comum")

    irrestrito = sessao_restrita.execute(
        text("select acesso_irrestrito from usuario where id = :id"), {"id": alvo}
    ).scalar()
    assert irrestrito is True


@pytest.mark.parametrize(
    "comando",
    [
        "update usuario_auditoria set concedido_por = null",
        "delete from usuario_auditoria",
        "insert into usuario_auditoria (usuario_id, campo) "
        "select id, 'inventado' from usuario limit 1",
    ],
)
def test_papel_da_aplicacao_nao_adultera_a_trilha_de_acesso(comando, sessao_restrita):
    with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
        sessao_restrita.execute(text(comando))


def test_papel_da_aplicacao_nao_consome_a_sequence_da_trilha(sessao_restrita):
    """Numeração com buraco é o que se olha para decidir se alguém apagou algo."""
    with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
        sessao_restrita.execute(text("select nextval('usuario_auditoria_id_seq')"))


def test_o_log_de_acesso_so_cresce(sessao_restrita):
    for comando in ("update acesso_log set ip = null", "delete from acesso_log"):
        with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
            sessao_restrita.execute(text(comando))


def test_funcao_recusa_autoconcessao(sessao_restrita):
    _, alvo = _dois_usuarios(sessao_restrita)
    with pytest.raises(InternalError), _isolado(sessao_restrita):
        _conceder(sessao_restrita, alvo, alvo)


def test_funcao_recusa_concedente_sem_permissao(sessao_restrita):
    concedente, alvo = _dois_usuarios(sessao_restrita, admin=False)
    with pytest.raises(InternalError), _isolado(sessao_restrita):
        _conceder(sessao_restrita, alvo, concedente)


def test_funcao_recusa_torre_inexistente(sessao_restrita):
    """`usuario_escopo` não tem chave estrangeira; sem isto, a tela informaria sucesso."""
    concedente, alvo = _dois_usuarios(sessao_restrita)
    with pytest.raises(InternalError, match="Torre desconhecida"), _isolado(sessao_restrita):
        sessao_restrita.execute(
            text(
                "select conceder_acesso(:alvo, :quem, 'comum', false, true, "
                "'2026-12-31'::date, array['NAO_EXISTE'])"
            ),
            {"alvo": alvo, "quem": concedente},
        )


def test_funcao_aceita_torre_ativa_lendo_como_painel_concessao(sessao_restrita):
    """Superusuário esconderia a falta do direito de ler `torre` dentro da função."""
    concedente, alvo = _dois_usuarios(sessao_restrita)
    torre = f"torre-{uuid4().hex[:8]}"
    sessao_restrita.execute(text("insert into torre (id, nome) values (:id, :id)"), {"id": torre})
    sessao_restrita.execute(
        text("select conceder_acesso(:alvo, :quem, 'comum', false, false, null, array[:torre])"),
        {"alvo": alvo, "quem": concedente, "torre": torre},
    )
    escopo = sessao_restrita.execute(
        text("select valor from usuario_escopo where usuario_id = :id"), {"id": alvo}
    ).scalars()
    assert list(escopo) == [torre]


@pytest.mark.parametrize(
    "tabela",
    [
        "natureza",
        "modelo_gestao",
        "camada_arquitetura",
        "hospedagem",
        "situacao_ativo",
        "criticidade",
        "tolerancia_parada",
        "profundidade",
        "tipo_tecnologia",
        "radar",
        "termo_de_tecnologia",
        "palavra_de_ativo",
        "termo_do_glossario",
        "pergunta",
        "pergunta_dispensa",
        "pergunta_variante",
    ],
)
def test_vocabulario_a_aplicacao_le_e_nao_altera(tabela, sessao_restrita):
    """Muda por migration: a credencial da aplicação não tem por que escrever aqui."""
    sessao_restrita.execute(text(f"select count(*) from {tabela}"))  # noqa: S608
    for comando in (f"update {tabela} set ordem = ordem", f"delete from {tabela}"):  # noqa: S608
        if tabela.startswith("pergunta_"):
            comando = comando.replace("ordem = ordem", "codigo = codigo")
        with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
            sessao_restrita.execute(text(comando))


@pytest.mark.parametrize("tabela", ["area", "pessoa"])
def test_organizacao_a_aplicacao_mantem_e_nao_apaga(tabela, sessao_restrita):
    sessao_restrita.execute(text(f"update {tabela} set versao = versao"))  # noqa: S608
    with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
        sessao_restrita.execute(text(f"delete from {tabela}"))  # noqa: S608


@pytest.mark.parametrize("tabela", ["bloco_de_capability", "funcao"])
def test_ca410_o_mapa_de_funcoes_a_aplicacao_mantem_e_apaga(tabela, sessao_restrita):
    """O Mapa de funções se edita na aba da Organização (0058); a chave estrangeira barra o
    resto."""
    sessao_restrita.execute(text(f"update {tabela} set versao = versao"))  # noqa: S608
    sessao_restrita.execute(text(f"delete from {tabela} where false"))  # noqa: S608
    sessao_restrita.execute(
        text(f"insert into {tabela} select * from {tabela} where false")  # noqa: S608
    )
    # Renomear só na caixa: o gatilho chama a regra do nome com o papel da aplicação.
    sessao_restrita.execute(
        text(
            f"update {tabela} set nome = upper(nome) where ctid = (select min(ctid) from {tabela})"
        )
    )  # noqa: S608, E501
    sessao_restrita.execute(text("select nextval('funcao_numero_seq')"))
    sessao_restrita.execute(text("insert into codigo_retirado (nivel, id) values ('divisao', 'x')"))
    assert sessao_restrita.execute(text("select count(*) from codigo_retirado")).scalar() >= 1


def test_ca410_so_a_aplicacao_escreve_no_mapa_de_funcoes(sessao_restrita):
    """Nenhum outro papel ganhou escrita nas tabelas do mapa nem a regra do nome (0058)."""
    escrita = sessao_restrita.execute(
        text(
            "select distinct case when a.grantee = 0 then 'public' "
            "else a.grantee::regrole::text end "
            "from pg_class c, aclexplode(c.relacl) a "
            "where c.relname in ('bloco_de_capability', 'funcao', 'codigo_retirado') "
            "and a.privilege_type in ('INSERT', 'UPDATE', 'DELETE') "
            "and a.grantee <> c.relowner"
        )
    ).scalars()
    assert set(escrita) == {"painel_app"}
    # Exatamente o que a 0058 concede, objeto a objeto, sem `setval` nem apagar retirado.
    concedido = sessao_restrita.execute(
        text(
            "select c.relname, case when a.grantee = 0 then 'public' "
            "else a.grantee::regrole::text end, a.privilege_type "
            "from pg_class c, aclexplode(c.relacl) a "
            "where c.relname in ('funcao_numero_seq', 'codigo_retirado') "
            "and a.grantee <> c.relowner"
        )
    ).all()
    assert sorted(concedido) == [
        ("codigo_retirado", "painel_app", "INSERT"),
        ("codigo_retirado", "painel_app", "SELECT"),
        ("funcao_numero_seq", "painel_app", "USAGE"),
    ]
    publico = sessao_restrita.execute(
        text(
            "select count(*) from pg_proc where proname like 'mapa\\_%' "
            "and has_function_privilege('public', oid, 'execute')"
        )
    ).scalar()
    assert publico == 0


@pytest.mark.parametrize("tabela", ["torre", "n2"])
def test_caixa_do_organograma_vazia_se_apaga(tabela, sessao_restrita):
    """A estrutura se edita na página; a chave estrangeira de `ativo` barra a caixa com sistema."""
    sessao_restrita.execute(text(f"delete from {tabela} where false"))  # noqa: S608


def test_a_aplicacao_toma_a_trava_comum_da_torre(sessao_restrita):
    """A remoção de torre toma a mesma trava que a concessão de acesso (0019)."""
    sessao_restrita.execute(text("select pg_advisory_xact_lock(chave_da_torre('qualquer'))"))


def test_o_lider_da_ti_se_mantem_e_nao_se_apaga(sessao_restrita):
    sessao_restrita.execute(text("update lider_da_ti set versao = versao"))
    with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
        sessao_restrita.execute(text("delete from lider_da_ti"))


def test_funcao_nao_e_executavel_por_public(sessao_restrita):
    """Assinatura por extenso: uma que não existe daria erro, não um falso verde."""
    pode = sessao_restrita.execute(
        text(
            "select has_function_privilege('public', "
            "'conceder_acesso(uuid,uuid,text,boolean,boolean,date,text[],timestamptz)', 'EXECUTE')"
        )
    ).scalar()
    assert pode is False


def test_ninguem_cria_objeto_no_schema_public(sessao_restrita):
    """`security definer` com `search_path = public` depende disto."""
    pode = sessao_restrita.execute(
        text("select has_schema_privilege('public', 'public', 'CREATE')")
    ).scalar()
    assert pode is False


def test_nenhuma_trilha_e_gravavel_pela_aplicacao(sessao_restrita):
    """Falha na próxima tabela de trilha criada com direito de escrita."""
    trilhas = (
        sessao_restrita.execute(
            text(
                "select table_name from information_schema.tables "
                " where table_schema = 'public' and table_name like :padrao"
            ),
            {"padrao": f"%{SUFIXO_DE_TRILHA}"},
        )
        .scalars()
        .all()
    )
    assert trilhas

    gravaveis = {
        nome: [
            privilegio
            for privilegio in ("INSERT", "UPDATE", "DELETE")
            if sessao_restrita.execute(
                text("select has_table_privilege('painel_app', :t, :p)"),
                {"t": nome, "p": privilegio},
            ).scalar()
        ]
        for nome in trilhas
    }
    gravaveis = {nome: p for nome, p in gravaveis.items() if p}
    assert not gravaveis, f"trilha gravável pela aplicação: {gravaveis}"


#: Fora do alcance da aplicação de propósito: o e-mail do primeiro superusuário é gravado
#: pelo administrador do banco e só a função de promoção o lê (0039).
SEM_LEITURA_DE_PROPOSITO = ["superusuario_inicial"]
# Lidas por coluna: a aplicação lê todas menos estas (IA-D3, migration 0041).
LEITURA_POR_COLUNA = {"ia_agente_inventario": ["instrucoes"]}


def test_toda_tabela_e_legivel_pela_aplicacao(sessao_restrita):
    """Tabela sem `select` para `painel_app` só quebraria no ambiente implantado."""
    sem_direito = sessao_restrita.scalars(
        text(
            "select c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where n.nspname = 'public' and c.relkind = 'r' "
            "and not has_table_privilege('painel_app', c.oid, 'SELECT')"
        )
    ).all()
    assert sorted(sem_direito) == sorted(SEM_LEITURA_DE_PROPOSITO + list(LEITURA_POR_COLUNA))


def test_nas_tabelas_lidas_por_coluna_so_a_coluna_reservada_fica_de_fora(sessao_restrita):
    for tabela, reservadas in LEITURA_POR_COLUNA.items():
        sem_direito = sessao_restrita.scalars(
            text(
                "select attname from pg_attribute where attrelid = cast(:t as regclass) "
                "and attnum > 0 and not attisdropped "
                "and not has_column_privilege('painel_app', attrelid, attnum, 'SELECT')"
            ),
            {"t": tabela},
        ).all()
        assert sorted(sem_direito) == reservadas


def test_painel_app_nao_escreve_em_papel_nem_em_escopo(sessao_restrita):
    for tabela in ("papel", "usuario_escopo"):
        for direito in ("INSERT", "UPDATE", "DELETE"):
            assert not sessao_restrita.scalar(
                text("select has_table_privilege('painel_app', :t, :d)"),
                {"t": tabela, "d": direito},
            )


# --- Leitura para quem é do grupo, como a conta restrita (migration 0036) ---


def _provisionar_restrito(sessao_restrita, **kw):
    from app.casos_de_uso.provisionar_usuario import provisionar

    s = uuid4().hex[:8]
    kw.setdefault("entra_object_id", f"g-{s}")
    kw.setdefault("email", f"g.{s}@exemplo.invalid")
    kw.setdefault("nome", f"Grupo {s}")
    return provisionar(sessao_restrita, **kw)


def _codigo_do_papel(sessao, usuario_id):
    return sessao.execute(
        text(
            "select p.codigo from public.usuario u left join public.papel p on p.id = u.papel_id "
            "where u.id = :u"
        ),
        {"u": usuario_id},
    ).scalar()


def test_membro_do_grupo_entra_como_comum_pela_conta_restrita(sessao_restrita):
    """O primeiro login de quem é do grupo dava `permission denied` em `papel_id`."""
    u = _provisionar_restrito(sessao_restrita, membro_do_grupo=True)
    assert u.papel is not None and u.papel.codigo == "comum"
    assert _codigo_do_papel(sessao_restrita, u.id) == "comum"


def test_pre_cadastrado_do_grupo_entra_como_comum_pela_conta_restrita(sessao_restrita):
    from app.casos_de_uso.provisionar_usuario import pre_cadastrar

    s = uuid4().hex[:8]
    oid, email = f"pc-{s}", f"pc.{s}@exemplo.invalid"
    pre_cadastrar(sessao_restrita, entra_object_id=oid, email=email, nome="Pré-cadastrado")
    u = _provisionar_restrito(
        sessao_restrita, entra_object_id=oid, email=email, membro_do_grupo=True
    )
    assert u.papel is not None and u.papel.codigo == "comum"


def test_a_concessao_do_grupo_fica_na_trilha(sessao_restrita):
    u = _provisionar_restrito(sessao_restrita, membro_do_grupo=True)
    campos = (
        sessao_restrita.execute(
            text("select campo from usuario_auditoria where usuario_id = :u"), {"u": u.id}
        )
        .scalars()
        .all()
    )
    assert {"papel_id", "acesso_irrestrito"} <= set(campos)


def test_funcao_do_grupo_nao_troca_papel_nem_devolve_revogado(sessao_restrita):
    """A regra mora também no banco: só age em conta ativa que nunca teve papel."""
    concedente, alvo = _dois_usuarios(sessao_restrita)
    _conceder(sessao_restrita, alvo, concedente, papel="comum")
    concedeu = sessao_restrita.execute(
        text("select conceder_comum_ao_membro_do_grupo(:a)"), {"a": alvo}
    ).scalar()
    assert concedeu is False
    assert _codigo_do_papel(sessao_restrita, alvo) == "comum"

    sessao_restrita.execute(
        text(
            "select conceder_acesso(:a, :q, null, false, false, null, '{}'::text[], "
            "(select papel_concedido_em from usuario where id = :a))"
        ),
        {"a": alvo, "q": concedente},
    )
    concedeu = sessao_restrita.execute(
        text("select conceder_comum_ao_membro_do_grupo(:a)"), {"a": alvo}
    ).scalar()
    assert concedeu is False
    assert _codigo_do_papel(sessao_restrita, alvo) is None


@pytest.mark.parametrize(
    "funcao",
    [
        "conceder_comum_ao_membro_do_grupo(uuid)",
        "conceder_leitura_ao_membro_do_grupo(uuid)",
        "promover_superusuario_inicial(uuid, text)",
    ],
)
def test_funcao_do_grupo_nao_e_executavel_por_public(sessao_restrita, funcao):
    pode = sessao_restrita.execute(
        text("select has_function_privilege('public', :f, 'EXECUTE')"), {"f": funcao}
    ).scalar()
    assert pode is False


def test_tabela_temporaria_nao_engana_a_funcao_do_grupo(sessao_restrita):
    """Revisão do Codex: sem `pg_temp` no fim, a função leria a `usuario` temporária."""
    _, alvo = _dois_usuarios(sessao_restrita)
    sessao_restrita.execute(
        text(
            "create temp table usuario (id uuid, ativo boolean, papel_id smallint, "
            "acesso_irrestrito boolean, papel_concedido_em timestamptz) on commit drop"
        )
    )
    sessao_restrita.execute(
        text("insert into pg_temp.usuario values (:a, true, null, false, null)"), {"a": alvo}
    )
    sessao_restrita.execute(text("select conceder_comum_ao_membro_do_grupo(:a)"), {"a": alvo})
    assert _codigo_do_papel(sessao_restrita, alvo) == "comum"
    temporaria = sessao_restrita.execute(
        text("select papel_id from pg_temp.usuario where id = :a"), {"a": alvo}
    ).scalar()
    assert temporaria is None


def test_toda_funcao_com_search_path_fixo_termina_em_pg_temp(sessao_restrita):
    """Inclusive as antigas (0002, 0004, 0011...): a próxima função nasce já assim."""
    configs = sessao_restrita.execute(
        text(
            "select p.proname, c from pg_proc p "
            "  join pg_namespace n on n.oid = p.pronamespace, unnest(p.proconfig) c "
            " where n.nspname = 'public' and c like 'search_path=%'"
        )
    ).all()
    assert configs
    erradas = [nome for nome, c in configs if not c.replace(" ", "").endswith(",pg_temp")]
    assert erradas == []


def test_a_aplicacao_grava_a_governanca_do_inventario_de_ia(sessao_restrita):
    """Responsável, desativação e histórico do item gravam com os grants da 0040 (IA-6)."""
    from types import SimpleNamespace

    from app.casos_de_uso import governar_inventario_ia as governar

    autor = SimpleNamespace(id=_dois_usuarios(sessao_restrita)[0])
    chave = f"T_{uuid4().hex[:8]}"
    atual = governar._travar(sessao_restrita, chave, 0)
    governar._gravar(sessao_restrita, chave, atual, autor, responsavel_email="r@exemplo.invalid")
    governar._registrar(sessao_restrita, chave, "responsavel_definido", autor)
    atual = governar._travar(sessao_restrita, chave, 1)
    governar._gravar(sessao_restrita, chave, atual, autor, marcado_desativacao=True)
    versao = sessao_restrita.scalar(
        text("select versao from ia_agente_governanca where chave_item = :c"), {"c": chave}
    )
    assert versao == 2
    with pytest.raises(ProgrammingError, match="permission denied"), _isolado(sessao_restrita):
        sessao_restrita.execute(
            text("delete from ia_agente_evento where chave_item = :c"), {"c": chave}
        )
