"""O que os testes de ativo repetem: entrar por papel, cadastrar o mínimo e registrar."""

from uuid import uuid4

from sqlalchemy import select

from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_organizacao import N2, Area, Pessoa, Torre
from app.seguranca import sessao_assinada
from tests.test_acesso_http import SEGREDO


def sufixo() -> str:
    return uuid4().hex[:8]


def usuario_com_papel(sessao, codigo: str | None, *, irrestrito=True) -> Usuario:
    papel = sessao.scalars(select(Papel).where(Papel.codigo == codigo)).first() if codigo else None
    registro = Usuario(
        entra_object_id=f"oid-{uuid4().hex}",
        email=f"{uuid4().hex[:10]}@exemplo.invalid",
        nome="Pessoa de Teste",
        papel_id=papel.id if papel else None,
        acesso_irrestrito=irrestrito and bool(papel),
    )
    sessao.add(registro)
    sessao.flush()
    return registro


def entra(cliente, usuario: Usuario) -> dict[str, str]:
    cookie = sessao_assinada.assinar(sessao_assinada.nova_sessao(usuario.id), SEGREDO)
    cliente.cookies.set(sessao_assinada.NOME_DO_COOKIE, cookie)
    return {"X-CSRF-Token": sessao_assinada.ler(cookie, SEGREDO).csrf}


def entra_com_papel(cliente, sessao, codigo: str = "plataforma", *, irrestrito=True):
    return entra(cliente, usuario_com_papel(sessao, codigo, irrestrito=irrestrito))


def area(sessao) -> Area:
    registro = Area(nome=f"Área {sufixo()}", sinonimos=[], versao=1)
    sessao.add(registro)
    sessao.flush()
    return registro


def torre(sessao, *, ativo=True) -> Torre:
    s = sufixo()
    registro = Torre(id=f"torre-{s}", nome=f"Torre {s}", ativo=ativo, versao=1)
    sessao.add(registro)
    sessao.flush()
    return registro


def n2(sessao, torre_id: str) -> N2:
    s = sufixo()
    registro = N2(id=f"{torre_id}-{s}", torre_id=torre_id, nome=f"N2 {s}", versao=1)
    sessao.add(registro)
    sessao.flush()
    return registro


def pessoa(sessao, *, usuario: Usuario | None = None) -> Pessoa:
    registro = Pessoa(
        nome=f"Pessoa {sufixo()}",
        email=usuario.email if usuario else None,
        usuario_id=usuario.id if usuario else None,
        versao=1,
    )
    sessao.add(registro)
    sessao.flush()
    return registro


def corpo_do_registro(area_id, **ajustes) -> dict:
    return {
        "nome": f"Sistema {sufixo()}",
        "descricao": "Faz o trabalho de teste",
        "instancia_propria": False,
        "respostas_do_registro": {
            "campo": "nao",
            "dentro": "nao",
            "uso": "e",
            "quem": "fornecedor",
        },
        "modelo_gestao": "ti",
        "areas": [str(area_id)],
        "produto": {"po": "nao", "backlog": "nao", "metrica": "nao"},
        "triagem": ["sim", "nao", "nao_sei", "nao"],
        **ajustes,
    }


def registrar(cliente, csrf, area_id, **ajustes) -> dict:
    resposta = cliente.post("/api/ativos", json=corpo_do_registro(area_id, **ajustes), headers=csrf)
    assert resposta.status_code == 201, resposta.text
    return resposta.json()
