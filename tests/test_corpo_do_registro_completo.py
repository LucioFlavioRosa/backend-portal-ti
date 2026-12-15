"""Registro em fluxo único: o corpo de `POST /api/ativos`, sem banco (CA-203, CA-214)."""

from uuid import UUID

from app.esquemas.ativos import RegistroDeAtivo
from tests.apoio_de_ativos import corpo_do_registro

CAMPOS_DA_PAISAGEM = {
    "n2_id",
    "criticidade",
    "tolerancia",
    "cmdb_codigo",
    "acesso_suporte_url",
    "responsavel_negocio_id",
    "responsavel_negocio_informado",
}


def test_ca203_o_corpo_de_hoje_nao_traz_bloco_novo():
    r = RegistroDeAtivo.model_validate(corpo_do_registro())

    assert r.respostas_da_ficha == []
    assert r.ligacoes == []
    assert r.sem_dados is False
    # FN-1: a criticidade e a tolerância passaram a obrigatórias no registro (CA-303).
    assert not (r.model_fields_set & CAMPOS_DA_PAISAGEM - {"criticidade", "tolerancia"})


def test_ca201_os_blocos_novos_sao_lidos():
    outro = "00000000-0000-0000-0000-00000000000b"
    r = RegistroDeAtivo.model_validate(
        corpo_do_registro(
            n2_id="torre-x-n2",
            criticidade="Alta",
            tolerancia="Até 1 dia",
            cmdb_codigo="CI0001",
            acesso_suporte_url="https://servicos.exemplo.invalid/pedir",
            responsavel_negocio_informado={"nome": "Pessoa X", "email": "x@exemplo.invalid"},
            respostas_da_ficha=[{"pergunta_id": "o2", "valor": "Equipe interna da Aegea"}],
            ligacoes=[
                {
                    "sentido": "envia",
                    "destino_id": outro,
                    "meio": "API / webservice",
                    "observacao": "pedidos",
                },
                {"sentido": "recebe", "destino_externo": "ERP da matriz"},
            ],
        )
    )

    assert r.model_fields_set >= CAMPOS_DA_PAISAGEM - {"responsavel_negocio_id"}
    assert r.respostas_da_ficha[0].pergunta_id == "o2"
    assert r.respostas_da_ficha[0].nao_sei is False
    assert r.ligacoes[0].destino_id == UUID(outro)
    assert r.ligacoes[1].situacao == "ativa"
    assert r.responsavel_negocio_informado.email == "x@exemplo.invalid"
