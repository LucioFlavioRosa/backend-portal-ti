"""Os dados que o modal de registro pergunta além da classificação (Rodada AL, etapa AL-2).

Família, owner, líder da torre, BP de negócio, canal de acesso, empresa terceira e os dados
da integração: o registro novo exige, a ficha edita e a completude confere.
"""

from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from app.banco.tabelas_ativos import Ativo, Resposta
from app.dominio import dados_do_registro as falta
from app.dominio.completude import (
    FALTA,
    NAO_SE_APLICA,
    OK,
    PaisagemDoAtivo,
    completude,
    situacao_dos_campos,
)
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401
from tests.test_conversoes_do_refinamento import conexao  # noqa: F401
from tests.test_registro_unico import _dono, _dono_comum

_MIGRATION_0044 = (
    Path(__file__).resolve().parents[1] / "app/banco/migrations/0044_dados_novos_do_registro.sql"
).read_text("utf-8")


def _copia_do_lider(sql: str) -> str:
    """O passo da 0044 que copia `torre.lider` para `lider_da_torre`."""
    inicio = sql.index("insert into lider_da_torre")
    return sql[inicio : sql.index(";", inicio) + 1]


def _registrar(cliente, csrf, **ajustes):  # noqa: F811
    return cliente.post("/api/ativos", json=apoio.corpo_do_registro(**ajustes), headers=csrf)


def _ativos(sessao) -> int:  # noqa: F811
    return sessao.scalar(select(func.count()).select_from(Ativo))


def _bp(cliente, csrf) -> str:  # noqa: F811
    """Cadastra um BP na torre dos BPs, marcando uma torre nova se nenhuma está marcada."""
    organizacao = cliente.get("/api/organizacao").json()
    if not any(t["business_partners"] for t in organizacao["torres"]):
        torre = cliente.post(
            "/api/organizacao/torres", json={"nome": f"Torre {apoio.sufixo()}"}, headers=csrf
        ).json()
        marcada = cliente.put(
            f"/api/organizacao/torres/{torre['id']}",
            json={**torre, "business_partners": True},
            headers=csrf,
        )
        assert marcada.status_code == 200, marcada.text
    r = cliente.post(
        "/api/organizacao/business-partners",
        json={"nome": f"Negócio {apoio.sufixo()}", "owner": None},
        headers=csrf,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


# -- CA-258: o registro novo exige o que o modal pergunta --------------------------------

_RESPOSTAS = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "fornecedor"}
_SEM_TERCEIRO = [{"pergunta_id": "o2", "valor": "Fornecedor do produto"}]


@pytest.mark.parametrize(
    ("ajustes", "frase"),
    [
        ({"familia": " "}, falta.FALTA_FAMILIA),
        ({"respostas_do_registro": {**_RESPOSTAS, "fornecedor": ""}}, None),
        ({"torre_id": None}, falta.FALTA_TORRE),
        ({"lider_da_torre_id": None}, falta.FALTA_LIDER),
        ({"n2_id": None}, falta.FALTA_N2),
        ({"owner_id": None}, falta.FALTA_OWNER),
        ({"bp_nao_se_aplica": False}, falta.FALTA_BP),
        ({"responsavel_negocio_nao_se_aplica": False}, falta.FALTA_NEGOCIO),
        ({"acesso_canal": None}, falta.FALTA_ACESSO),
        ({"hospedagens": []}, falta.FALTA_ONDE_RODA),
        ({"respostas_da_ficha": _SEM_TERCEIRO}, falta.FALTA_EMPRESA),
    ],
    ids=[
        "familia",
        "fornecedor",
        "torre",
        "lider",
        "n2",
        "owner",
        "bp",
        "responsavel-de-negocio",
        "canal-de-acesso",
        "onde-roda",
        "empresa-terceira",
    ],
)
def test_ca258_registro_sem_um_obrigatorio_novo_e_422_sem_gravar(cliente, sessao, ajustes, frase):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(**ajustes)
    if ajustes.get("torre_id", "") is None:
        corpo = {k: v for k, v in corpo.items() if k not in ("n2_id", "lider_da_torre_id")}
    antes = _ativos(sessao)

    r = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert r.status_code == 422, r.text
    assert r.json()["detalhe"] == (frase or falta.FALTA_FORNECEDOR)
    assert _ativos(sessao) == antes


def test_ca258_registro_completo_grava_os_dados_novos_e_a_ficha_os_devolve(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    negocio = apoio.pessoa(sessao)
    bp = _bp(cliente, csrf)

    r = _registrar(
        cliente,
        csrf,
        familia="SAP S/4 HANA",
        natureza_declarada="produto_mercado",
        bp_n2_id=bp,
        responsavel_negocio_id=str(negocio.id),
        acesso_canal="outros",
        acesso_outro_canal="E-mail da equipe",
        tecnologias_texto="Java 17, Oracle 19c",
        acesso_suporte_url="https://servicos.exemplo.invalid/pedir",
        respostas_da_ficha=[
            {
                "pergunta_id": "o2",
                "valor": "Fornecedor do produto",
                "complemento": "Empresa X",
            }
        ],
    )

    assert r.status_code == 201, r.text
    p = r.json()["paisagem"]
    assert p["familia"] == "SAP S/4 HANA"
    assert p["natureza_declarada"] == "produto_mercado"
    assert p["bp_n2_id"] == bp and p["bp_nome"] and p["bp_nao_se_aplica"] is False
    assert p["responsavel_negocio_id"] == str(negocio.id)
    assert p["responsavel_negocio_nao_se_aplica"] is False
    assert (p["acesso_canal"], p["acesso_outro_canal"]) == ("outros", "E-mail da equipe")
    assert p["tecnologias_texto"] == "Java 17, Oracle 19c"
    assert p["owner_id"] and p["owner_nome"]
    assert p["lider_da_torre_id"] and p["lider_da_torre_nome"]
    assert p["acesso_suporte_url"] == "https://servicos.exemplo.invalid/pedir"
    o2 = sessao.get(Resposta, (r.json()["id"], "o2"))
    assert (o2.valor, o2.complemento) == ("Fornecedor do produto", "Empresa X")


def test_ca258_o_link_de_acesso_continua_opcional_no_registro(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _registrar(cliente, csrf)
    assert r.status_code == 201, r.text
    assert r.json()["paisagem"]["acesso_suporte_url"] is None


def test_ca258_suporte_interno_dispensa_a_empresa_terceira(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _registrar(
        cliente,
        csrf,
        respostas_da_ficha=[{"pergunta_id": "o2", "valor": "Equipe interna da Aegea"}],
    )
    assert r.status_code == 201, r.text


def test_ca258_quem_roda_dentro_de_outro_herda_onde_roda_sem_responder(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    principal = apoio.registrar(cliente, csrf, hospedagens=["azure"])
    respostas = {
        "campo": "nao",
        "dentro": "sim",
        "pai": principal["id"],
        "quemDentro": "mesmo",
        "fornecedor": "Fornecedor de teste",
    }
    r = _registrar(cliente, csrf, respostas_do_registro=respostas)
    assert r.status_code == 201, r.text
    assert r.json()["paisagem"]["hospedagens"] == ["azure"]


def test_ca258_escolher_e_marcar_nao_se_aplica_juntos_e_422(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _registrar(cliente, csrf, bp_n2_id=_bp(cliente, csrf), bp_nao_se_aplica=True)
    assert r.status_code == 422, r.text
    assert "não os dois" in r.json()["detalhe"]


@pytest.mark.parametrize(
    ("ajustes", "frase"),
    [
        ({"acesso_canal": "telefone"}, "Escolha como pedir acesso entre as opções da lista."),
        ({"familia": "x"}, "Informe a família do produto com 2 a 200 caracteres."),
        ({"natureza_declarada": "nao-existe"}, "Escolha o tipo entre as opções da lista."),
    ],
)
def test_ca258_valor_fora_da_regra_e_422(cliente, sessao, ajustes, frase):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    r = _registrar(cliente, csrf, **ajustes)
    assert r.status_code == 422, r.text
    assert r.json()["detalhe"] == frase


def test_ca258_bp_fora_da_torre_dos_bps_e_422(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    r = _registrar(cliente, csrf, bp_n2_id=apoio.n2(sessao, t.id).id, bp_nao_se_aplica=False)
    assert r.status_code == 422, r.text
    assert "torre dos BPs" in r.json()["detalhe"]


# -- CA-259: os líderes da torre ---------------------------------------------------------


def test_ca259_torre_lider_e_copiado_uma_vez_para_lider_da_torre(conexao):  # noqa: F811
    s = apoio.sufixo()
    conexao.execute(
        text("insert into torre (id, nome, lider) values (:i, :n, ' Fulana ')"),
        {"i": f"t-{s}", "n": f"Torre {s}"},
    )
    conexao.execute(
        text("insert into torre (id, nome) values (:i, :n)"), {"i": f"v-{s}", "n": f"Vazia {s}"}
    )

    conexao.exec_driver_sql(_copia_do_lider(_MIGRATION_0044))
    conexao.exec_driver_sql(_copia_do_lider(_MIGRATION_0044))

    copiados = conexao.execute(
        text("select torre_id, nome from lider_da_torre where torre_id in (:a, :b)"),
        {"a": f"t-{s}", "b": f"v-{s}"},
    ).all()
    assert copiados == [(f"t-{s}", "Fulana")]
    assert conexao.scalar(text("select lider from torre where id = :i"), {"i": f"t-{s}"})


def _lider(cliente, csrf, sessao, torre_id, nome):  # noqa: F811
    # O líder é uma pessoa do cadastro desde o CA-284.
    corpo = {"torre_id": torre_id, "pessoa_id": str(apoio.pessoa(sessao, nome=nome).id)}
    r = cliente.post("/api/organizacao/lideres", json=corpo, headers=csrf)
    assert r.status_code == 201, r.text
    return r.json()


def _lideres_da_torre(cliente, torre_id):  # noqa: F811
    org = cliente.get("/api/organizacao").json()
    [torre] = [t for t in org["torres"] if t["id"] == torre_id]
    return [x["nome"] for x in torre["lideres"]]


def test_ca259_cadastrar_ordenar_renomear_e_retirar_lideres(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    um = _lider(cliente, csrf, sessao, t.id, "Líder Um")
    # O segundo é legado: a rota recusa o segundo líder desde o CA-284.
    segundo = apoio.lider(sessao, t.id, "Líder Dois")
    segundo.ordem = 2
    sessao.flush()
    dois = {"id": str(segundo.id)}
    assert _lideres_da_torre(cliente, t.id) == ["Líder Um", "Líder Dois"]

    r = cliente.post(
        f"/api/organizacao/lideres/{dois['id']}/mover", json={"direcao": "anterior"}, headers=csrf
    )
    assert r.status_code == 200, r.text
    assert _lideres_da_torre(cliente, t.id) == ["Líder Dois", "Líder Um"]

    # Mover renumera a fila e carimba quem mudou de lugar: a versão de antes venceu.
    [torre] = [x for x in r.json()["torres"] if x["id"] == t.id]
    versao = next(x["versao"] for x in torre["lideres"] if x["id"] == dois["id"])
    # Só o legado sem pessoa se renomeia aqui; o com pessoa muda no cadastro de pessoas.
    r = cliente.put(
        f"/api/organizacao/lideres/{dois['id']}",
        json={"nome": "Líder 2", "versao": versao},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    vencida = cliente.put(
        f"/api/organizacao/lideres/{dois['id']}",
        json={"nome": "Outro", "versao": versao},
        headers=csrf,
    )
    assert vencida.status_code == 409
    repetido = cliente.post(
        "/api/organizacao/lideres", json={"torre_id": t.id, "nome": "líder 1"}, headers=csrf
    )
    assert repetido.status_code == 422  # a torre já tem líder (CA-284)

    assert cliente.delete(f"/api/organizacao/lideres/{um['id']}", headers=csrf).status_code == 204
    assert _lideres_da_torre(cliente, t.id) == ["Líder 2"]


def test_ca259_lider_usado_por_algum_ativo_nao_se_retira(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    lider = _lider(cliente, csrf, sessao, t.id, "Líder em uso")
    apoio.registrar(
        cliente, csrf, torre_id=t.id, n2_id=apoio.n2(sessao, t.id).id, lider_da_torre_id=lider["id"]
    )

    r = cliente.delete(f"/api/organizacao/lideres/{lider['id']}", headers=csrf)

    assert r.status_code == 409
    assert r.json()["detalhe"].startswith("Este líder tem 1 sistema.")
    torre = cliente.delete(f"/api/organizacao/torres/{t.id}", headers=csrf)
    assert torre.status_code == 409 and "1 líder" in torre.json()["detalhe"]


def test_ca259_torre_com_varios_lideres_exige_a_escolha_e_recusa_o_de_outra(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id).id
    _lider(cliente, csrf, sessao, t.id, "Primeiro")
    apoio.lider(sessao, t.id, "Segundo")  # legado: a rota recusa o segundo (CA-284)
    sem = _registrar(cliente, csrf, torre_id=t.id, n2_id=n2)
    assert sem.status_code == 422 and sem.json()["detalhe"] == falta.FALTA_LIDER

    de_outra = apoio.lider(sessao, apoio.torre(sessao).id)
    r = _registrar(cliente, csrf, torre_id=t.id, n2_id=n2, lider_da_torre_id=str(de_outra.id))
    assert r.status_code == 422
    assert r.json()["detalhe"] == "Escolha um líder da torre deste ativo."


def test_ca259_torre_com_um_lider_tambem_exige_o_id(cliente, sessao):  # noqa: F811
    # O front preenche o líder único (AL-F1); o back não escolhe por quem registra.
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    n2 = apoio.n2(sessao, t.id).id
    unico = _lider(cliente, csrf, sessao, t.id, "Único")
    sem = _registrar(cliente, csrf, torre_id=t.id, n2_id=n2)
    assert sem.status_code == 422 and sem.json()["detalhe"] == falta.FALTA_LIDER

    r = _registrar(cliente, csrf, torre_id=t.id, n2_id=n2, lider_da_torre_id=unico["id"])
    assert r.status_code == 201, r.text
    assert r.json()["paisagem"]["lider_da_torre_nome"] == "Único"


def test_n2_usado_so_como_bp_nao_se_remove(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    bp = _bp(cliente, csrf)
    apoio.registrar(cliente, csrf, bp_n2_id=bp)

    r = cliente.delete(f"/api/organizacao/n2/{bp}", headers=csrf)

    assert r.status_code == 409, r.text
    assert r.json()["detalhe"].startswith("Este N2 tem 1 sistema.")


def test_ca259_torre_sem_lider_nao_pede_lider(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    t = apoio.torre(sessao)
    r = _registrar(cliente, csrf, torre_id=t.id, n2_id=apoio.n2(sessao, t.id).id)
    assert r.status_code == 201, r.text
    [lider] = [c for c in r.json()["camada_1"] if c["chave"] == "lider_da_torre"]
    assert lider["situacao"] == NAO_SE_APLICA


# -- CA-260: a completude conta os dados do modal ----------------------------------------

_COMPLETA = PaisagemDoAtivo(
    natureza="produto_mercado",
    gestao="ti",
    responsavel_tecnico="p",
    n2="n2",
    tem_funcoes=True,
    hospedagens=("azure",),
    responsavel_negocio="q",
    criticidade="Alta",
    tolerancia="Até 4 horas",
    origens_das_tecnologias=("pessoa",),
    familia="Família",
    fornecedor="Fornecedor",
    torre="t",
    lider_da_torre="l",
    torre_tem_lider=True,
    owner_do_registro="o",
    bp="bp",
    acesso_canal="servicenow",
    suporte="Fornecedor do produto",
    empresa_terceira="Empresa X",
)


def _com(**mudar) -> PaisagemDoAtivo:
    return PaisagemDoAtivo(**{**_COMPLETA.__dict__, **mudar})


def test_ca260_os_dados_do_modal_contam_e_a_falta_aparece():
    assert completude(_COMPLETA, obrigatorias=(), respondidas=()) == 1.0
    for campo, mudar in [
        ("familia", {"familia": None}),
        ("fornecedor", {"fornecedor": ""}),
        ("torre", {"torre": None}),
        ("lider_da_torre", {"lider_da_torre": None}),
        ("owner", {"owner_do_registro": None}),
        ("bp", {"bp": None}),
        ("acesso_canal", {"acesso_canal": None}),
        ("empresa_terceira", {"empresa_terceira": None}),
    ]:
        p = _com(**mudar)
        assert situacao_dos_campos(p)[campo] == FALTA, campo
        assert completude(p, obrigatorias=(), respondidas=()) < 1.0, campo


def test_ca260_nao_se_aplica_conta_como_respondido():
    p = _com(bp=None, bp_nao_se_aplica=True, responsavel_negocio=None)
    p = _com(**{**p.__dict__, "responsavel_negocio_nao_se_aplica": True})
    situacoes = situacao_dos_campos(p)
    assert (situacoes["bp"], situacoes["responsavel_negocio"]) == (OK, OK)
    assert completude(p, obrigatorias=(), respondidas=()) == 1.0


def test_ca260_lider_e_empresa_terceira_so_quando_se_aplicam():
    p = _com(lider_da_torre=None, torre_tem_lider=False, suporte="Equipe interna da Aegea")
    p = _com(**{**p.__dict__, "empresa_terceira": None})
    situacoes = situacao_dos_campos(p)
    assert situacoes["lider_da_torre"] == NAO_SE_APLICA
    assert situacoes["empresa_terceira"] == NAO_SE_APLICA
    assert completude(p, obrigatorias=(), respondidas=()) == 1.0


def test_ca260_descricao_e_status_nao_contam_e_onde_roda_conta_sempre():
    sem_texto = _com(descricao=None, situacao="confirmar")
    assert completude(sem_texto, obrigatorias=(), respondidas=()) == 1.0
    # 16 campos contam: os 7 aplicáveis da Camada 1, onde roda (respondido) e os 8 do modal.
    sem_familia = _com(familia=None)
    assert completude(sem_familia, obrigatorias=(), respondidas=()) == pytest.approx(15 / 16)


def test_ca260_o_campo_novo_em_falta_vira_pendencia_e_bloqueia_o_selo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf)
    apoio.deixar_aprovavel(cliente, a["id"], sessao)
    sessao.get(Ativo, a["id"]).familia = None
    sessao.flush()

    ficha = cliente.get(f"/api/ativos/{a['id']}").json()
    assert {"tipo": "campo", "chave": "familia", "texto": "Falta: Família do produto"} in [
        {k: p[k] for k in ("tipo", "chave", "texto")} for p in ficha["pendencias"]
    ]
    r = cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf)
    assert r.status_code == 409, r.text


def test_ca260_selo_aprovado_nao_se_quebra_pelo_campo_novo_vazio(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf)
    apoio.deixar_aprovavel(cliente, a["id"], sessao)
    assert cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf).status_code == 200
    sessao.get(Ativo, a["id"]).familia = None
    sessao.flush()
    assert cliente.get(f"/api/ativos/{a['id']}").json()["selo"]["estado"] == "aprovado"


def test_ca260_desmarcar_nao_se_aplica_quebra_o_selo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf, bp_nao_se_aplica=True)
    apoio.deixar_aprovavel(cliente, a["id"], sessao)
    assert cliente.post(f"/api/ativos/{a['id']}/selo", headers=csrf).status_code == 200
    versao = cliente.get(f"/api/ativos/{a['id']}").json()["versao"]

    r = cliente.patch(
        f"/api/ativos/{a['id']}/paisagem",
        json={"versao": versao, "bp_nao_se_aplica": False},
        headers=csrf,
    )

    assert r.status_code == 200, r.text
    selo = r.json()["selo"]
    assert selo["estado"] != "aprovado"


# -- CA-261 e CA-280: quem escolhe outro Owner perde a edição ----------------------------


def test_ca261_ca280_o_tecnico_escolhido_nao_tira_a_edicao_de_quem_registra(cliente, sessao):  # noqa: F811
    dono = _dono_comum(cliente, sessao)
    outro = apoio.pessoa(sessao)
    r = _registrar(cliente, dono, owner_id=None, responsavel_tecnico_id=str(outro.id))
    assert r.status_code == 201, r.text
    ficha = r.json()
    assert ficha["paisagem"]["responsavel_tecnico_id"] == str(outro.id)

    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "familia": "Outra família"},
        headers=dono,
    )
    assert r.status_code == 200, r.text


def test_ca261_ca280_o_owner_que_registra_nao_vira_tecnico_e_edita(cliente, sessao):  # noqa: F811
    dono, pessoa = _dono(cliente, sessao)
    # FN-1 (D14): sem técnico, só com "Não sei"; quem registra não vira técnico.
    r = _registrar(cliente, dono, owner_id=str(pessoa.id), campos_nao_sei=["responsavel_tecnico"])
    assert r.status_code == 201, r.text
    ficha = r.json()
    assert ficha["paisagem"]["responsavel_tecnico_id"] is None
    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "familia": "Outra família"},
        headers=dono,
    )
    assert r.status_code == 200, r.text


# -- CA-262: os dados da integração, separados da observação -----------------------------


def test_ca262_dados_da_ligacao_gravam_e_voltam_separados_da_observacao(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    b = apoio.registrar(cliente, csrf)
    a = apoio.registrar(cliente, csrf)
    ligacao = {
        "tipo": "dados",
        "origem_id": a["id"],
        "destino_id": b["id"],
        "dados": "  Pedidos e notas fiscais  ",
        "observacao": "Só em dia útil",
    }

    r = cliente.put(
        f"/api/ativos/{a['id']}/dependencias",
        json={"versao": a["versao"], "ligacoes": [ligacao]},
        headers=csrf,
    )

    assert r.status_code == 200, r.text
    [envia] = r.json()["dependencias"]["envia"]
    assert (envia["dados"], envia["observacao"]) == ("Pedidos e notas fiscais", "Só em dia útil")
    recebe = cliente.get(f"/api/ativos/{b['id']}").json()["dependencias"]["recebe"]
    assert [x["dados"] for x in recebe] == ["Pedidos e notas fiscais"]


def test_ca262_o_registro_grava_os_dados_da_ligacao(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    b = apoio.registrar(cliente, csrf)
    ligacoes = [{"sentido": "envia", "destino_id": b["id"], "dados": "Medições"}]
    r = _registrar(cliente, csrf, ligacoes=ligacoes)
    assert r.status_code == 201, r.text
    assert [x["dados"] for x in r.json()["dependencias"]["envia"]] == ["Medições"]


# -- CA-263: a ficha edita os dados novos ------------------------------------------------


def test_ca263_patch_da_paisagem_edita_os_dados_novos_e_recusa_versao_vencida(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    bp = _bp(cliente, csrf)

    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={
            "versao": ficha["versao"],
            "familia": "Nova família",
            "bp_n2_id": bp,
            "acesso_canal": "outros",
            "acesso_outro_canal": "Teams",
            "tecnologias_texto": "Python",
        },
        headers=csrf,
    )

    assert r.status_code == 200, r.text
    p = r.json()["paisagem"]
    assert (p["familia"], p["bp_n2_id"], p["bp_nao_se_aplica"]) == ("Nova família", bp, False)
    assert (p["acesso_canal"], p["acesso_outro_canal"]) == ("outros", "Teams")
    assert p["tecnologias_texto"] == "Python"
    vencida = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "familia": "Outra"},
        headers=csrf,
    )
    assert vencida.status_code == 409


def test_ca263_marcar_nao_se_aplica_limpa_a_pessoa_e_escolher_limpa_a_marca(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    negocio = apoio.pessoa(sessao)
    ficha = apoio.registrar(cliente, csrf, responsavel_negocio_id=str(negocio.id))
    assert ficha["paisagem"]["responsavel_negocio_nao_se_aplica"] is False

    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "responsavel_negocio_nao_se_aplica": True},
        headers=csrf,
    )
    assert r.status_code == 200, r.text
    p = r.json()["paisagem"]
    assert (p["responsavel_negocio_id"], p["responsavel_negocio_nao_se_aplica"]) == (None, True)

    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": r.json()["versao"], "responsavel_negocio_id": str(negocio.id)},
        headers=csrf,
    )
    p = r.json()["paisagem"]
    assert (p["responsavel_negocio_id"], p["responsavel_negocio_nao_se_aplica"]) == (
        str(negocio.id),
        False,
    )


def test_ca263_mudar_de_torre_tira_o_lider_da_torre_antiga(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    assert ficha["paisagem"]["lider_da_torre_id"]
    outra = apoio.torre(sessao)

    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={"versao": ficha["versao"], "torre_id": outra.id},
        headers=csrf,
    )

    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["lider_da_torre_id"] is None


def test_ca263_ca281_owner_por_nome_e_recusado_mesmo_de_quem_ja_esta_no_cadastro(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    conhecida = apoio.pessoa_owner(sessao)

    r = cliente.patch(
        f"/api/ativos/{ficha['id']}/paisagem",
        json={
            "versao": ficha["versao"],
            "owner_informado": {"nome": conhecida.nome, "email": conhecida.email},
        },
        headers=csrf,
    )

    assert r.status_code == 422, r.text
    assert "escolha-o na lista de usuários com perfil Owner" in r.json()["detalhe"]
    assert cliente.get(f"/api/ativos/{ficha['id']}").json()["paisagem"]["owner_id"] == (
        ficha["paisagem"]["owner_id"]
    )


def test_ca260_reclassificar_sem_o_fornecedor_mantem_o_gravado(cliente, sessao):  # noqa: F811
    from tests.test_reclassificacao import _reclassificar

    csrf = apoio.entra_com_papel(cliente, sessao)
    a = apoio.registrar(cliente, csrf)

    r = _reclassificar(cliente, csrf, a, apoio.area(sessao))

    assert r.status_code == 201, r.text
    ativo = sessao.get(Ativo, a["id"])
    sessao.refresh(ativo)
    assert ativo.respostas_do_registro["fornecedor"] == "Fornecedor de teste"
    assert "fornecedor" not in {p["chave"] for p in r.json()["pendencias"]}
