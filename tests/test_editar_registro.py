"""A edição pelo registro: `PUT /api/ativos/{id}/registro` e a pré-checagem dela (CA-340 a CA-348,
CA-439 e CA-441).

Uma transação e uma versão. O "Não sei" substitui o valor (Q3), e as faltas são as da mesma
regra do registro novo; na edição, só a falta que a edição cria recusa, e as que o ativo já
tinha seguem como pendências da ficha.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select, text

from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import Ativo, AtivoAuditoria, Dependencia
from app.banco.tabelas_organizacao import Pessoa
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401


def _put(cliente, csrf, ficha: dict, **corpo):  # noqa: F811
    return cliente.put(
        f"/api/ativos/{ficha['id']}/registro",
        json={"versao": ficha["versao"], **corpo},
        headers=csrf,
    )


def _previa(cliente, csrf, ficha: dict, **corpo):  # noqa: F811
    return cliente.post(
        f"/api/ativos/{ficha['id']}/registro/faltas",
        json={"versao": ficha["versao"], **corpo},
        headers=csrf,
    )


def _ativo(sessao, ficha: dict) -> Ativo:  # noqa: F811
    sessao.expire_all()
    return sessao.get(Ativo, ficha["id"])


def test_ca340_grava_varios_passos_numa_transacao_e_numa_versao(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(
        cliente,
        csrf,
        ficha,
        familia="Outra família",
        criticidade="Alta",
        tolerancia="Até 4 horas",
        fornecedor="Fornecedor corrigido",
        acesso_canal="outros",
        acesso_outro_canal="E-mail da TI",
        funcoes=["P001"],
        hospedagens=["azure"],
    )

    assert r.status_code == 200, r.text
    nova = r.json()
    assert nova["versao"] == ficha["versao"] + 1
    assert nova["paisagem"]["familia"] == "Outra família"
    assert nova["paisagem"]["criticidade"] == "Alta"
    assert nova["paisagem"]["hospedagens"] == ["azure"]
    # P102: o fornecedor passa a ter edição.
    assert nova["classificacao"]["respostas_do_registro"]["fornecedor"] == "Fornecedor corrigido"
    assert nova["campos_nao_sei"] == []


def test_ca341_versao_desatualizada_e_409_com_frase_para_gente_e_nada_grava(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    cliente.put(
        f"/api/ativos/{ficha['id']}/registro",
        json={"versao": ficha["versao"], "familia": "Primeira"},
        headers=csrf,
    )

    r = _put(cliente, csrf, ficha, familia="Segunda", fornecedor="Outro")

    assert r.status_code == 409, r.text
    assert "Alguém alterou esta ficha" in r.json()["detalhe"]
    a = _ativo(sessao, ficha)
    assert a.familia == "Primeira"
    assert a.respostas_do_registro["fornecedor"] != "Outro"


def test_ca342_falha_em_um_bloco_nao_grava_nenhum(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(cliente, csrf, ficha, familia="Não deve gravar", funcoes=["NAO-EXISTE"])

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "funcoes"
    a = _ativo(sessao, ficha)
    assert a.familia == "Família de teste"
    assert a.versao == ficha["versao"]


def test_ca342_a_recusa_do_bloco_depois_de_gravar_o_anterior_desfaz_tudo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(
        cliente,
        csrf,
        ficha,
        familia="Não deve gravar",
        respostas_da_ficha=[{"pergunta_id": "o2", "valor": "Opção que não existe"}],
    )

    assert r.status_code == 422, r.text
    assert _ativo(sessao, ficha).familia == "Família de teste"


#: O que a carga deixa sem resposta e a ficha mostra como pendência (`registrar_como_carga`).
_PENDENCIAS_DA_CARGA = {"tolerancia", "responsavel_tecnico"}
_INTEGRACAO_FORA_DO_INVENTARIO = {"sentido": "envia", "destino_externo": "Sistema de fora"}


def _ficha_da_carga(cliente, sessao, csrf) -> dict:  # noqa: F811
    """Um ativo da carga, com obrigatórias em branco, como a ficha o devolve a quem edita."""
    ficha = apoio.registrar_como_carga(sessao)
    return cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()


@pytest.mark.parametrize("quem", ["superusuario", "owner_do_ativo"])
def test_ca439_edicao_com_obrigatorias_em_branco_grava_e_as_faltas_ficam_como_pendencias(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    quem,
):
    admin = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha_da_carga(cliente, sessao, admin)
    dono = apoio.owner(sessao, ficha["id"])
    csrf = admin if quem == "superusuario" else apoio.entra(cliente, dono)
    corpo = {"ligacoes": [_INTEGRACAO_FORA_DO_INVENTARIO]}
    previa = _previa(cliente, csrf, ficha, **corpo)
    # A pré-checagem não grava.
    depois_da_previa = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    assert depois_da_previa["versao"] == ficha["versao"]
    assert depois_da_previa["dependencias"]["externos"] == []

    r = _put(cliente, csrf, ficha, **corpo)

    assert r.status_code == 200, r.text
    nova = r.json()
    assert nova["versao"] == ficha["versao"] + 1
    relida = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    assert [x["destino_externo"] for x in relida["dependencias"]["externos"]] == ["Sistema de fora"]
    # O que falta não trava o gravar: segue como pendência da ficha.
    assert _PENDENCIAS_DA_CARGA <= {p["chave"] for p in relida["pendencias"]}
    # A pré-checagem segue listando as faltas, no mesmo formato.
    assert previa.status_code == 200, previa.text
    # CA-443: `natureza_a_escolher` é nula quando o pedido não mexe na classificação.
    assert set(previa.json()) == {"faltas", "avisos", "natureza_a_escolher"}
    assert previa.json()["natureza_a_escolher"] is None
    # O tipo declarado é falta do registro, mas não pendência da completude da ficha.
    faltas = {f["campo"] for f in previa.json()["faltas"]}
    assert _PENDENCIAS_DA_CARGA | {"natureza_declarada"} <= faltas
    assert _previa(cliente, csrf, nova).json()["faltas"] == previa.json()["faltas"]


@pytest.mark.parametrize(
    ("corpo", "campo"),
    [
        ({"criticidade": None}, "criticidade"),
        ({"natureza_declarada": None}, "natureza_declarada"),
        ({"situacao": "confirmar"}, "situacao"),
        ({"hospedagens": []}, "onde_roda"),
    ],
)
def test_ca439_esvaziar_um_obrigatorio_respondido_segue_recusado(cliente, sessao, corpo, campo):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(cliente, csrf, ficha, familia="Não deve gravar", **corpo)

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == campo
    a = _ativo(sessao, ficha)
    assert a.versao == ficha["versao"]
    assert a.familia == "Família de teste"


def test_ca439_duas_faltas_criadas_voltam_juntas_na_ordem_do_modal(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(cliente, csrf, ficha, tolerancia=None, criticidade=None)

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "criticidade"
    assert [f["campo"] for f in r.json()["faltas"]] == ["criticidade", "tolerancia"]
    a = _ativo(sessao, ficha)
    assert (a.versao, a.criticidade) == (ficha["versao"], "Média")


def test_ca439_obrigatorio_que_passa_a_se_aplicar_sem_resposta_e_falta_criada(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    terceiro = {"pergunta_id": "o2", "valor": "Fornecedor do produto"}

    r = _put(cliente, csrf, ficha, respostas_da_ficha=[terceiro])

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "empresa_terceira"
    com_empresa = _put(cliente, csrf, ficha, respostas_da_ficha=[{**terceiro, "complemento": "X"}])
    assert com_empresa.status_code == 200, com_empresa.text


def test_ca439_owner_informado_nulo_nao_tira_o_owner_nem_cria_falta(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(cliente, csrf, ficha, familia="Outra", owner_informado=None)

    assert r.status_code == 200, r.text
    assert r.json()["paisagem"]["owner_id"] == ficha["paisagem"]["owner_id"]


def test_ca439_com_faltas_antigas_so_a_que_a_edicao_cria_recusa(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha_da_carga(cliente, sessao, csrf)

    r = _put(cliente, csrf, ficha, fornecedor=None, ligacoes=[_INTEGRACAO_FORA_DO_INVENTARIO])

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "fornecedor"
    assert "faltas" not in r.json()
    assert _ativo(sessao, ficha).versao == ficha["versao"]


def test_ca439_a_edicao_com_faltas_ainda_recusa_valor_invalido_e_nao_grava(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha_da_carga(cliente, sessao, csrf)

    r = _put(cliente, csrf, ficha, familia="Não deve gravar", criticidade="Fora da lista")

    assert r.status_code == 422, r.text
    assert "criticidade" in r.json()["detalhe"]
    a = _ativo(sessao, ficha)
    assert a.versao == ficha["versao"]
    assert a.familia != "Não deve gravar"


def test_ca439_a_edicao_com_faltas_e_versao_desatualizada_e_409(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha_da_carga(cliente, sessao, csrf)
    assert _put(cliente, csrf, ficha, familia="Primeira").status_code == 200

    r = _put(cliente, csrf, ficha, familia="Segunda")

    assert r.status_code == 409, r.text
    assert _ativo(sessao, ficha).familia == "Primeira"


@pytest.mark.parametrize("papel", ["owner", "comum"])
def test_ca439_owner_de_outro_ativo_e_comum_seguem_com_403_na_edicao_com_faltas(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    papel,
):
    admin = apoio.entra_com_papel(cliente, sessao)
    ficha = _ficha_da_carga(cliente, sessao, admin)
    csrf = apoio.entra_com_papel(cliente, sessao, papel)

    assert _put(cliente, csrf, ficha, familia="Sem permissão").status_code == 403
    assert _previa(cliente, csrf, ficha).status_code == 403
    assert _ativo(sessao, ficha).versao == ficha["versao"]


def test_ca441_o_registro_novo_com_as_mesmas_faltas_segue_recusado(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    corpo = apoio.corpo_do_registro(ligacoes=[_INTEGRACAO_FORA_DO_INVENTARIO])
    for campo in ("criticidade", "tolerancia", "responsavel_tecnico_id"):
        corpo.pop(campo, None)

    r = cliente.post("/api/ativos", json=corpo, headers=csrf)

    assert r.status_code == 422, r.text
    assert {"criticidade", "tolerancia", "responsavel_tecnico"} <= {
        f["campo"] for f in r.json()["faltas"]
    }


def test_ca342_marcar_nao_sei_nas_faltas_deixa_a_edicao_passar(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar_como_carga(sessao)
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()
    faltas = _previa(cliente, csrf, ficha).json()["faltas"]
    marcaveis = [
        f["campo"]
        for f in faltas
        if f["campo"] not in {"owner", "modelo_gestao", "respostas_do_registro", "produto"}
    ]

    r = _put(cliente, csrf, ficha, campos_nao_sei=marcaveis)

    assert r.status_code == 200, r.text
    assert set(r.json()["campos_nao_sei"]) == set(marcaveis)
    # A marca responde o obrigatório: ele sai das faltas e fica na ficha como "Não sei".
    depois = {f["campo"] for f in _previa(cliente, csrf, r.json()).json()["faltas"]}
    assert not depois & set(marcaveis)
    textos = {p["chave"]: p["texto"] for p in r.json()["pendencias"]}
    assert textos["tolerancia"].startswith("Não sei")
    assert textos["responsavel_tecnico"].startswith("Não sei")


@pytest.mark.parametrize(
    ("extra", "frase"),
    [
        ({"nome": "Outro nome"}, "nome"),
        # CA-442: os derivados da classificação são recusados; a régua, a gestão, o produto e a
        # triagem são editáveis (`test_escolher_a_natureza.py`).
        ({"natureza": "modulo"}, "saem das respostas"),
        ({"situacao": "desativado"}, "Use a desativação para descontinuar um ativo."),
    ],
)
def test_ca343_nome_classificacao_e_desativado_sao_recusados(cliente, sessao, extra, frase):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(cliente, csrf, ficha, **extra)

    assert r.status_code == 422, r.text
    assert frase in r.json()["detalhe"]
    assert _ativo(sessao, ficha).versao == ficha["versao"]


def test_ca343_o_nome_so_para_leitura_diz_o_que_fazer(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    r = _put(cliente, csrf, ficha, nome="Outro nome")
    assert r.json()["campo"] == "nome"
    assert "não muda" in r.json()["detalhe"]


def test_ca344_o_owner_do_ativo_edita_e_so_o_superusuario_troca_o_owner(cliente, sessao):  # noqa: F811
    admin = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, admin)
    dono = apoio.owner(sessao, ficha["id"])
    csrf = apoio.entra(cliente, dono)

    ok = _put(cliente, csrf, ficha, familia="Pelo Owner do ativo")
    assert ok.status_code == 200, ok.text

    outro = apoio.pessoa_owner(sessao)
    troca = cliente.put(
        f"/api/ativos/{ficha['id']}/registro",
        json={"versao": ok.json()["versao"], "owner_id": str(outro.id)},
        headers=csrf,
    )
    assert troca.status_code == 403, troca.text
    assert "superusuário" in troca.json()["detalhe"]

    csrf = apoio.entra(cliente, apoio.usuario_com_papel(sessao, "superusuario"))
    troca = cliente.put(
        f"/api/ativos/{ficha['id']}/registro",
        json={"versao": ok.json()["versao"], "owner_id": str(outro.id)},
        headers=csrf,
    )
    assert troca.status_code == 200, troca.text
    assert _ativo(sessao, ficha).owner_id == outro.id
    versao = troca.json()["versao"]

    novo = apoio.entra(cliente, sessao.get(Usuario, outro.usuario_id))
    pelo_novo = _put(cliente, novo, {"id": ficha["id"], "versao": versao}, familia="Pelo novo")
    assert pelo_novo.status_code == 200, pelo_novo.text

    antigo = apoio.entra(cliente, dono)
    pelo_antigo = _put(
        cliente, antigo, {"id": ficha["id"], "versao": pelo_novo.json()["versao"]}, familia="Velho"
    )
    assert pelo_antigo.status_code == 403, pelo_antigo.text


@pytest.mark.parametrize("papel", ["owner", "comum"])
def test_ca344_owner_de_outro_ativo_e_comum_levam_403_na_edicao_e_na_pre_checagem(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    papel,
):
    admin = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, admin)
    csrf = apoio.entra_com_papel(cliente, sessao, papel)

    assert _put(cliente, csrf, ficha, familia="Sem permissão").status_code == 403
    assert _previa(cliente, csrf, ficha).status_code == 403
    assert _ativo(sessao, ficha).familia == "Família de teste"


def test_ca345_uma_edicao_e_uma_versao_e_a_trilha_diz_cada_coluna(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(cliente, csrf, ficha, familia="Trilha", criticidade="Alta", tolerancia="Até 4 horas")

    assert r.status_code == 200, r.text
    a = _ativo(sessao, ficha)
    assert a.versao == ficha["versao"] + 1
    linhas = sessao.scalars(
        select(AtivoAuditoria)
        .where(AtivoAuditoria.ativo_id == ficha["id"], AtivoAuditoria.tabela == "ativo")
        .order_by(AtivoAuditoria.id)
    ).all()
    autores = {x.usuario_id for x in linhas if x.campo in {"familia", "criticidade"}}
    assert len(autores) == 1 and None not in autores
    mudancas = {x.campo: (x.valor_anterior, x.valor_novo) for x in linhas}
    assert mudancas["familia"] == ("Família de teste", "Trilha")


def test_ca345_o_selo_quebra_uma_vez_com_os_motivos_juntos(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    apoio.deixar_aprovavel(cliente, ficha["id"], sessao)
    aprovado = cliente.post(f"/api/ativos/{ficha['id']}/selo", headers=csrf)
    assert aprovado.status_code == 200, aprovado.text
    ficha = cliente.get(f"/api/ativos/{ficha['id']}", headers=csrf).json()

    r = _put(cliente, csrf, ficha, familia="Quebra", criticidade="Alta", tolerancia="Até 4 horas")

    assert r.status_code == 200, r.text
    selo = r.json()["selo"]
    assert selo["estado"] != "aprovado"
    motivos = selo["motivos"]
    assert "Família do produto alterada" in motivos
    assert "Criticidade alterada" in motivos
    assert len(motivos) == len(set(motivos))


def test_ca346_nao_sei_substitui_o_valor_e_o_antigo_fica_na_trilha(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _put(cliente, csrf, ficha, campos_nao_sei=["familia", "criticidade", "funcoes"])

    assert r.status_code == 200, r.text
    nova = r.json()
    assert nova["campos_nao_sei"] == ["familia", "criticidade", "funcoes"]
    assert nova["paisagem"]["familia"] is None
    assert nova["paisagem"]["criticidade"] is None
    assert nova["paisagem"]["funcoes"] == []
    a = _ativo(sessao, ficha)
    assert a.campos_nao_sei == ["familia", "criticidade", "funcoes"]
    antigos = {
        x.campo: x.valor_anterior
        for x in sessao.scalars(
            select(AtivoAuditoria)
            .where(AtivoAuditoria.ativo_id == ficha["id"], AtivoAuditoria.tabela == "ativo")
            .order_by(AtivoAuditoria.id)
        )
    }
    assert antigos["familia"] == "Família de teste"
    assert antigos["criticidade"] == "Média"
    textos = {p["chave"]: p["texto"] for p in nova["pendencias"]}
    assert textos["familia"] == "Não sei: Família do produto"


def test_ca346_responder_depois_tira_a_marca_e_o_campo_nunca_guarda_os_dois(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    marcado = _put(cliente, csrf, ficha, campos_nao_sei=["familia"]).json()

    r = _put(cliente, csrf, marcado, familia="Respondida")

    assert r.status_code == 200, r.text
    assert r.json()["campos_nao_sei"] == []
    assert r.json()["paisagem"]["familia"] == "Respondida"


def test_ca346_valor_e_marca_juntos_no_mesmo_pedido_e_422_com_o_campo(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    for corpo in ({"familia": "X", "campos_nao_sei": ["familia"]}, {"campos_nao_sei": ["owner"]}):
        r = _put(cliente, csrf, ficha, **corpo)
        assert r.status_code == 422, r.text
        assert r.json()["campo"] in {"familia", "owner"}
    assert _ativo(sessao, ficha).familia == "Família de teste"


def test_ca346_nao_sei_no_fornecedor_e_na_empresa_terceira_tira_o_valor(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    suporte = {"pergunta_id": "o2", "valor": "Fornecedor do produto", "complemento": "Empresa X"}
    ficha = apoio.registrar(cliente, csrf, respostas_da_ficha=[suporte])

    r = _put(cliente, csrf, ficha, campos_nao_sei=["fornecedor", "empresa_terceira"])

    assert r.status_code == 200, r.text
    nova = r.json()
    assert "fornecedor" not in nova["classificacao"]["respostas_do_registro"]
    o2 = next(p for c in nova["camadas"] for p in c["perguntas"] if p["id"] == "o2")
    assert o2["resposta"] == "Fornecedor do produto"
    assert not o2["complemento"]
    assert set(nova["campos_nao_sei"]) == {"fornecedor", "empresa_terceira"}


def test_ca347_a_pre_checagem_em_edicao_nao_grava_e_aceita_a_marca(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)

    r = _previa(cliente, csrf, ficha, campos_nao_sei=["familia"], familia="Os dois")
    assert r.status_code == 422
    assert r.json()["campo"] == "familia"

    r = _previa(cliente, csrf, ficha, campos_nao_sei=["familia"])
    assert r.status_code == 200, r.text
    assert r.json()["faltas"] == []
    a = _ativo(sessao, ficha)
    assert a.familia == "Família de teste"
    assert a.campos_nao_sei == []
    assert a.versao == ficha["versao"]


def _pessoas_chamadas(sessao, nome: str) -> list[Pessoa]:  # noqa: F811
    sessao.expire_all()
    return list(sessao.scalars(select(Pessoa).where(Pessoa.nome == nome)))


def test_d20_rev_a_edicao_aceita_o_tecnico_digitado_sem_email_e_o_cadastra_uma_vez(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    corpo = {"responsavel_tecnico_informado": {"nome": "Tecnica Digitada da Edicao"}}

    previa = _previa(cliente, csrf, ficha, **corpo)
    assert previa.status_code == 200, previa.text
    assert _pessoas_chamadas(sessao, "Tecnica Digitada da Edicao") == []

    r = _put(cliente, csrf, ficha, **corpo)

    assert r.status_code == 200, r.text
    pessoas = _pessoas_chamadas(sessao, "Tecnica Digitada da Edicao")
    assert len(pessoas) == 1 and pessoas[0].email is None
    assert _ativo(sessao, ficha).responsavel_tecnico_id == pessoas[0].id
    segunda = _put(cliente, csrf, r.json(), **corpo)
    assert segunda.status_code == 200, segunda.text
    assert len(_pessoas_chamadas(sessao, "Tecnica Digitada da Edicao")) == 1


def test_d20_rev_a_edicao_recusa_id_e_nome_juntos_no_responsavel_de_negocio(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    pessoa = sessao.scalars(select(Pessoa).limit(1)).first()

    r = _put(
        cliente,
        csrf,
        ficha,
        responsavel_negocio_id=str(pessoa.id),
        responsavel_negocio_informado={"nome": "Outra Pessoa"},
    )

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "responsavel_negocio"


def test_ca347_so_sem_dados_falso_mantem_as_ligacoes_de_dados(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    b = apoio.registrar(cliente, csrf)
    c = apoio.registrar(cliente, csrf)
    ficha = apoio.registrar(
        cliente,
        csrf,
        ligacoes=[
            {"sentido": "envia", "destino_id": b["id"], "dados": "Medições"},
            {"sentido": "recebe", "destino_id": c["id"], "dados": "Pedidos"},
        ],
    )
    antes = ficha["dependencias"]
    assert len(antes["envia"]) == 1 and len(antes["recebe"]) == 1

    r = _put(cliente, csrf, ficha, sem_dados=False)

    assert r.status_code == 200, r.text
    depois = r.json()["dependencias"]
    assert [x["dados"] for x in depois["envia"]] == ["Medições"]
    assert [x["dados"] for x in depois["recebe"]] == ["Pedidos"]


def test_ca347_ligacoes_enviadas_vazias_removem_as_de_dados(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    b = apoio.registrar(cliente, csrf)
    ficha = apoio.registrar(
        cliente,
        csrf,
        ligacoes=[{"sentido": "envia", "destino_id": b["id"], "dados": "Medições"}],
    )

    r = _put(cliente, csrf, ficha, ligacoes=[], sem_dados=True)

    assert r.status_code == 200, r.text
    assert r.json()["dependencias"]["envia"] == []


def _com_descricao_vazia(sessao, ficha: dict) -> None:  # noqa: F811
    sessao.execute(
        text("update ativo set descricao = '     ' where id = :i"),
        {"i": ficha["id"]},
    )
    sessao.commit()


def test_ca348_ca439_descricao_vazia_e_falta_na_previa_e_nao_trava_o_envio(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    _com_descricao_vazia(sessao, ficha)

    previa = _previa(cliente, csrf, ficha)
    envio = _put(cliente, csrf, ficha, familia="Outra")

    assert "descricao" in [f["campo"] for f in previa.json()["faltas"]], previa.text
    assert envio.status_code == 200, envio.text
    curta = _put(cliente, csrf, envio.json(), descricao="abc")
    assert curta.status_code == 422, curta.text
    corrigido = _put(cliente, csrf, envio.json(), descricao="Descrição já corrigida")
    assert corrigido.status_code == 200, corrigido.text


def test_ca348_ca439_status_a_confirmar_e_falta_na_previa_e_nao_trava_o_envio(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha = apoio.registrar(cliente, csrf)
    sessao.execute(
        text("update ativo set situacao = 'confirmar' where id = :i"), {"i": ficha["id"]}
    )
    sessao.commit()

    previa = _previa(cliente, csrf, ficha)
    envio = _put(cliente, csrf, ficha, familia="Outra")

    assert "situacao" in [f["campo"] for f in previa.json()["faltas"]], previa.text
    assert envio.status_code == 200, envio.text
    assert envio.json()["paisagem"]["situacao"] == "confirmar"
    resolvido = _put(cliente, csrf, envio.json(), situacao="em-uso")
    assert resolvido.status_code == 200, resolvido.text
    depois = _previa(cliente, csrf, resolvido.json()).json()["faltas"]
    assert "situacao" not in [f["campo"] for f in depois]


_VALORES = {
    "envia": {
        "fluxo": "logs",
        "meio": "API / webservice",
        "frequencia": "Diário",
        "mantido_por": "AMS",
    },
    "recebe": {
        "fluxo": "identidade",
        "meio": "Manual",
        "frequencia": "Semanal",
        "mantido_por": "Fornecedor",
    },
}
_CAMPOS = ("fluxo", "meio", "frequencia", "mantido_por", "grau")


def _retrato_das_ligacoes(sessao, ficha: dict) -> dict:  # noqa: F811
    """Cada ligação do ativo pela chave completa (origem, destino, tipo) com os campos em jogo."""
    sessao.expire_all()
    return {
        (str(d.origem_id), str(d.destino_id), d.tipo): {c: getattr(d, c) for c in _CAMPOS}
        for d in sessao.scalars(select(Dependencia))
    }


def _ativo_com_duas_ligacoes_e_uma_que_para(cliente, csrf, sessao):  # noqa: F811
    """Um ativo que envia a b e recebe de c, com valores distintos, e um `para` degrada para b."""
    b = apoio.registrar(cliente, csrf)
    c = apoio.registrar(cliente, csrf)
    ficha = apoio.registrar(
        cliente,
        csrf,
        ligacoes=[
            {"sentido": "envia", "destino_id": b["id"], "dados": "Medições"},
            {"sentido": "recebe", "destino_id": c["id"], "dados": "Pedidos"},
        ],
    )
    for d in sessao.scalars(select(Dependencia)):
        sentido = "envia" if str(d.origem_id) == ficha["id"] else "recebe"
        for campo, valor in _VALORES[sentido].items():
            setattr(d, campo, valor)
    sessao.add(
        Dependencia(
            origem_id=ficha["id"],
            destino_id=b["id"],
            tipo="para",
            grau="degrada",
            fonte="ficha:d3",
            declarada_no_ativo=ficha["id"],
            situacao="ativa",
        )
    )
    sessao.commit()
    reenvio = [
        {"sentido": "envia", "destino_id": b["id"], "dados": "Medições"},
        {"sentido": "recebe", "destino_id": c["id"], "dados": "Pedidos"},
    ]
    return ficha, b, c, reenvio


def test_edicao_que_omite_os_campos_da_ligacao_mantem_cada_ligacao_como_estava(
    cliente, sessao  # noqa: F811
):
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha, b, c, reenvio = _ativo_com_duas_ligacoes_e_uma_que_para(cliente, csrf, sessao)
    antes = _retrato_das_ligacoes(sessao, ficha)
    assert antes[(ficha["id"], b["id"], "dados")]["fluxo"] == "logs"
    assert antes[(c["id"], ficha["id"], "dados")]["mantido_por"] == "Fornecedor"
    assert antes[(ficha["id"], b["id"], "para")]["grau"] == "degrada"

    r = _put(cliente, csrf, ficha, ligacoes=reenvio)

    assert r.status_code == 200, r.text
    assert _retrato_das_ligacoes(sessao, ficha) == antes


def test_edicao_com_valor_enviado_troca_e_com_nulo_explicito_esvazia(cliente, sessao):  # noqa: F811
    csrf = apoio.entra_com_papel(cliente, sessao)
    ficha, b, c, reenvio = _ativo_com_duas_ligacoes_e_uma_que_para(cliente, csrf, sessao)
    antes = _retrato_das_ligacoes(sessao, ficha)
    novo = [
        {**reenvio[0], "fluxo": "arquivos", "meio": None, "frequencia": "Mensal"},
        reenvio[1],
    ]

    r = _put(cliente, csrf, ficha, ligacoes=novo)

    assert r.status_code == 200, r.text
    depois = _retrato_das_ligacoes(sessao, ficha)
    envia = depois[(ficha["id"], b["id"], "dados")]
    trocados = {"fluxo": "arquivos", "meio": None, "frequencia": "Mensal"}
    assert envia == {**_VALORES["envia"], "grau": None, **trocados}
    assert depois[(c["id"], ficha["id"], "dados")] == antes[(c["id"], ficha["id"], "dados")]
    assert depois[(ficha["id"], b["id"], "para")] == antes[(ficha["id"], b["id"], "para")]
