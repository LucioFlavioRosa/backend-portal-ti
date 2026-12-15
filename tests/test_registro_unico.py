"""Registro em fluxo único: `POST /api/ativos` com os blocos da ficha, pela API e com banco."""

from uuid import uuid4

import pytest
from sqlalchemy import func, select, text

from app.banco.tabelas_ativos import Ativo, AtivoEvento, Resposta, Triagem
from app.casos_de_uso import provisionar_usuario, registrar_ativo, registrar_ativo_completo
from app.casos_de_uso.editar_paisagem import SO_O_SUPERUSUARIO_CADASTRA_PESSOA, editar_paisagem
from app.casos_de_uso.registrar_ativo_completo import CAMPOS_DA_PAISAGEM_NO_REGISTRO
from app.dominio.dependencias import SEM_DADOS_COM_INTEGRACAO
from app.dominio.derivados import origens_da_triagem
from app.dominio.registro_completo import (
    LIGACAO_SEM_SENTIDO,
    PERGUNTA_REPETIDA,
    PLATAFORMA_COMO_RESPOSTA,
)
from app.esquemas.ativos import PaisagemEdicao, RegistroDeAtivo
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401


def _ativos(s) -> int:
    return s.scalar(select(func.count()).select_from(Ativo))


@pytest.mark.parametrize(
    ("ajustes", "frase"),
    [
        (
            {"respostas_da_ficha": [{"pergunta_id": "o2"}, {"pergunta_id": "o2"}]},
            PERGUNTA_REPETIDA,
        ),
        (
            {"respostas_da_ficha": [{"pergunta_id": "a3", "valor": "Power Automate"}]},
            PLATAFORMA_COMO_RESPOSTA,
        ),
        ({"ligacoes": [{"sentido": "depende", "destino_id": str(uuid4())}]}, LIGACAO_SEM_SENTIDO),
        (
            {"sem_dados": True, "ligacoes": [{"sentido": "envia", "destino_externo": "ERP"}]},
            SEM_DADOS_COM_INTEGRACAO,
        ),
    ],
    ids=["pergunta-repetida", "a3-ru-p8", "sentido-invalido", "sem-dados-com-ligacao"],
)
def test_ca211_o_corpo_e_conferido_antes_de_gravar(cliente, sessao, ajustes, frase):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    antes = _ativos(sessao)

    r = cliente.post("/api/ativos", json=apoio.corpo_do_registro(**ajustes), headers=csrf)

    assert r.status_code == 422, r.text
    assert r.json()["detalhe"] == frase
    assert _ativos(sessao) == antes


INTERMEDIARIA = ["nao", "sim", "sim", "nao"]


def _perguntas(ficha) -> dict:
    return {p["id"]: p for c in ficha["camadas"] for p in c["perguntas"]}


def test_ca201_registro_completo_grava_tudo_e_a_ficha_devolve(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id)
    negocio = apoio.pessoa(sessao)
    outro = apoio.registrar(cliente, csrf)

    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            triagem=INTERMEDIARIA,
            torre_id=t.id,
            n2_id=n2.id,
            criticidade="Média",
            tolerancia="Até 1 dia",
            cmdb_codigo="CI0001",
            acesso_suporte_url="https://servicos.exemplo.invalid/pedir",
            responsavel_negocio_id=str(negocio.id),
            respostas_da_ficha=[
                {"pergunta_id": "s4", "valor": "SSO pelo Microsoft Entra ID"},
                {"pergunta_id": "o2", "valor": "Equipe interna da Aegea"},
            ],
            ligacoes=[
                {"sentido": "envia", "destino_id": outro["id"], "meio": "API / webservice"},
                {"sentido": "recebe", "destino_externo": "ERP da matriz", "observacao": "pedidos"},
            ],
        ),
        headers=csrf,
    )

    assert r.status_code == 201, r.text
    f = r.json()
    p = f["paisagem"]
    assert (p["n2_id"], p["criticidade"], p["tolerancia"]) == (n2.id, "Média", "Até 1 dia")
    assert (p["cmdb_codigo"], p["responsavel_negocio_id"]) == ("CI0001", str(negocio.id))
    assert p["acesso_suporte_url"] == "https://servicos.exemplo.invalid/pedir"
    perguntas = _perguntas(f)
    assert perguntas["s4"]["resposta"] == "SSO pelo Microsoft Entra ID"
    assert perguntas["o2"]["resposta"] == "Equipe interna da Aegea"
    d = f["dependencias"]
    assert [(x["origem_id"], x["destino_id"], x["meio"]) for x in d["envia"]] == [
        (f["id"], outro["id"], "API / webservice")
    ]
    assert [
        (x["destino_externo"], x["sentido_externo"], x["observacao"]) for x in d["externos"]
    ] == [("ERP da matriz", "recebe", "pedidos")]
    assert cliente.get(f"/api/ativos/{f['id']}").json() == f


#: As tabelas que o registro completo toca: nenhuma ganha linha quando ele é recusado.
TABELAS_DO_REGISTRO = (
    "ativo",
    "pessoa",
    "resposta",
    "dependencia",
    "ativo_evento",
    "triagem",
    "ativo_funcao",
    "ativo_hospedagem",
    "ativo_auditoria",
)
QUEM_E_A_TI = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"}


def _linhas(s) -> dict[str, int]:
    return {
        t: s.execute(text(f"select count(*) from {t}")).scalar_one() for t in TABELAS_DO_REGISTRO
    }


def _dono(cliente, sessao):  # noqa: F811
    """Uma pessoa com o perfil Owner e acesso restrito: ela registra (CA-280).

    Returns:
        Os cabeçalhos da sessão dela e a pessoa ligada à conta, para ser o Owner escolhido.
    """
    u = apoio.usuario_com_papel(sessao, "owner", irrestrito=False)
    p = apoio.pessoa(sessao, usuario=u)
    return apoio.entra(cliente, u), p


def _dono_comum(cliente, sessao, _csrf=None):  # noqa: F811
    """Os cabeçalhos de quem tem o perfil Owner sem ser superusuário (`_dono`)."""
    return _dono(cliente, sessao)[0]


def _falha(caso, sessao):  # noqa: F811
    """O corpo de cada falha da lista do CA-202, com o código esperado."""
    outra = apoio.torre(sessao)
    pessoa_nova = {"nome": "Pessoa Nova", "email": f"nova{apoio.sufixo()}@exemplo.invalid"}
    inexistente = [{"sentido": "envia", "destino_id": str(uuid4())}]
    return {
        "n2-de-outra-torre": (
            {"torre_id": apoio.torre(sessao).id, "n2_id": apoio.n2(sessao, outra.id).id},
            422,
        ),
        "criticidade-fora-do-dicionario": ({"criticidade": "Altíssima"}, 422),
        "url-com-credencial": (
            {"acesso_suporte_url": "https://fulano:segredo@exemplo.invalid/pedir"},
            422,
        ),
        "pergunta-dispensada": (
            {
                "respostas_do_registro": QUEM_E_A_TI,
                "respostas_da_ficha": [{"pergunta_id": "o3", "valor": "Sim"}],
            },
            422,
        ),
        "valor-fora-das-opcoes": (
            {"respostas_da_ficha": [{"pergunta_id": "o2", "valor": "Qualquer equipe"}]},
            422,
        ),
        "ligacao-externa-sem-sentido": ({"ligacoes": [{"destino_externo": "ERP"}]}, 422),
        "ligacao-com-ativo-inexistente": ({"ligacoes": inexistente}, 422),
        "pessoa-nova-e-depois-ligacao-inexistente": (
            {"responsavel_negocio_informado": pessoa_nova, "ligacoes": inexistente},
            422,
        ),
        "pergunta-que-nao-existe": ({"respostas_da_ficha": [{"pergunta_id": "zz9"}]}, 404),
        "resposta-valida-e-depois-ligacao-inexistente": (
            {
                "criticidade": "Média",
                "respostas_da_ficha": [{"pergunta_id": "o2", "valor": "Equipe interna da Aegea"}],
                "ligacoes": inexistente,
            },
            422,
        ),
    }[caso]


@pytest.mark.parametrize(
    "caso",
    [
        "n2-de-outra-torre",
        "criticidade-fora-do-dicionario",
        "url-com-credencial",
        "pergunta-dispensada",
        "valor-fora-das-opcoes",
        "ligacao-externa-sem-sentido",
        "ligacao-com-ativo-inexistente",
        "pessoa-nova-e-depois-ligacao-inexistente",
        "pergunta-que-nao-existe",
        "resposta-valida-e-depois-ligacao-inexistente",
    ],
)
def test_ca202_falha_em_qualquer_bloco_nao_deixa_nada_gravado(cliente, sessao, caso):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ajustes, codigo = _falha(caso, sessao)
    corpo = apoio.corpo_do_registro(**ajustes)
    antes = _linhas(sessao)

    r = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert r.status_code == codigo, r.text
    assert _linhas(sessao) == antes


@pytest.mark.usefixtures("catalogo_antes_da_0042")
def test_ca202_ca208_pergunta_restrita_por_quem_nao_tem_o_papel_e_403_sem_gravar(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    dono = _dono_comum(cliente, sessao, apoio.entra_com_papel(cliente, sessao))
    corpo = apoio.corpo_do_registro(
        owner_id=None, respostas_da_ficha=[{"pergunta_id": "o10", "valor": "CC 4100"}]
    )
    antes = _linhas(sessao)

    r = cliente.post("/api/ativos", json=corpo, headers=dono)

    assert r.status_code == 403, r.text
    assert _linhas(sessao) == antes


def _individual(cliente, csrf, a, rota, corpo):  # noqa: F811
    """O mesmo pedido pela rota de cada bloco, no ativo `a` já registrado."""
    atual = cliente.get(f"/api/ativos/{a['id']}").json()
    if rota == "paisagem":
        return cliente.patch(
            f"/api/ativos/{a['id']}/paisagem",
            json={"versao": atual["versao"], **corpo},
            headers=csrf,
        )
    if rota == "dependencias":
        return cliente.put(
            f"/api/ativos/{a['id']}/dependencias",
            json={"versao": atual["versao"], **corpo},
            headers=csrf,
        )
    pergunta, valor = corpo
    return cliente.put(
        f"/api/ativos/{a['id']}/respostas/{pergunta}",
        json={"valor": valor, "nao_sei": False, "versao": 0},
        headers=csrf,
    )


@pytest.mark.parametrize(
    "caso",
    [
        "criticidade-fora-do-dicionario",
        "url-com-credencial",
        "valor-fora-das-opcoes",
        "pergunta-dispensada",
        "ligacao-externa-sem-sentido",
        "ligacao-com-ativo-inexistente",
    ],
)
def test_ca204_o_mesmo_erro_tem_o_mesmo_codigo_e_a_mesma_frase(cliente, sessao, caso):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf, respostas_do_registro=QUEM_E_A_TI)
    inexistente = str(uuid4())
    individual, completo = {
        "criticidade-fora-do-dicionario": (
            ("paisagem", {"criticidade": "Altíssima"}),
            {"criticidade": "Altíssima"},
        ),
        "url-com-credencial": (
            ("paisagem", {"acesso_suporte_url": "https://fulano:segredo@exemplo.invalid"}),
            {"acesso_suporte_url": "https://fulano:segredo@exemplo.invalid"},
        ),
        "valor-fora-das-opcoes": (
            ("respostas", ("o2", "Qualquer equipe")),
            {"respostas_da_ficha": [{"pergunta_id": "o2", "valor": "Qualquer equipe"}]},
        ),
        "pergunta-dispensada": (
            ("respostas", ("o3", "Sim")),
            {
                "respostas_do_registro": QUEM_E_A_TI,
                "respostas_da_ficha": [{"pergunta_id": "o3", "valor": "Sim"}],
            },
        ),
        "ligacao-externa-sem-sentido": (
            (
                "dependencias",
                {"ligacoes": [{"tipo": "dados", "origem_id": a["id"], "destino_externo": "ERP"}]},
            ),
            {"ligacoes": [{"destino_externo": "ERP"}]},
        ),
        "ligacao-com-ativo-inexistente": (
            (
                "dependencias",
                {"ligacoes": [{"tipo": "dados", "origem_id": a["id"], "destino_id": inexistente}]},
            ),
            {"ligacoes": [{"sentido": "envia", "destino_id": inexistente}]},
        ),
    }[caso]

    pela_rota = _individual(cliente, csrf, a, *individual)
    pelo_registro = cliente.post(
        "/api/ativos", json=apoio.corpo_do_registro(**completo), headers=csrf
    )

    assert pela_rota.status_code == pelo_registro.status_code == 422, pelo_registro.text
    assert pela_rota.json()["detalhe"] == pelo_registro.json()["detalhe"]


def test_ca205_campo_de_natureza_no_corpo_e_ignorado_e_vale_a_do_funil(cliente, sessao):  # noqa: F811
    # RU-P3: hoje o corpo ignora campo desconhecido (P82); o pacote supunha recusa.
    csrf = apoio.entra_com_papel(cliente, sessao)
    sem = apoio.registrar(cliente, csrf)

    com = apoio.registrar(cliente, csrf, natureza="dados", respostas_da_ficha=[])

    assert com["classificacao"]["natureza"] == sem["classificacao"]["natureza"] != "dados"


def test_ca206_origens_autor_e_criticidade_informada(cliente, sessao):  # noqa: F811
    u = apoio.usuario_com_papel(sessao, "superusuario")
    csrf = apoio.entra(cliente, u)
    triagem = ["sim", "sim", "sim", "nao"]

    f = apoio.registrar(
        cliente,
        csrf,
        triagem=triagem,
        criticidade="Média",
        tolerancia="Até 1 dia",
        respostas_da_ficha=[{"pergunta_id": "o2", "valor": "Equipe interna da Aegea"}],
    )

    o2 = sessao.get(Resposta, (f["id"], "o2"))
    assert (o2.origem, o2.respondida_por) == ("declarada", u.id)
    t = sessao.scalars(select(Triagem).where(Triagem.ativo_id == f["id"])).one()
    assert t.origens == origens_da_triagem(triagem, f["paisagem"]["hospedagens"])
    # A triagem profunda propõe "Alta"; a criticidade que a pessoa informou fica.
    assert (f["paisagem"]["criticidade"], f["paisagem"]["criticidade_origem"]) == (
        "Média",
        "Plataforma",
    )
    gravadas = sessao.scalars(select(Resposta).where(Resposta.ativo_id == f["id"])).all()
    assert {r.pergunta_id for r in gravadas if r.origem == "declarada"} == {"o2"}
    assert {r.origem for r in gravadas if r.pergunta_id != "o2"} <= {"derivada"}


def test_ca207_ca280_perfil_owner_registra_completo_e_comum_nao(cliente, sessao):  # noqa: F811
    """O Owner registra a ficha inteira em nome próprio; o comum leva 403."""
    super_ = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    corpo = apoio.corpo_do_registro(
        owner_id=None,
        torre_id=t.id,
        n2_id=apoio.n2(sessao, t.id).id,
        criticidade="Média",
        respostas_da_ficha=[{"pergunta_id": "o2", "valor": "Equipe interna da Aegea"}],
    )
    dono = _dono_comum(cliente, sessao, super_)

    assert cliente.post("/api/ativos", json=corpo, headers=dono).status_code == 201

    sem_ativo = apoio.entra_com_papel(cliente, sessao, "comum", irrestrito=False)
    corpo = apoio.corpo_do_registro()
    antes = _linhas(sessao)
    r = cliente.post("/api/ativos", json=corpo, headers=sem_ativo)
    assert r.status_code == 403, r.text
    assert _linhas(sessao) == antes


def test_ca207_responsavel_de_negocio_novo_por_quem_nao_e_superusuario_e_403(cliente, sessao):  # noqa: F811
    dono = _dono_comum(cliente, sessao, apoio.entra_com_papel(cliente, sessao))
    # D20: a pessoa vem da lista: uma conta do portal ainda sem cadastro de pessoa.
    conta = apoio.usuario_com_papel(sessao, "comum", irrestrito=False)
    corpo = apoio.corpo_do_registro(
        owner_id=None,
        responsavel_negocio_informado={"nome": conta.nome, "email": conta.email},
    )
    antes = _linhas(sessao)

    r = cliente.post("/api/ativos", json=corpo, headers=dono)

    assert r.status_code == 403, r.text
    assert r.json()["detalhe"] == SO_O_SUPERUSUARIO_CADASTRA_PESSOA
    assert _linhas(sessao) == antes


def test_ca209_nasce_nunca_aprovado_sem_quebra_de_selo_e_com_registrado(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    outro = apoio.registrar(cliente, csrf)
    t = apoio.torre(sessao)

    f = apoio.registrar(
        cliente,
        csrf,
        torre_id=t.id,
        n2_id=apoio.n2(sessao, t.id).id,
        criticidade="Alta",
        tolerancia="Até 4 horas",
        respostas_da_ficha=[{"pergunta_id": "o2", "valor": "Equipe interna da Aegea"}],
        ligacoes=[{"sentido": "envia", "destino_id": outro["id"]}],
    )

    assert (f["selo"]["estado"], f["selo"]["motivos"]) == ("nunca", [])
    eventos = sessao.scalars(select(AtivoEvento.tipo).where(AtivoEvento.ativo_id == f["id"])).all()
    assert "registrado" in eventos
    assert "selo_quebrado" not in eventos
    # RU-P5: o evento `registrado` e as linhas da trilha de cada campo gravado; nada por bloco.
    itens = cliente.get(f"/api/ativos/{f['id']}/historico").json()
    assert {i["tipo"] for i in itens} == {"registrado", "resposta", "alteracao"}
    campos = {i.get("campo") for i in itens}
    assert {"o2", "criticidade", "tolerancia", "n2_id", "dados", "insert"} <= campos


@pytest.mark.parametrize("ordem", [["o2", "s4"], ["s4", "o2"]])
def test_ca210_sso_pelo_entra_e_ligacoes_de_dados_convivem(cliente, sessao, ordem):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    outro = apoio.registrar(cliente, csrf)
    # Com o provedor no inventário, a s4 também vira ligação (`ligacoes_por_resposta`).
    entra = apoio.registrar(cliente, csrf, nome="Microsoft Entra ID", instancia_propria=True)
    valores = {"s4": "SSO pelo Microsoft Entra ID", "o2": "Equipe interna da Aegea"}

    f = apoio.registrar(
        cliente,
        csrf,
        triagem=INTERMEDIARIA,
        respostas_da_ficha=[{"pergunta_id": p, "valor": valores[p]} for p in ordem],
        ligacoes=[{"sentido": "recebe", "destino_id": outro["id"]}],
    )

    assert _perguntas(f)["s4"]["resposta"] == "SSO pelo Microsoft Entra ID"
    assert [(x["origem_id"], x["destino_id"]) for x in f["dependencias"]["recebe"]] == [
        (outro["id"], f["id"])
    ]
    assert [x["origem_id"] for x in f["dependencias"]["depende_de"]] == [entra["id"]]


def _sem_identidade(ficha, id_, nome, codigo):
    """A ficha sem o que muda de um registro para outro: id, nome, código e carimbos de hora."""

    def limpar(x):
        if isinstance(x, dict):
            return {k: limpar(v) for k, v in x.items() if not k.endswith("_em")}
        if isinstance(x, list):
            return [limpar(v) for v in x]
        if isinstance(x, str):
            return x.replace(id_, "ID").replace(nome, "NOME").replace(codigo, "CODIGO")
        return x

    return limpar(ficha.model_dump(mode="json"))


@pytest.mark.parametrize("triagem", [None, INTERMEDIARIA, ["sim", "sim", "sim", "nao"]])
def test_ca203_o_corpo_de_hoje_da_a_mesma_ficha_pelo_registro_completo(sessao, triagem):  # noqa: F811
    autor = provisionar_usuario.carregar(sessao, apoio.usuario_com_papel(sessao, "superusuario").id)
    ajustes = {"triagem": triagem} if triagem else {}
    corpo = apoio.corpo_do_registro(_sessao=sessao, **ajustes)
    hoje = RegistroDeAtivo.model_validate(corpo)
    completo = RegistroDeAtivo.model_validate(corpo | {"nome": f"Sistema {apoio.sufixo()}"})

    # O corpo traz os dados que o modal pergunta: `registrar` grava a identificação e a
    # classificação, e a paisagem grava o resto, como o registro completo faz por dentro.
    registrado = registrar_ativo.registrar(sessao, hoje, autor, depois=lambda _s, x, _a: x)
    paisagem = {c: corpo[c] for c in CAMPOS_DA_PAISAGEM_NO_REGISTRO if c in corpo}
    a = editar_paisagem(
        sessao, registrado.id, PaisagemEdicao(versao=registrado.versao, **paisagem), autor
    )
    b = registrar_ativo_completo.registrar_completo(sessao, completo, autor)

    assert _sem_identidade(a, str(a.id), a.nome, a.codigo) == _sem_identidade(
        b, str(b.id), b.nome, b.codigo
    )


def test_ca202_falha_ao_montar_a_ficha_tambem_desfaz_o_registro(sessao, monkeypatch):  # noqa: F811
    autor = provisionar_usuario.carregar(sessao, apoio.usuario_com_papel(sessao, "superusuario").id)
    dados = RegistroDeAtivo.model_validate(
        apoio.corpo_do_registro(
            _sessao=sessao,
            respostas_da_ficha=[{"pergunta_id": "o2", "valor": "Equipe interna da Aegea"}],
        )
    )

    def falha(*_):
        raise RuntimeError("a ficha não montou")

    monkeypatch.setattr(registrar_ativo, "montar_ficha", falha)
    antes = _linhas(sessao)
    with pytest.raises(RuntimeError):
        registrar_ativo_completo.registrar_completo(sessao, dados, autor)

    assert _linhas(sessao) == antes


def _mesmo_erro(cliente, csrf, alvo, pergunta, codigo, **ajustes):  # noqa: F811
    pela_rota = _individual(cliente, csrf, alvo, "respostas", (pergunta, "CC 4100"))
    pelo_registro = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            respostas_da_ficha=[{"pergunta_id": pergunta, "valor": "CC 4100"}], **ajustes
        ),
        headers=csrf,
    )
    assert pela_rota.status_code == pelo_registro.status_code == codigo, pelo_registro.text
    assert pela_rota.json()["detalhe"] == pelo_registro.json()["detalhe"]


def test_ca204_pergunta_inexistente_tem_o_mesmo_codigo_e_frase(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    _mesmo_erro(cliente, csrf, apoio.registrar(cliente, csrf), "zz9", 404)


@pytest.mark.usefixtures("catalogo_antes_da_0042")
def test_ca204_pergunta_restrita_tem_o_mesmo_codigo_e_frase(cliente, sessao):  # noqa: F811
    dono, pessoa = _dono(cliente, sessao)
    # O Owner edita a própria ficha: é nela que a restrita é recusada.
    proprio = apoio.registrar(cliente, dono, owner_id=str(pessoa.id))
    assert proprio["permissoes"]["editar_ficha"] is True
    # Quem tem o perfil Owner registra em nome próprio: o corpo vai sem outro Owner.
    _mesmo_erro(cliente, dono, proprio, "o10", 403, owner_id=None)


def test_ca207_quem_registra_fora_do_escopo_de_torre_registra_completo_como_hoje(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    # O Owner tem acesso restrito: a torre nova não está no escopo dele. Ele registra em
    # qualquer torre; o registro completo segue igual.
    dono = _dono_comum(cliente, sessao, apoio.entra_com_papel(cliente, sessao))
    fora = apoio.torre(sessao)

    r = cliente.post(
        "/api/ativos",
        json=apoio.corpo_do_registro(
            owner_id=None,
            torre_id=fora.id,
            n2_id=apoio.n2(sessao, fora.id).id,
            criticidade="Média",
        ),
        headers=dono,
    )

    assert r.status_code == 201, r.text
    assert (r.json()["paisagem"]["torre_id"], r.json()["paisagem"]["criticidade"]) == (
        fora.id,
        "Média",
    )


def test_ca209_criticidade_alta_na_basica_eleva_com_o_evento_do_historico(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)

    f = apoio.registrar(
        cliente,
        csrf,
        triagem=["nao", "nao", "nao", "nao"],
        criticidade="Alta",
        tolerancia="Até 4 horas",
    )

    assert f["classificacao"]["profundidade"] == "intermediaria"
    eventos = sessao.scalars(select(AtivoEvento.tipo).where(AtivoEvento.ativo_id == f["id"])).all()
    assert sorted(eventos) == ["profundidade_elevada", "registrado"]


def test_ca211_nao_troca_dados_sem_integracao_grava_a_marca(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)

    f = apoio.registrar(cliente, csrf, sem_dados=True)

    assert f["dependencias"]["sem_dados"] is True
    assert sessao.get(Resposta, (f["id"], "d1")).origem == "declarada"
