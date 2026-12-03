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


def owner(sessao, ativo_id, *, negocio: bool = False) -> Usuario:
    """Uma conta Comum ligada como responsável (técnico ou de negócio) do ativo: o owner."""
    from app.banco.tabelas_ativos import Ativo

    conta = usuario_com_papel(sessao, "comum")
    p = pessoa(sessao, usuario=conta)
    a = sessao.get(Ativo, ativo_id)
    if negocio:
        a.responsavel_negocio_id = p.id
    else:
        a.responsavel_tecnico_id = p.id
    sessao.flush()
    return conta


def entra_com_papel(cliente, sessao, codigo: str = "superusuario", *, irrestrito=True):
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


_SEM = object()


def pessoa(sessao, *, usuario: Usuario | None = None, email=_SEM, nome=None) -> Pessoa:
    """Com e-mail, como o responsável precisa ter (refinamento de campos, PR 8)."""
    s = sufixo()
    if email is _SEM:
        email = usuario.email if usuario else f"pessoa.{s}@exemplo.invalid"
    registro = Pessoa(
        nome=nome or f"Pessoa {s}",
        email=email,
        usuario_id=usuario.id if usuario else None,
        versao=1,
    )
    sessao.add(registro)
    sessao.flush()
    return registro


def corpo_do_registro(_area_id=None, **ajustes) -> dict:
    """O corpo de um registro válido. `_area_id` sobra de quando o registro levava quem usa."""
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
        # Para que serve é obrigatório fora do componente: P001 é Novos Negócios.
        "funcoes": ["P001"],
        "produto": {"produto": "nao"},
        "situacao": "em-uso",
        "triagem": ["sim", "nao", "nao_sei", "nao"],
        **ajustes,
    }


def registrar(cliente, csrf, area_id=None, **ajustes) -> dict:
    resposta = cliente.post("/api/ativos", json=corpo_do_registro(area_id, **ajustes), headers=csrf)
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


#: Tolerância coerente com cada criticidade, para não abrir a divergência `crit-tol`.
_TOLERANCIA_DA_CRITICIDADE = {
    "Crítica": "Até 4 h úteis",
    "Alta": "Até 4 h úteis",
    "Média": "1 dia útil",
    "Baixa": "2 dias úteis",
}


def deixar_aprovavel(cliente, ativo_id, sessao=None) -> None:
    """Sem pendências, para o selo poder ser aprovado (refinamento de campos, §6.4).

    Preenche, direto no banco, só o que falta: os seis campos da Camada 1 (ligando uma
    tecnologia, se ela se aplica), onde roda "A confirmar" vira Azure, e as obrigatórias
    ganham a primeira opção. Sem `sessao`, usa a do cliente de teste.
    """
    from app.banco.sessao import obter_sessao
    from app.banco.tabelas_ativos import (
        Ativo,
        AtivoHospedagem,
        AtivoTecnologia,
        Resposta,
        Tecnologia,
    )
    from app.casos_de_uso.ler_ficha import catalogo_de_perguntas
    from main import app

    sessao = sessao or app.dependency_overrides[obter_sessao]()
    a = sessao.get(Ativo, ativo_id)
    if a.torre_id is None:
        a.torre_id = torre(sessao).id
    a.n2_id = a.n2_id or n2(sessao, a.torre_id).id
    a.responsavel_tecnico_id = a.responsavel_tecnico_id or pessoa(sessao).id
    if a.natureza != "componente":
        a.responsavel_negocio_id = a.responsavel_negocio_id or pessoa(sessao).id
    a.criticidade = a.criticidade or "Média"
    a.criticidade_origem = "Plataforma"
    a.tolerancia = a.tolerancia or _TOLERANCIA_DA_CRITICIDADE[a.criticidade]
    a.tolerancia_origem = a.tolerancia_origem or "Plataforma"
    confirmar = sessao.get(AtivoHospedagem, (a.id, "confirmar"))
    if confirmar is not None:
        sessao.delete(confirmar)
        sessao.flush()
        sessao.add(AtivoHospedagem(ativo_id=a.id, hospedagem="azure"))
    sessao.flush()
    pendencias = cliente.get(f"/api/ativos/{ativo_id}").json()["pendencias"]
    if any(p["chave"] == "tecnologias" for p in pendencias):
        s = sufixo()
        t = Tecnologia(
            tipo="banco",
            produto=f"Banco {s}",
            versao="1",
            chave_normalizada=f"banco {s}|1",
            fonte_da_data="página do fabricante",
        )
        sessao.add(t)
        sessao.flush()
        sessao.add(AtivoTecnologia(ativo_id=a.id, tecnologia_id=t.id, origem="pessoa"))
    catalogo = {p.id: p for p in catalogo_de_perguntas(sessao)}
    for p in pendencias:
        if p["tipo"] != "pergunta":
            continue
        q = catalogo[p["chave"]]
        sessao.merge(
            Resposta(
                ativo_id=a.id,
                pergunta_id=q.id,
                valor=(q.opcoes or ("Respondido no teste",))[0],
                nao_sei=False,
                origem="declarada",
                versao=1,
            )
        )
    sessao.flush()
