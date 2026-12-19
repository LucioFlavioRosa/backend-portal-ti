"""Reclassificar e concluir só com a natureza (CA-446 a CA-448).

Reclassificar (`POST /api/ativos/{id}/reclassificacoes`) e Concluir a classificação
(`POST /api/ativos/{id}/classificacao`) aceitam só a natureza, mais o sistema principal quando ela
pede um. A régua, a triagem e a resposta de produto ficam como estão; o selo, o histórico e a
regra da fila são os de sempre. O pedido pela régua e pela triagem também é aceito.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.banco.tabelas_ativos import Ativo, AtivoEvento, Dependencia, Triagem
from app.dominio.classificacao import Classificacao, classificacao_da_natureza
from app.dominio.erros import RegraViolada
from tests import apoio_de_ativos as apoio
from tests.test_camada_1 import _cache_limpo, cliente, sessao  # noqa: F401

SEM_SABER = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ns"}


def _reclassificar(cliente, csrf, ficha: dict, **corpo):  # noqa: F811
    return cliente.post(f"/api/ativos/{ficha['id']}/reclassificacoes", json=corpo, headers=csrf)


def _concluir(cliente, csrf, ficha: dict, **corpo):  # noqa: F811
    return cliente.post(f"/api/ativos/{ficha['id']}/classificacao", json=corpo, headers=csrf)


def _ativo(sessao, id_) -> Ativo:  # noqa: F811
    sessao.expire_all()
    return sessao.get(Ativo, id_)


def _triagens(sessao, id_) -> int:  # noqa: F811
    return sessao.scalar(select(func.count()).select_from(Triagem).where(Triagem.ativo_id == id_))


def _eventos(sessao, id_, tipo: str) -> list[AtivoEvento]:  # noqa: F811
    return list(
        sessao.scalars(
            select(AtivoEvento).where(AtivoEvento.ativo_id == id_, AtivoEvento.tipo == tipo)
        )
    )


def _na_fila(cliente, csrf, **ajustes) -> dict:  # noqa: F811
    ajustes.setdefault("respostas_do_registro", SEM_SABER)
    return apoio.registrar(cliente, csrf, **ajustes)


@pytest.fixture
def csrf(cliente, sessao):  # noqa: F811
    return apoio.entra_com_papel(cliente, sessao)


# Reclassificar ------------------------------------------------------------------------------


def test_ca446_ca447_reclassificar_so_com_a_natureza_grava_e_nao_toca_regua_nem_triagem(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    csrf,
):
    ficha = apoio.registrar(cliente, csrf)
    antes = _ativo(sessao, ficha["id"])
    regua, profundidade = dict(antes.respostas_do_registro), antes.profundidade
    triagens = _triagens(sessao, ficha["id"])

    r = _reclassificar(cliente, csrf, ficha, natureza="desenvolvida")

    assert r.status_code == 201, r.text
    c = r.json()["classificacao"]
    assert c["natureza"] == "desenvolvida"
    assert c["origem"] == "reclassificada"
    assert c["natureza_confirmada"] is True
    depois = _ativo(sessao, ficha["id"])
    assert depois.respostas_do_registro == regua
    assert depois.profundidade == profundidade
    assert _triagens(sessao, ficha["id"]) == triagens
    # Sem resposta de produto para a desenvolvida: nada inventado, fica sem produto digital.
    assert depois.produto_digital is False
    assert depois.modelo_gestao == "ti" and depois.gestao_confirmada is True


def test_ca446_reclassificar_quebra_o_selo_e_conta_no_historico_com_a_justificativa(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    csrf,
):
    ficha = apoio.registrar(cliente, csrf)
    apoio.deixar_aprovavel(cliente, ficha["id"])
    assert cliente.post(f"/api/ativos/{ficha['id']}/selo", headers=csrf).status_code == 200

    r = _reclassificar(cliente, csrf, ficha, natureza="dados", justificativa="Virou um painel")

    assert r.status_code == 201, r.text
    assert r.json()["selo"]["estado"] == "verificar"
    assert "Classificação alterada" in r.json()["selo"]["motivos"][0]
    (evento,) = _eventos(sessao, ficha["id"], "reclassificacao_feita")
    assert evento.texto.startswith("Reclassificação feita por ")
    assert "Produto de mercado" in evento.texto and "Dados e analytics" in evento.texto
    assert evento.dados == {"justificativa": "Virou um painel"}


def test_ca446_extensao_pede_o_sistema_principal(cliente, sessao, csrf):  # noqa: F811
    ficha = apoio.registrar(cliente, csrf)

    r = _reclassificar(cliente, csrf, ficha, natureza="extensao")

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "principal_id"
    assert r.json()["detalhe"] == "Escolha o sistema principal."
    assert _ativo(sessao, ficha["id"]).natureza == "produto_mercado"


def test_ca446_extensao_com_o_principal_liga_herda_a_camada_e_nao_adivinha_o_subtipo(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    csrf,
):
    principal = apoio.registrar(cliente, csrf)
    ficha = apoio.registrar(cliente, csrf)
    regua = dict(_ativo(sessao, ficha["id"]).respostas_do_registro)

    r = _reclassificar(cliente, csrf, ficha, natureza="extensao", principal_id=principal["id"])

    assert r.status_code == 201, r.text
    a = _ativo(sessao, ficha["id"])
    assert a.natureza == "extensao"
    assert str(a.pai_id) == principal["id"]
    # A régua não diz quem fez a parte: o subtipo fica sem resposta.
    assert a.subtipo_extensao is None
    assert a.camada_arquitetura == _ativo(sessao, principal["id"]).camada_arquitetura
    # O principal escolhido não vira resposta da régua.
    assert a.respostas_do_registro == regua


def test_ca446_sem_principal_no_pedido_fica_o_que_o_ativo_ja_tem(cliente, sessao, csrf):  # noqa: F811
    principal = apoio.registrar(cliente, csrf)
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "aegea"}
    ficha = apoio.registrar(cliente, csrf, respostas_do_registro=regua)
    assert _ativo(sessao, ficha["id"]).natureza == "extensao"

    r = _reclassificar(cliente, csrf, ficha, natureza="modulo")

    assert r.status_code == 201, r.text
    a = _ativo(sessao, ficha["id"])
    assert a.natureza == "modulo" and str(a.pai_id) == principal["id"]
    assert a.subtipo_extensao is None

    r = _reclassificar(cliente, csrf, ficha, natureza="extensao")

    assert r.status_code == 201, r.text
    a = _ativo(sessao, ficha["id"])
    # O subtipo sai de quem fez a parte, como a pessoa respondeu na régua.
    assert a.natureza == "extensao" and a.subtipo_extensao == "aegea"
    assert str(a.pai_id) == principal["id"]


def test_ca446_sair_de_extensao_desliga_o_principal(cliente, sessao, csrf):  # noqa: F811
    principal = apoio.registrar(cliente, csrf)
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "outro"}
    ficha = apoio.registrar(cliente, csrf, respostas_do_registro=regua)

    r = _reclassificar(cliente, csrf, ficha, natureza="produto_mercado")

    assert r.status_code == 201, r.text
    a = _ativo(sessao, ficha["id"])
    assert a.natureza == "produto_mercado"
    assert a.pai_id is None and a.subtipo_extensao is None and a.parte_de_id is None
    assert a.respostas_do_registro["pai"] == principal["id"]


def test_ca446_componente_fica_com_a_gestao_da_ti(cliente, sessao, csrf):  # noqa: F811
    ficha = apoio.registrar(cliente, csrf, modelo_gestao="compartilhada")

    r = _reclassificar(cliente, csrf, ficha, natureza="componente")

    assert r.status_code == 201, r.text
    assert _ativo(sessao, ficha["id"]).modelo_gestao == "ti"


def test_ca446_a_gestao_enviada_vale(cliente, sessao, csrf):  # noqa: F811
    ficha = apoio.registrar(cliente, csrf)

    r = _reclassificar(cliente, csrf, ficha, natureza="desenvolvida", modelo_gestao="compartilhada")

    assert r.status_code == 201, r.text
    assert _ativo(sessao, ficha["id"]).modelo_gestao == "compartilhada"


@pytest.mark.parametrize(
    ("corpo", "campo", "frase"),
    [
        ({"natureza": "nao_existe"}, "natureza", "Escolha o tipo entre as opções da lista."),
        ({"natureza": "desenvolvida", "principal_id": "P"}, "principal_id", "O sistema principal vale só para módulo e extensão."),  # noqa: E501
        ({"natureza": "modulo", "principal_id": "00000000-0000-4000-8000-000000000000"}, "principal_id", "Escolha um sistema principal que exista no inventário."),  # noqa: E501
        ({"natureza": "desenvolvida", "modelo_gestao": "nao_existe"}, "modelo_gestao", "Escolha o modelo de gestão."),  # noqa: E501
        ({"natureza": "desenvolvida", "triagem": ["sim", "sim", "sim", "sim"]}, "natureza", "Mande só o tipo, sem as respostas da régua e a triagem."),  # noqa: E501
        ({"natureza": "desenvolvida", "respostas_do_registro": {}}, "natureza", "Mande só o tipo, sem as respostas da régua e a triagem."),  # noqa: E501
        ({"natureza": "desenvolvida", "produto": {}}, "natureza", "Mande só o tipo, sem as respostas da régua e a triagem."),  # noqa: E501
        ({}, "natureza", "Escolha o tipo."),
        ({"respostas_do_registro": SEM_SABER}, "natureza", "Escolha o tipo."),
        ({"principal_id": "P"}, "natureza", "Escolha o tipo."),
        ({"respostas_do_registro": SEM_SABER, "triagem": ["nao"] * 4, "principal_id": "P"}, "principal_id", "O sistema principal vai junto com o tipo escolhido."),  # noqa: E501
        ({"natureza": "desenvolvida", "modelo_gestao": ""}, "modelo_gestao", "Escolha o modelo de gestão."),  # noqa: E501
    ],
)
def test_ca446_recusas_dizem_o_campo_e_nao_gravam(cliente, sessao, csrf, corpo, campo, frase):  # noqa: F811
    principal = apoio.registrar(cliente, csrf)
    ficha = apoio.registrar(cliente, csrf)
    if corpo.get("principal_id") == "P":
        corpo = {**corpo, "principal_id": principal["id"]}

    r = _reclassificar(cliente, csrf, ficha, **corpo)

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == campo
    assert r.json()["detalhe"] == frase
    assert _ativo(sessao, ficha["id"]).natureza == "produto_mercado"
    assert _eventos(sessao, ficha["id"], "reclassificacao_feita") == []


def test_ca446_principal_desativado_e_recusado(cliente, sessao, csrf):  # noqa: F811
    principal = apoio.registrar(cliente, csrf)
    desativar = {"versao": principal["versao"]}
    url = f"/api/ativos/{principal['id']}/desativacao"
    assert cliente.post(url, json=desativar, headers=csrf).status_code == 200
    ficha = apoio.registrar(cliente, csrf)

    r = _reclassificar(cliente, csrf, ficha, natureza="modulo", principal_id=principal["id"])

    assert r.status_code == 422, r.text
    assert "desativado" in r.json()["detalhe"]


def test_ca446_o_ativo_nao_fica_dentro_dele_mesmo(cliente, sessao, csrf):  # noqa: F811
    ficha = apoio.registrar(cliente, csrf)

    r = _reclassificar(cliente, csrf, ficha, natureza="modulo", principal_id=ficha["id"])

    assert r.status_code == 422, r.text
    assert "dentro dele mesmo" in r.json()["detalhe"]


def test_ca446_reclassificar_quem_esta_na_fila_segue_409(cliente, sessao, csrf):  # noqa: F811
    ficha = _na_fila(cliente, csrf)

    r = _reclassificar(cliente, csrf, ficha, natureza="desenvolvida")

    assert r.status_code == 409, r.text
    assert "conclua a classificação" in r.json()["detalhe"]


def test_ca446_na_fila_pela_gestao_o_409_vem_antes_do_corpo(cliente, sessao, csrf):  # noqa: F811
    ficha = apoio.registrar(cliente, csrf, modelo_gestao="ns")

    r = _reclassificar(cliente, csrf, ficha, natureza="nao_existe")

    assert r.status_code == 409, r.text


def test_ca446_a_resposta_de_produto_gravada_decide_o_produto_digital(cliente, sessao, csrf):  # noqa: F811
    regua = {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"}
    ficha = apoio.registrar(cliente, csrf, respostas_do_registro=regua, produto={"produto": "sim"})
    assert _ativo(sessao, ficha["id"]).produto_digital is True

    assert _reclassificar(cliente, csrf, ficha, natureza="produto_mercado").status_code == 201
    assert _ativo(sessao, ficha["id"]).produto_digital is False

    assert _reclassificar(cliente, csrf, ficha, natureza="desenvolvida").status_code == 201
    a = _ativo(sessao, ficha["id"])
    assert a.produto_digital is True
    assert a.respostas_do_registro["produto"] == {"produto": "sim"}


def test_ca446_a_camada_fica_sem_mudar_natureza_nem_principal_e_segue_o_novo_principal(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    csrf,
):
    um, outro = apoio.registrar(cliente, csrf), apoio.registrar(cliente, csrf)
    for ficha_do_principal, camada in ((um, "front"), (outro, "integ")):
        _ativo(sessao, ficha_do_principal["id"]).camada_arquitetura = camada
        sessao.flush()
    ficha = apoio.registrar(cliente, csrf)
    _reclassificar(cliente, csrf, ficha, natureza="modulo", principal_id=um["id"])
    assert _ativo(sessao, ficha["id"]).camada_arquitetura == "front"
    _ativo(sessao, ficha["id"]).camada_arquitetura = "seg"
    sessao.flush()

    r = _reclassificar(cliente, csrf, ficha, natureza="modulo", modelo_gestao="compartilhada")

    assert r.status_code == 201, r.text
    assert _ativo(sessao, ficha["id"]).camada_arquitetura == "seg"

    r = _reclassificar(cliente, csrf, ficha, natureza="modulo", principal_id=outro["id"])

    assert r.status_code == 201, r.text
    assert _ativo(sessao, ficha["id"]).camada_arquitetura == "integ"


def test_ca446_o_parte_de_vira_o_principal_do_modulo(cliente, sessao, csrf):  # noqa: F811
    solucao = apoio.registrar(
        cliente,
        csrf,
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"},
    )
    regua = {"campo": "nao", "dentro": "sim", "pai": solucao["id"], "quemDentro": "aegea"}
    ficha = apoio.registrar(cliente, csrf, respostas_do_registro=regua)
    assert str(_ativo(sessao, ficha["id"]).parte_de_id) == solucao["id"]

    r = _reclassificar(cliente, csrf, ficha, natureza="modulo")

    assert r.status_code == 201, r.text
    a = _ativo(sessao, ficha["id"])
    assert str(a.pai_id) == solucao["id"] and a.parte_de_id is None


def test_ca446_o_pai_da_regua_sem_rodar_dentro_de_outro_nao_vira_principal(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    csrf,
):
    principal = apoio.registrar(cliente, csrf)
    ficha = apoio.registrar(cliente, csrf)
    a = _ativo(sessao, ficha["id"])
    a.respostas_do_registro = {**a.respostas_do_registro, "pai": principal["id"]}
    sessao.flush()

    r = _reclassificar(cliente, csrf, ficha, natureza="modulo")

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "principal_id"


def test_ca447_o_ativo_da_carga_sem_triagem_reclassifica(cliente, sessao, csrf):  # noqa: F811
    ficha = apoio.registrar_como_carga(sessao)
    sessao.execute(Triagem.__table__.delete().where(Triagem.ativo_id == ficha["id"]))
    a = _ativo(sessao, ficha["id"])
    profundidade = a.profundidade

    r = _reclassificar(cliente, csrf, ficha, natureza="dados")

    assert r.status_code == 201, r.text
    a = _ativo(sessao, ficha["id"])
    assert a.natureza == "dados" and a.profundidade == profundidade
    assert _triagens(sessao, ficha["id"]) == 0


def test_ca446_o_principal_desativado_que_so_esta_na_regua_sem_dentro_e_recusado(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    csrf,
):
    principal = apoio.registrar(cliente, csrf)
    url = f"/api/ativos/{principal['id']}/desativacao"
    cliente.post(url, json={"versao": principal["versao"]}, headers=csrf)
    ficha = apoio.registrar(cliente, csrf)
    a = _ativo(sessao, ficha["id"])
    a.respostas_do_registro = {**a.respostas_do_registro, "pai": principal["id"]}
    sessao.flush()

    r = _reclassificar(cliente, csrf, ficha, natureza="modulo", principal_id=principal["id"])

    assert r.status_code == 422, r.text
    assert "desativado" in r.json()["detalhe"]


def test_ca446_na_fila_com_quem_usa_o_409_vem_antes(cliente, sessao, csrf):  # noqa: F811
    sistema, ficha = apoio.registrar(cliente, csrf), _na_fila(cliente, csrf)

    r = _reclassificar(
        cliente, csrf, ficha, natureza="componente", sistemas_que_usam=[sistema["id"]]
    )

    assert r.status_code == 409, r.text


def _autor(sessao):  # noqa: F811
    from app.casos_de_uso import provisionar_usuario

    return provisionar_usuario.carregar(sessao, apoio.usuario_com_papel(sessao, "superusuario").id)


def test_ca446_corrigir_a_gestao_pela_divergencia_mantem_a_natureza_escolhida(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    csrf,
):
    from app.casos_de_uso.classificar_ativo import reclassificar_pela_divergencia

    principal = apoio.registrar(cliente, csrf)
    ficha = apoio.registrar(cliente, csrf)
    _reclassificar(cliente, csrf, ficha, natureza="modulo", principal_id=principal["id"])
    triagens = _triagens(sessao, ficha["id"])

    a = _ativo(sessao, ficha["id"])
    # O produto na forma antiga, como nos ativos gravados antes de uma pergunta só.
    antigo = {"po": "sim", "backlog": "nao", "metrica": "sim"}
    regua = {**a.respostas_do_registro, "produto": antigo}
    a.respostas_do_registro = regua
    sessao.flush()
    patch = {"modelo_gestao": "compartilhada"}
    reclassificar_pela_divergencia(sessao, a, patch=patch, autor=_autor(sessao))
    sessao.flush()

    a = _ativo(sessao, ficha["id"])
    assert a.natureza == "modulo" and str(a.pai_id) == principal["id"]
    assert a.modelo_gestao == "compartilhada"
    assert a.respostas_do_registro == regua
    # A correção da gestão não grava uma triagem que ninguém respondeu.
    assert _triagens(sessao, ficha["id"]) == triagens


def test_ca446_corrigir_uma_pergunta_da_triagem_nao_toca_a_regua(cliente, sessao, csrf):  # noqa: F811
    from app.casos_de_uso.classificar_ativo import reclassificar_pela_divergencia

    ficha = apoio.registrar(cliente, csrf)
    _reclassificar(cliente, csrf, ficha, natureza="dados")
    a = _ativo(sessao, ficha["id"])
    regua = dict(a.respostas_do_registro)

    patch = {"pergunta": 0, "valor": "nao"}
    reclassificar_pela_divergencia(sessao, a, patch=patch, autor=_autor(sessao))
    sessao.flush()

    a = _ativo(sessao, ficha["id"])
    assert a.natureza == "dados"
    assert a.respostas_do_registro == regua
    vigente = sessao.scalar(
        select(Triagem).where(Triagem.ativo_id == ficha["id"], Triagem.vigente)
    )
    assert vigente.respostas[0] == "nao"


def test_ca446_o_pai_da_regua_sem_dentro_nao_isenta_o_principal_desativado_na_edicao(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    csrf,
):
    principal = apoio.registrar(cliente, csrf)
    url = f"/api/ativos/{principal['id']}/desativacao"
    cliente.post(url, json={"versao": principal["versao"]}, headers=csrf)
    ficha = apoio.registrar(cliente, csrf)
    a = _ativo(sessao, ficha["id"])
    a.respostas_do_registro = {**a.respostas_do_registro, "pai": principal["id"]}
    sessao.flush()
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "mesmo"}

    r = cliente.put(
        f"/api/ativos/{ficha['id']}/registro",
        json={
            "versao": _ativo(sessao, ficha["id"]).versao,
            "respostas_do_registro": regua,
            "natureza_que_vale": "informado",
        },
        headers=csrf,
    )

    assert r.status_code == 422, r.text
    assert "desativado" in r.json()["detalhe"]


def test_ca447_corrigir_a_gestao_pela_divergencia_sem_triagem(cliente, sessao, csrf):  # noqa: F811
    from app.casos_de_uso.classificar_ativo import reclassificar_pela_divergencia

    ficha = apoio.registrar(cliente, csrf)
    sessao.execute(Triagem.__table__.delete().where(Triagem.ativo_id == ficha["id"]))
    a = _ativo(sessao, ficha["id"])
    profundidade = a.profundidade

    reclassificar_pela_divergencia(
        sessao, a, patch={"modelo_gestao": "compartilhada"}, autor=_autor(sessao)
    )
    sessao.flush()

    a = _ativo(sessao, ficha["id"])
    assert a.modelo_gestao == "compartilhada" and a.profundidade == profundidade
    assert _triagens(sessao, ficha["id"]) == 0


def test_ca446_editar_o_registro_depois_mantem_o_principal_escolhido(cliente, sessao, csrf):  # noqa: F811
    um, outro = apoio.registrar(cliente, csrf), apoio.registrar(cliente, csrf)
    regua = {"campo": "nao", "dentro": "sim", "pai": um["id"], "quemDentro": "mesmo"}
    ficha = apoio.registrar(cliente, csrf, respostas_do_registro=regua)
    r = _reclassificar(cliente, csrf, ficha, natureza="modulo", principal_id=outro["id"])
    assert r.status_code == 201, r.text

    corpo = {"versao": r.json()["versao"], "modelo_gestao": "compartilhada"}
    r = cliente.put(f"/api/ativos/{ficha['id']}/registro", json=corpo, headers=csrf)

    assert r.status_code == 200, r.text
    a = _ativo(sessao, ficha["id"])
    assert a.natureza == "modulo" and str(a.pai_id) == outro["id"]
    assert a.modelo_gestao == "compartilhada"
    assert a.respostas_do_registro["pai"] == um["id"]


# Concluir a classificação -------------------------------------------------------------------


def test_ca446_ca447_concluir_so_com_a_natureza_tira_da_fila(cliente, sessao, csrf):  # noqa: F811
    ficha = _na_fila(cliente, csrf)
    triagens = _triagens(sessao, ficha["id"])

    r = _concluir(cliente, csrf, ficha, natureza="produto_mercado")

    assert r.status_code == 200, r.text
    f = r.json()
    assert f["na_fila"] is False
    assert f["classificacao"]["natureza"] == "produto_mercado"
    assert f["classificacao"]["origem"] == "fila"
    a = _ativo(sessao, ficha["id"])
    # A régua segue com o "Não sei" que a pessoa deu.
    assert a.respostas_do_registro["quem"] == "ns"
    assert _triagens(sessao, ficha["id"]) == triagens
    assert len(_eventos(sessao, ficha["id"], "classificacao_concluida")) == 1
    assert _eventos(sessao, ficha["id"], "reclassificacao_feita") == []


def test_ca446_concluir_sem_gestao_pede_a_gestao(cliente, sessao, csrf):  # noqa: F811
    ficha = apoio.registrar(cliente, csrf, modelo_gestao="ns")
    assert _ativo(sessao, ficha["id"]).modelo_gestao is None

    r = _concluir(cliente, csrf, ficha, natureza="produto_mercado")

    assert r.status_code == 422, r.text
    assert r.json()["campo"] == "modelo_gestao"

    r = _concluir(cliente, csrf, ficha, natureza="produto_mercado", modelo_gestao="ti")

    assert r.status_code == 200, r.text
    assert r.json()["na_fila"] is False


def test_ca446_concluir_modulo_usa_o_principal_respondido_na_regua(cliente, sessao, csrf):  # noqa: F811
    principal = apoio.registrar(cliente, csrf)
    regua = {"campo": "nao", "dentro": "sim", "pai": principal["id"], "quemDentro": "ns"}
    ficha = _na_fila(cliente, csrf, respostas_do_registro=regua)

    r = _concluir(cliente, csrf, ficha, natureza="modulo")

    assert r.status_code == 200, r.text
    assert str(_ativo(sessao, ficha["id"]).pai_id) == principal["id"]


def test_ca446_concluir_fora_da_fila_segue_409(cliente, sessao, csrf):  # noqa: F811
    ficha = apoio.registrar(cliente, csrf)

    assert _concluir(cliente, csrf, ficha, natureza="dados").status_code == 409


def test_ca446_concluir_componente_liga_quem_usa(cliente, sessao, csrf):  # noqa: F811
    sistema = apoio.registrar(cliente, csrf)
    ficha = _na_fila(cliente, csrf)

    r = _concluir(cliente, csrf, ficha, natureza="componente", sistemas_que_usam=[sistema["id"]])

    assert r.status_code == 200, r.text
    assert _ativo(sessao, ficha["id"]).modelo_gestao == "ti"
    ligacao = select(func.count()).where(
        Dependencia.origem_id == ficha["id"], Dependencia.destino_id == sistema["id"]
    )
    assert sessao.scalar(ligacao) == 1


# O pedido pela régua -----------------------------------------------------------------------


def test_ca446_o_pedido_pela_regua_continua_valendo(cliente, sessao, csrf):  # noqa: F811
    ficha = apoio.registrar(cliente, csrf)
    corpo = {
        "respostas_do_registro": {"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ti"},
        "modelo_gestao": "ti",
        "produto": {"produto": "nao"},
        "triagem": ["sim", "sim", "sim", "nao_sei"],
    }

    r = _reclassificar(cliente, csrf, ficha, **corpo)

    assert r.status_code == 201, r.text
    assert r.json()["classificacao"]["natureza"] == "desenvolvida"
    assert r.json()["classificacao"]["profundidade"] == "profunda"


# Permissões (CA-448) ------------------------------------------------------------------------


@pytest.mark.parametrize("quem", ["superusuario", "owner_do_ativo"])
def test_ca448_superusuario_e_owner_do_ativo_reclassificam_e_concluem(
    cliente,  # noqa: F811
    sessao,  # noqa: F811
    csrf,
    quem,
):
    fora, na_fila = apoio.registrar(cliente, csrf), _na_fila(cliente, csrf)
    for ficha, enviar, natureza, status in (
        (fora, _reclassificar, "desenvolvida", 201),
        (na_fila, _concluir, "produto_mercado", 200),
    ):
        h = csrf
        if quem == "owner_do_ativo":
            h = apoio.entra(cliente, apoio.owner(sessao, ficha["id"]))

        r = enviar(cliente, h, ficha, natureza=natureza)

        assert r.status_code == status, r.text
        assert _ativo(sessao, ficha["id"]).natureza == natureza


@pytest.mark.parametrize("papel", ["owner", "comum"])
def test_ca448_owner_de_outro_ativo_e_comum_levam_403(cliente, sessao, csrf, papel):  # noqa: F811
    fora, na_fila = apoio.registrar(cliente, csrf), _na_fila(cliente, csrf)
    h = apoio.entra_com_papel(cliente, sessao, papel)

    assert _reclassificar(cliente, h, fora, natureza="desenvolvida").status_code == 403
    assert _concluir(cliente, h, na_fila, natureza="produto_mercado").status_code == 403
    # O 403 vem antes da conferência do corpo.
    assert _reclassificar(cliente, h, fora, natureza="nao_existe").status_code == 403
    assert _concluir(cliente, h, na_fila, natureza="nao_existe").status_code == 403
    assert _ativo(sessao, fora["id"]).natureza == "produto_mercado"
    assert _ativo(sessao, na_fila["id"]).natureza is None


# A regra pura (sem banco) ----------------------------------------------------------------


def test_ca446_a_natureza_sem_principal_nao_liga_a_ninguem():
    atual = Classificacao(natureza="extensao", pai="p", subtipo="terceiro")

    c = classificacao_da_natureza("dados", principal="p", atual=atual, quem_dentro="outro")

    assert c == Classificacao(natureza="dados")


def test_ca446_o_parte_de_fica_so_enquanto_continua_desenvolvida():
    atual = Classificacao(natureza="desenvolvida", parte_de="s")

    sem_principal = {"principal": None, "atual": atual, "quem_dentro": None}

    mesma = classificacao_da_natureza("desenvolvida", **sem_principal)
    outra = classificacao_da_natureza("produto_mercado", **sem_principal)

    assert mesma.parte_de == "s"
    assert outra.parte_de is None


@pytest.mark.parametrize(
    ("atual", "quem_dentro", "subtipo"),
    [
        (Classificacao(natureza="extensao", pai="p", subtipo="terceiro"), "aegea", "terceiro"),
        (Classificacao(natureza="modulo", pai="p"), "outro", "terceiro"),
        (Classificacao(natureza="modulo", pai="p"), "aegea", "aegea"),
        (Classificacao(natureza="modulo", pai="p"), "ns", None),
        (Classificacao(natureza="produto_mercado"), None, None),
    ],
)
def test_ca446_o_subtipo_da_extensao_vem_do_que_existe_sem_adivinhar(atual, quem_dentro, subtipo):
    c = classificacao_da_natureza("extensao", principal="p", atual=atual, quem_dentro=quem_dentro)

    assert c == Classificacao(natureza="extensao", pai="p", subtipo=subtipo)


@pytest.mark.parametrize("natureza", ["modulo", "extensao"])
def test_ca446_modulo_e_extensao_sem_principal_sao_recusados(natureza):
    with pytest.raises(RegraViolada) as erro:
        classificacao_da_natureza(
            natureza, principal=None, atual=Classificacao(), quem_dentro="outro"
        )

    assert erro.value.campo == "principal_id"
