"""O que os testes de ativo repetem: entrar por papel, cadastrar o mínimo e registrar."""

from uuid import uuid4

from sqlalchemy import select, update

from app.banco.tabelas_acesso import Papel, Usuario
from app.banco.tabelas_organizacao import N2, Area, LiderDaTorre, Pessoa, Torre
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


def pessoa_owner(sessao, codigo: str = "owner") -> Pessoa:
    """Uma pessoa ligada a uma conta com o perfil Owner: entra na lista de Owners."""
    return pessoa(sessao, usuario=usuario_com_papel(sessao, codigo))


def owner(sessao, ativo_id) -> Usuario:
    """Uma conta com o perfil Owner gravada no campo Owner do ativo: o Owner do ativo."""
    from app.banco.tabelas_ativos import Ativo

    p = pessoa_owner(sessao)
    sessao.get(Ativo, ativo_id).owner_id = p.id
    sessao.flush()
    return sessao.get(Usuario, p.usuario_id)


def responsavel(sessao, ativo_id, *, negocio: bool = False, codigo: str = "comum") -> Usuario:
    """Uma conta ligada como responsável técnico ou de negócio do ativo: só informação."""
    from app.banco.tabelas_ativos import Ativo

    conta = usuario_com_papel(sessao, codigo)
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


def torre_dos_bps(sessao) -> Torre:
    """Uma torre nova marcada como torre dos BPs: a marca sai de quem a tinha (BP, marca)."""
    sessao.execute(update(Torre).where(Torre.business_partners).values(business_partners=False))
    registro = torre(sessao)
    registro.business_partners = True
    sessao.flush()
    return registro


def lider(sessao, torre_id: str, nome: str | None = None) -> LiderDaTorre:
    registro = LiderDaTorre(torre_id=torre_id, nome=nome or f"Líder {sufixo()}", versao=1)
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


def _sessao_do_cliente():
    """A sessão que o cliente de teste usa, ou nula fora dele."""
    from app.banco.sessao import obter_sessao
    from main import app

    fabrica = app.dependency_overrides.get(obter_sessao)
    return fabrica() if fabrica else None


def estrutura_do_registro(sessao=None, *, nova_torre: bool = True) -> dict:
    """Torre com líder e N2, e um Owner da lista de Owners, na sessão do teste, para o registro.

    Sem `nova_torre`, a torre é a do teste: só o owner é criado, e o N2 e o líder ficam com o
    teste. Sem `sessao`, usa a do cliente de teste; sem cliente, devolve vazio e o registro
    pela rota recusa a falta.
    """
    sessao = sessao or _sessao_do_cliente()
    if sessao is None:
        return {}
    estrutura = {"owner_id": str(pessoa_owner(sessao).id)}
    if nova_torre:
        t = torre(sessao)
        estrutura |= {
            "torre_id": t.id,
            "n2_id": n2(sessao, t.id).id,
            "lider_da_torre_id": str(lider(sessao, t.id).id),
        }
    return estrutura


#: "Onde roda" padrão dos testes: as unidades operacionais (`ot`) não geram resposta derivada,
#: então o resto da ficha fica como sem hospedagem.
ONDE_RODA_DOS_TESTES = ["ot"]


def _tecnico_do_registro(sessao, ajustes: dict) -> dict:
    """Um responsável técnico com e-mail, quando o ajuste não diz o técnico nem o "Não sei"."""
    diz = {"responsavel_tecnico_id", "responsavel_tecnico_informado"} & set(ajustes)
    if diz or "responsavel_tecnico" in ajustes.get("campos_nao_sei", ()):
        return {}
    sessao = sessao or _sessao_do_cliente()
    if sessao is None:
        return {}
    return {"responsavel_tecnico_id": str(pessoa(sessao).id)}


def corpo_do_registro(_area_id=None, *, _sessao=None, **ajustes) -> dict:
    """O corpo de um registro válido. `_area_id` sobra de quando o registro levava quem usa.

    Traz o que o registro novo exige: torre com líder e N2 e o owner, de
    `estrutura_do_registro` (com a torre do ajuste, quando ele a diz); o fornecedor nas
    respostas que não o trazem; onde roda quando não é herdado; e "não se aplica" no BP e no
    responsável de negócio que o ajuste não escolhe. `_sessao` serve ao teste sem cliente.
    """
    corpo = {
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
        "familia": "Família de teste",
        # FN-1: o registro exige estes, com o valor ou com "Não sei" (CA-303, CA-307).
        "natureza_declarada": "produto_mercado",
        # CA-443: com a régua de outra natureza, vale a das respostas (o teste que pergunta tira).
        "natureza_que_vale": "respostas",
        # Média e 1 dia não elevam a profundidade nem abrem divergência com a triagem.
        "criticidade": "Média",
        "tolerancia": _TOLERANCIA_DA_CRITICIDADE["Média"],
        "acesso_canal": "servicenow",
        "bp_nao_se_aplica": "bp_n2_id" not in ajustes,
        "responsavel_negocio_nao_se_aplica": not (
            {"responsavel_negocio_id", "responsavel_negocio_informado"} & set(ajustes)
        ),
        **estrutura_do_registro(_sessao, nova_torre="torre_id" not in ajustes),
        **_tecnico_do_registro(_sessao, ajustes),
        **ajustes,
    }
    respostas = dict(corpo["respostas_do_registro"] or {})
    respostas.setdefault("fornecedor", "Fornecedor de teste")
    corpo["respostas_do_registro"] = respostas
    herda = respostas.get("dentro") == "sim" or corpo.get("ferramenta_id")
    if "hospedagens" not in ajustes and not herda:
        corpo["hospedagens"] = list(ONDE_RODA_DOS_TESTES)
    return corpo


def registrar_como_carga(sessao=None, **ajustes) -> dict:
    """Registra pelo caso de uso, sem as exigências da rota (carga, semeador, legado).

    O ativo nasce como os da carga: sem onde roda declarado (com a proposta, se houver, ou
    "a confirmar") e sem os dados que só o modal pergunta. Sem `sessao`, usa a do cliente.

    Returns:
        A ficha, como a rota a devolve em JSON.
    """
    from app.casos_de_uso import provisionar_usuario, registrar_ativo
    from app.esquemas.ativos import RegistroDeAtivo

    sessao = sessao or _sessao_do_cliente()
    autor = provisionar_usuario.carregar(sessao, usuario_com_papel(sessao, "superusuario").id)
    ajustes.setdefault("hospedagens", [])
    bruto = corpo_do_registro(_sessao=sessao, **ajustes)
    # A carga não traz o que só o modal pergunta (FN-1): tipo, criticidade, tolerância, técnico.
    so_do_modal = ("natureza_declarada", "criticidade", "tolerancia", "responsavel_tecnico_id")
    for campo in so_do_modal:
        if campo not in ajustes:
            bruto.pop(campo, None)
    corpo = RegistroDeAtivo.model_validate(bruto)
    return registrar_ativo.registrar(sessao, corpo, autor).model_dump(mode="json")


def registrar(cliente, csrf, area_id=None, **ajustes) -> dict:
    resposta = cliente.post("/api/ativos", json=corpo_do_registro(area_id, **ajustes), headers=csrf)
    assert resposta.status_code == 201, resposta.text
    return resposta.json()


#: Tolerância coerente com cada criticidade, para não abrir a divergência `crit-tol`.
_TOLERANCIA_DA_CRITICIDADE = {
    "Crítica": "Até 4 horas",
    "Alta": "Até 4 horas",
    "Média": "Até 1 dia",
    "Baixa": "Até 3 dias",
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
    # Os dados do modal de registro, que a completude e o selo conferem.
    a.familia = a.familia or "Família de teste"
    if not (a.respostas_do_registro or {}).get("fornecedor"):
        a.respostas_do_registro = {**(a.respostas_do_registro or {}), "fornecedor": "Fornecedor"}
    a.owner_id = a.owner_id or pessoa(sessao).id
    a.bp_nao_se_aplica = a.bp_nao_se_aplica or a.bp_n2_id is None
    a.acesso_canal = a.acesso_canal or "servicenow"
    # Preenchido aqui, o campo deixa de ser "Não sei": o valor e a marca não convivem.
    a.campos_nao_sei = []
    da_torre = sessao.scalars(select(LiderDaTorre).where(LiderDaTorre.torre_id == a.torre_id))
    a.lider_da_torre_id = a.lider_da_torre_id or next((x.id for x in da_torre), None)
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
    o2 = sessao.get(Resposta, (a.id, "o2"))
    if o2 is not None and not o2.complemento:
        o2.complemento = "Empresa terceira de teste"
        sessao.flush()


def editar_o_registro(cliente, csrf, ficha: dict, **corpo):
    """Manda a edição do registro na versão da ficha (PUT, salvar, modal em edição)."""
    return cliente.put(
        f"/api/ativos/{ficha['id']}/registro",
        json={"versao": ficha["versao"], **corpo},
        headers=csrf,
    )


def previa_da_edicao(cliente, csrf, ficha: dict, **corpo):
    """Pede a pré-checagem da edição do registro (faltas, prévia, revisão, conferir)."""
    return cliente.post(
        f"/api/ativos/{ficha['id']}/registro/faltas",
        json={"versao": ficha["versao"], **corpo},
        headers=csrf,
    )


def ativo_relido(sessao, id_):
    """Relê o ativo do banco, sem o que a sessão guardou (recarregar, buscar, atualizar)."""
    from app.banco.tabelas_ativos import Ativo

    sessao.expire_all()
    return sessao.get(Ativo, id_)


def eventos_do_ativo(sessao, id_, tipo: str) -> list:
    """Lista os eventos do ativo de um tipo, na ordem gravada (histórico, trilha, eventos)."""
    from app.banco.tabelas_ativos import AtivoEvento

    return list(
        sessao.scalars(
            select(AtivoEvento)
            .where(AtivoEvento.ativo_id == id_, AtivoEvento.tipo == tipo)
            .order_by(AtivoEvento.id)
        )
    )
