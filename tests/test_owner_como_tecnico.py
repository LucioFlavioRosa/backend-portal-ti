"""O Owner do ativo segue a regra do responsável técnico (CA-366 a CA-395).

Escolhido entre as pessoas cadastradas ou digitado (nome, e-mail opcional), pelo mesmo caminho
do técnico. A edição vale para a conta cujo e-mail de login é o da pessoa, mesmo sem perfil e
mesmo quando a conta entra depois; sem e-mail, só o superusuário edita.
"""

# ruff: noqa: F811

from sqlalchemy import func, select

from app.banco.tabelas_organizacao import Pessoa
from app.dominio.politica import OWNER_SEM_EMAIL
from app.seguranca.cache_de_autorizacao import limpar_todos
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, _paisagem, cliente, ficha, sessao  # noqa: F401
from tests.test_registro_unico import _dono


def _quantas(sessao, **filtro) -> int:
    consulta = select(func.count()).select_from(Pessoa)
    for campo, valor in filtro.items():
        consulta = consulta.where(getattr(Pessoa, campo) == valor)
    return sessao.scalar(consulta)


def _digitado(sufixo: str | None = None, *, com_email: bool = True) -> dict:
    s = sufixo or apoio.sufixo()
    pessoa = {"nome": f"Dona Digitada {s}"}
    return pessoa | ({"email": f"dona.{s}@exemplo.invalid"} if com_email else {})


def _corpo_com_owner_digitado(digitada: dict) -> dict:
    corpo = apoio.corpo_do_registro(owner_informado=digitada)
    corpo["owner_id"] = None
    return corpo


def _registrar_com_owner_digitado(cliente, csrf, digitada: dict) -> dict:
    r = cliente.post("/api/ativos", json=_corpo_com_owner_digitado(digitada), headers=csrf)
    assert r.status_code == 201, r.text
    return r.json()


def _conta_comum_com_email(sessao, email: str):
    conta = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    conta.email = email
    sessao.flush()
    return conta


# -- o registro: escolher na lista de pessoas ou digitar ------------------------------------


def test_ca366_registro_com_owner_digitado_cadastra_a_pessoa_pelo_mesmo_caminho_do_tecnico(
    cliente, sessao
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    digitada = _digitado()
    corpo = _corpo_com_owner_digitado(digitada)
    previa = cliente.post("/api/registro/faltas", json=corpo, headers=csrf)
    assert (previa.status_code, previa.json()["faltas"]) == (200, [])
    assert _quantas(sessao, email=digitada["email"]) == 0

    r = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert r.status_code == 201, r.text
    criada = sessao.scalars(select(Pessoa).where(Pessoa.email == digitada["email"])).one()
    assert criada.nome == digitada["nome"]
    assert criada.criado_por is not None
    assert r.json()["paisagem"]["owner_id"] == str(criada.id)
    assert r.json()["paisagem"]["owner_nome"] == digitada["nome"]


def test_ca366_o_mesmo_owner_digitado_com_o_email_em_outra_caixa_reaproveita_a_pessoa(
    cliente, sessao
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    digitada = _digitado()
    primeira = _registrar_com_owner_digitado(cliente, csrf, digitada)
    outra = _registrar_com_owner_digitado(
        cliente, csrf, {"nome": "Outro Nome", "email": f" {digitada['email'].upper()} "}
    )
    assert outra["paisagem"]["owner_id"] == primeira["paisagem"]["owner_id"]
    assert _quantas(sessao, email=digitada["email"]) == 1


def test_ca367_owner_digitado_so_pelo_nome_entra_sem_email_e_o_nome_sem_acento_reaproveita(
    cliente, sessao
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    s = apoio.sufixo()
    primeira = _registrar_com_owner_digitado(cliente, csrf, {"nome": f"José {s}"})
    segunda = _registrar_com_owner_digitado(cliente, csrf, {"nome": f"jose {s}".upper()})
    assert primeira["paisagem"]["owner_id"] == segunda["paisagem"]["owner_id"]
    criada = sessao.get(Pessoa, primeira["paisagem"]["owner_id"])
    assert criada.email is None
    assert _quantas(sessao, nome=f"José {s}") == 1


def test_ca367_nome_igual_ao_de_quem_tem_email_nao_e_a_mesma_pessoa(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    com_email = apoio.pessoa(sessao)
    ficha = _registrar_com_owner_digitado(cliente, csrf, {"nome": com_email.nome})
    assert ficha["paisagem"]["owner_id"] != str(com_email.id)


def test_ca368_qualquer_pessoa_cadastrada_e_owner_mesmo_sem_conta_nem_perfil_nem_email(
    cliente, sessao
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    sem_conta = apoio.pessoa(sessao)
    sem_email = apoio.pessoa(sessao, email=None)
    de_comum = apoio.pessoa(sessao, usuario=apoio.usuario_com_papel(sessao, "comum"))
    for pessoa in (sem_conta, sem_email, de_comum):
        corpo = apoio.corpo_do_registro(owner_id=str(pessoa.id))
        r = cliente.post("/api/ativos", json=corpo, headers=csrf)
        assert r.status_code == 201, r.text
        assert r.json()["paisagem"]["owner_id"] == str(pessoa.id)


def test_ca368_owner_que_nao_existe_e_422_com_o_campo_owner(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(owner_id="00000000-0000-0000-0000-0000000000ff")
    previa = cliente.post("/api/registro/faltas", json=corpo, headers=csrf)
    envio = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert envio.status_code == 422, envio.text
    assert envio.json()["campo"] == "owner"
    assert previa.json()["faltas"][0]["campo"] == "owner"


def test_ca369_owner_pela_lista_e_pelo_nome_juntos_e_422_na_previa_e_no_envio(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(owner_informado=_digitado())
    previa = cliente.post("/api/registro/faltas", json=corpo, headers=csrf)
    envio = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert envio.status_code == 422, envio.text
    assert envio.json()["campo"] == "owner"
    assert previa.json()["faltas"][0]["detalhe"] == envio.json()["detalhe"]


def test_ca369_e_mail_invalido_do_owner_digitado_e_422_com_o_campo(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = _corpo_com_owner_digitado({"nome": "Fulano", "email": "sem-arroba"})
    antes = _quantas(sessao)
    r = cliente.post("/api/ativos", json=corpo, headers=csrf)
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "owner_informado.email"
    assert _quantas(sessao) == antes


def test_ca385_sem_owner_o_superusuario_recebe_a_falta_e_nada_se_grava(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro()
    corpo.pop("owner_id")
    previa = cliente.post("/api/registro/faltas", json=corpo, headers=csrf)
    assert [f["campo"] for f in previa.json()["faltas"]] == ["owner"]
    assert cliente.post("/api/ativos", json=corpo, headers=csrf).status_code == 422


# -- o perfil Owner segue registrando em nome próprio --------------------------------------


def test_ca386_o_perfil_owner_registra_em_nome_proprio_e_nao_digita_outro_owner(cliente, sessao):
    dono, pessoa_do_dono = _dono(cliente, sessao)
    digitado = apoio.corpo_do_registro(owner_informado=_digitado())
    digitado.pop("owner_id")
    outra_pessoa = apoio.corpo_do_registro(owner_id=str(apoio.pessoa(sessao).id))
    for corpo in (digitado, outra_pessoa):
        previa = cliente.post("/api/registro/faltas", json=corpo, headers=dono)
        envio = cliente.post("/api/ativos", json=corpo, headers=dono)
        assert envio.status_code == 422, envio.text
        assert envio.json()["campo"] == "owner"
        assert previa.json()["faltas"][0]["campo"] == "owner"
    sem_owner = apoio.corpo_do_registro()
    sem_owner.pop("owner_id")
    r = cliente.post("/api/ativos", json=sem_owner, headers=dono)
    assert r.status_code == 201, r.text
    assert r.json()["paisagem"]["owner_id"] == str(pessoa_do_dono.id)


# -- trocar o Owner depois: PATCH /paisagem e PUT /registro --------------------------------


def test_ca387_o_superusuario_troca_o_owner_por_um_digitado_na_paisagem_e_no_registro(
    cliente, sessao, ficha
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    digitada = _digitado()
    r = _paisagem(cliente, csrf, ficha, owner_informado=digitada)
    assert r.status_code == 200, r.text
    criada = sessao.scalars(select(Pessoa).where(Pessoa.email == digitada["email"])).one()
    assert r.json()["paisagem"]["owner_id"] == str(criada.id)

    outra = _digitado()
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/registro",
        json={"versao": r.json()["versao"], "owner_informado": outra},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    nova = sessao.scalars(select(Pessoa).where(Pessoa.email == outra["email"])).one()
    assert r.json()["paisagem"]["owner_id"] == str(nova.id)


def test_ca387_so_o_superusuario_troca_o_owner_inclusive_digitado(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    digitada = _digitado()
    atual = _paisagem(cliente, csrf, ficha, owner_informado=digitada).json()
    dona = sessao.scalars(select(Pessoa).where(Pessoa.email == digitada["email"])).one()
    csrf_da_dona = apoio.entra(cliente, _conta_comum_com_email(sessao, dona.email))
    nome = _digitado()

    r = _paisagem(cliente, csrf_da_dona, atual, owner_informado=nome)

    assert r.status_code == 403, r.text
    assert _quantas(sessao, email=nome["email"]) == 0


def test_ca387_nao_se_tira_o_owner_pela_paisagem(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _paisagem(cliente, csrf, ficha, owner_id=None)
    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "owner"


# -- quem edita: a conta cujo e-mail de login é o e-mail da pessoa -------------------------


def test_ca388_o_owner_digitado_com_email_edita_ao_entrar_depois_sem_perfil_concedido(
    cliente, sessao
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    digitada = _digitado()
    ficha = _registrar_com_owner_digitado(cliente, csrf, digitada)
    dona = sessao.scalars(select(Pessoa).where(Pessoa.email == digitada["email"])).one()
    assert dona.usuario_id is None

    # A conta entra depois, com o e-mail em outra caixa, e só tem o perfil Comum.
    conta = _conta_comum_com_email(sessao, digitada["email"].upper())
    csrf_da_dona = apoio.entra(cliente, conta)

    r = _paisagem(cliente, csrf_da_dona, ficha, descricao="Editada pela Owner digitada")
    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["descricao"] == "Editada pela Owner digitada"
    r = cliente.put(
        f"/api/ativos/{ficha['id']}/registro",
        json={"versao": r.json()["versao"], "familia": "Pela Owner"},
        headers=csrf_da_dona,
    )
    assert r.status_code == 200, r.text
    assert r.json()["permissoes"]["editar_ficha"] is True


def test_ca388_a_pessoa_escolhida_da_lista_edita_pelo_email_mesmo_sem_conta_ligada(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    conta = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    cadastrada = apoio.pessoa(sessao, email=conta.email.upper())
    ficha = apoio.registrar(cliente, csrf, owner_id=str(cadastrada.id))
    assert cadastrada.usuario_id is None

    r = _paisagem(cliente, apoio.entra(cliente, conta), ficha, descricao="Pela conta do e-mail")

    assert r.status_code == 200, r.text


def test_ca389_outra_conta_nao_edita_o_ativo_da_owner_digitada(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _registrar_com_owner_digitado(cliente, csrf, _digitado())
    for papel in ("comum", "owner"):
        outra = apoio.entra_com_papel(cliente, sessao, papel, irrestrito=False)
        r = _paisagem(cliente, outra, ficha, descricao="Tentativa de outra conta")
        assert r.status_code == 403, (papel, r.text)
        assert "Só o Owner deste ativo" in r.json()["detalhe"]


def test_ca389_homonimo_nao_edita_so_o_nome_nao_liga_a_conta(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    digitada = _digitado()
    ficha = _registrar_com_owner_digitado(cliente, csrf, digitada)
    homonima = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    homonima.nome = digitada["nome"]
    sessao.flush()
    r = _paisagem(cliente, apoio.entra(cliente, homonima), ficha, descricao="Pelo nome")
    assert r.status_code == 403, r.text


def test_ca390_o_e_mail_digitado_de_outra_pessoa_reaproveita_o_cadastro_sem_ligar_conta_nova(
    cliente, sessao
):
    """Digitar o e-mail de quem já está no cadastro não cria nem religa pessoa: o Owner é ela."""
    csrf = apoio.entra_com_papel(cliente, sessao)
    dona_da_conta = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    cadastrada = apoio.pessoa(sessao, usuario=dona_da_conta)
    antes = (cadastrada.nome, cadastrada.email, cadastrada.usuario_id)
    ficha = _registrar_com_owner_digitado(
        cliente, csrf, {"nome": "Nome Diferente", "email": cadastrada.email.upper()}
    )
    assert ficha["paisagem"]["owner_id"] == str(cadastrada.id)
    sessao.expire_all()
    depois = sessao.get(Pessoa, cadastrada.id)
    assert (depois.nome, depois.email, depois.usuario_id) == antes
    assert depois.usuario_id == dona_da_conta.id
    assert _quantas(sessao, email=cadastrada.email) == 1
    r = _paisagem(cliente, apoio.entra(cliente, dona_da_conta), ficha, descricao="Da dona")
    assert r.status_code == 200, r.text
    intrusa = apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
    assert _paisagem(cliente, intrusa, ficha, descricao="Da intrusa").status_code == 403


def test_ca391_o_e_mail_e_unico_no_cadastro_de_pessoas(cliente, sessao):
    apoio.pessoa(sessao, email="unico@exemplo.invalid")
    import pytest
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        apoio.pessoa(sessao, email="UNICO@exemplo.invalid")


# -- Owner sem e-mail: só o superusuário edita, e isso é pendência, nunca trava -------------


def test_ca392_owner_sem_email_so_o_superusuario_edita_e_a_ficha_avisa(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    s = apoio.sufixo()
    digitada = _digitado(s, com_email=False)
    ficha = _registrar_com_owner_digitado(cliente, csrf, digitada)

    avisos = [p for p in ficha["pendencias"] if p["chave"] == "owner_sem_email"]
    assert [(p["tipo"], p["texto"], p["campo"]) for p in avisos] == [
        ("aviso", OWNER_SEM_EMAIL, "owner")
    ]

    for papel in ("comum", "owner"):
        outra = apoio.entra_com_papel(cliente, sessao, papel, irrestrito=False)
        assert _paisagem(cliente, outra, ficha, descricao="Sem e-mail").status_code == 403, papel
    csrf = apoio.entra_com_papel(cliente, sessao)
    assert _paisagem(cliente, csrf, ficha, descricao="Pelo superusuário").status_code == 200


def test_ca392_o_aviso_some_quando_a_pessoa_tem_email_e_nao_trava_o_salvar(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    sem_email = apoio.pessoa(sessao, email=None)
    ficha = apoio.registrar(cliente, csrf, owner_id=str(sem_email.id))
    chaves = {p["chave"] for p in ficha["pendencias"]}
    assert "owner_sem_email" in chaves

    salvo = _paisagem(cliente, csrf, ficha, descricao="Salva com a pendência de Owner")
    assert salvo.status_code == 200, salvo.text

    com_email = apoio.pessoa(sessao)
    trocado = _paisagem(cliente, csrf, salvo.json(), owner_id=str(com_email.id))
    assert trocado.status_code == 200, trocado.text
    assert "owner_sem_email" not in {p["chave"] for p in trocado.json()["pendencias"]}


def test_ca393_a_pre_checagem_traz_o_aviso_do_owner_sem_email_sem_faltas(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    sem = _corpo_com_owner_digitado(_digitado(com_email=False))
    com = _corpo_com_owner_digitado(_digitado())
    r_sem = cliente.post("/api/registro/faltas", json=sem, headers=csrf)
    r_com = cliente.post("/api/registro/faltas", json=com, headers=csrf)
    assert r_sem.json()["faltas"] == [] and r_com.json()["faltas"] == []
    assert [(a["campo"], a["detalhe"]) for a in r_sem.json()["avisos"]] == [
        ("owner", OWNER_SEM_EMAIL)
    ]
    assert r_com.json()["avisos"] == []
    assert cliente.post("/api/ativos", json=sem, headers=csrf).status_code == 201


def test_ca393_a_pre_checagem_da_edicao_traz_o_aviso_e_nao_bloqueia(cliente, sessao, ficha):
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = cliente.post(
        f"/api/ativos/{ficha['id']}/registro/faltas",
        json={"versao": ficha["versao"], "owner_informado": _digitado(com_email=False)},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    assert r.json()["faltas"] == []
    assert [a["detalhe"] for a in r.json()["avisos"]] == [OWNER_SEM_EMAIL]


def test_ca394_quem_so_le_continua_so_lendo(cliente, sessao, ficha):
    """O comum sem relação com o ativo não edita nem como técnico nem como negócio."""
    comum = apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
    r = _paisagem(cliente, comum, ficha, descricao="Não é meu")
    assert r.status_code == 403, r.text
    r = _paisagem(cliente, comum, ficha, owner_informado=_digitado())
    assert r.status_code == 403, r.text


def test_ca395_a_ficha_mostra_a_edicao_ao_owner_do_ativo_por_e_mail(cliente, sessao):
    csrf = apoio.entra_com_papel(cliente, sessao)
    digitada = _digitado()
    ficha = _registrar_com_owner_digitado(cliente, csrf, digitada)
    conta = _conta_comum_com_email(sessao, digitada["email"])
    apoio.entra(cliente, conta)
    r = cliente.get(f"/api/ativos/{ficha['id']}")
    assert r.status_code == 200, r.text
    assert r.json()["permissoes"]["editar_ficha"] is True


# -- uma fonte so por pessoa: a conta ligada, ou o e-mail na primeira vez e a ligacao grava ----


def _ficha_com_owner(cliente, sessao, pessoa):
    csrf = apoio.entra_com_papel(cliente, sessao)
    return apoio.registrar(cliente, csrf, owner_id=str(pessoa.id))


def test_ca396_o_primeiro_casamento_pelo_email_grava_a_ligacao_e_o_direito_nao_se_move(
    cliente, sessao
):
    digitada = _digitado()
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _registrar_com_owner_digitado(cliente, csrf, digitada)
    dona = sessao.scalars(select(Pessoa).where(Pessoa.email == digitada["email"])).one()
    conta = _conta_comum_com_email(sessao, digitada["email"])
    assert dona.usuario_id is None

    r = cliente.get(f"/api/ativos/{ficha['id']}", headers=apoio.entra(cliente, conta))

    assert r.json()["permissoes"]["editar_ficha"] is True
    sessao.expire_all()
    assert sessao.get(Pessoa, dona.id).usuario_id == conta.id
    # O e-mail da conta muda e outra conta recebe o e-mail antigo: o direito fica com a ligada.
    conta.email = f"novo.{apoio.sufixo()}@exemplo.invalid"
    herdeira = _conta_comum_com_email(sessao, digitada["email"])
    sessao.flush()
    limpar_todos()
    assert (
        _paisagem(
            cliente, apoio.entra(cliente, herdeira), ficha, descricao="Da herdeira"
        ).status_code
        == 403
    )
    assert (
        _paisagem(cliente, apoio.entra(cliente, conta), ficha, descricao="Da ligada").status_code
        == 200
    )


def test_ca397_pessoa_ligada_so_a_conta_ligada_edita_com_outro_email_ou_sem_email(cliente, sessao):
    a = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    b = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    for email in (None, f"outro.{apoio.sufixo()}@exemplo.invalid", b.email):
        pessoa = apoio.pessoa(sessao, usuario=a, email=email)
        ficha = _ficha_com_owner(cliente, sessao, pessoa)
        assert (
            _paisagem(cliente, apoio.entra(cliente, a), ficha, descricao="Da conta a").status_code
            == 200
        )
        assert (
            _paisagem(cliente, apoio.entra(cliente, b), ficha, descricao="Da conta b").status_code
            == 403
        )
        assert "owner_sem_email" not in {p["chave"] for p in ficha["pendencias"]}
        pessoa.usuario_id = None
        sessao.flush()
        sessao.get(Pessoa, pessoa.id).email = f"liberado.{apoio.sufixo()}@exemplo.invalid"


def test_ca398_conta_ja_ligada_a_outra_pessoa_nao_casa_pelo_email(cliente, sessao):
    conta = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    apoio.pessoa(sessao, usuario=conta, email=f"antigo.{apoio.sufixo()}@exemplo.invalid")
    sem_ligacao = apoio.pessoa(sessao, email=conta.email.upper())
    ficha = _ficha_com_owner(cliente, sessao, sem_ligacao)

    r = _paisagem(cliente, apoio.entra(cliente, conta), ficha, descricao="pelo e-mail")

    assert r.status_code == 403, r.text
    sessao.expire_all()
    assert sessao.get(Pessoa, sem_ligacao.id).usuario_id is None
