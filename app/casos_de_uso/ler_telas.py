"""As telas de leitura: todas partem da mesma base, então não têm como discordar (§13)."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Tecnologia
from app.banco.tabelas_organizacao import Pessoa
from app.banco.tabelas_vocabulario import (
    BlocoDeCapability,
    CamadaArquitetura,
    Funcao,
    Hospedagem,
    ModeloGestao,
    Natureza,
    Radar,
    SituacaoAtivo,
    TipoTecnologia,
)
from app.casos_de_uso import simular_parada
from app.casos_de_uso.manter_organizacao import GRUPO_DE_BPS, nome_do_lider
from app.dominio.avaliacao import cobertura
from app.dominio.busca_por_palavras import contem_o_termo
from app.dominio.catalogo import FONTE_DA_PROPOSTA, nome_da_tecnologia, situacao_de_suporte
from app.dominio.classificacao import em_ordem_de_plataforma, pode_ser_plataforma
from app.dominio.erros import NaoAutorizado
from app.dominio.identidade import UsuarioAtual
from app.dominio.inventario import (
    FORA_DO_PADRAO,
    SEM_SUPORTE_PADRAO,
    TODAS_AS_TORRES,
    AtivoNaBase,
    BaseDoInventario,
    EstruturaDaBase,
    LiderNaBase,
    N2NaBase,
    Recorte,
    porcentagem,
    torre_aparece_nas_telas,
)
from app.dominio.nome_do_ativo import nome_normalizado
from app.dominio.plataformas import GRUPOS, plataformas, riscos
from app.dominio.politica import PENDENCIAS_DE_TODOS, alcance_das_pendencias
from app.dominio.relogio import Relogio, RelogioDoSistema, somar_meses
from app.esquemas.leituras import (
    Agrupado,
    AnelRadar,
    Arvore,
    AtividadeDaAvaliacao,
    AtivoDaBase,
    AtivoMini,
    AtivoNoRisco,
    AvaliacaoSaida,
    BlocoNoMapa,
    BuscaSaida,
    CamadaNaMatriz,
    CapabilitiesSaida,
    CelulaOnde,
    CelulaRisco,
    Destaques,
    FichaACompletar,
    FuncaoNoMapa,
    GrupoDaBase,
    GrupoNaPlataforma,
    GrupoNoMapa,
    HospedagemNaMatriz,
    IndicadorDaAvaliacao,
    IndicadorDoInicio,
    InicioSaida,
    ItemNaPlataforma,
    ItemRadar,
    LiderNaArvore,
    LinhaDoTempo,
    MinhaFicha,
    MinhasFichasSaida,
    N2NaArvore,
    Numero,
    NumerosDoInicio,
    OndeRodaResumo,
    OndeRodaSaida,
    PadroesEmUso,
    PadroesSaida,
    PlataformaSaida,
    PlataformasSaida,
    PontoDestaque,
    ResultadoDaBusca,
    RiscoSaida,
    Rotulo,
    Sinal,
    TechForBusinessSaida,
    Tempo,
    TorreNaArvore,
)

_SISTEMA = RelogioDoSistema()
RANKING_DE_FICHAS = 6
TAMANHO_DA_PAGINA = 50
DIAS_DO_SELO_VENCENDO = 30
JANELA_DE_12_MESES = timedelta(days=365)
A_DEFINIR = "A definir"
CRITICO_RODA = (
    "sistema crítico ou de alta criticidade roda",
    "sistemas críticos ou de alta criticidade rodam",
)
LINHAS_DE_RISCO = (
    ("Crítica", "Crítica"),
    ("Alta", "Alta"),
    ("Média", "Média"),
    ("Baixa", "Baixa"),
    ("", "Criticidade a definir"),
)
COLUNAS_DE_RISCO = (
    ("sem", "Sem suporte"),
    ("estendido", "Só suporte estendido"),
    ("excecao", "Risco aceito (exceção)"),
    ("proximo", "Fim em 12 meses"),
    ("suportado", "Suportado"),
    ("desconhecida", "Data desconhecida"),
    ("sem-dado", "Tecnologias não informadas"),
)
ROTULOS_DE_AGRUPAMENTO = {
    "resp": "Responsável técnico",
    "natureza": "Natureza do ativo",
    "gestao": "Modelo de gestão",
    "status": "Status",
    "torre": "Torre",
}


def _plural(n: int, um: str, varios: str) -> str:
    return f"{n} {um if n == 1 else varios}"


def _ids(lista: Sequence[AtivoNaBase]) -> list[UUID]:
    return [a.id for a in lista]


def _numero(lista: Sequence[AtivoNaBase]) -> Numero:
    return Numero(n=len(lista), ids=_ids(lista))


def _media(lista: Sequence[AtivoNaBase]) -> int:
    return round(sum(a.completude for a in lista) / len(lista) * 100) if lista else 0


def _texto_da_base(n: int, base: Sequence[AtivoNaBase], recorte: Recorte) -> str:
    if recorte.e_o_padrao:
        confirmar = sum(1 for a in base if a.situacao == "confirmar")
        fora = sum(1 for a in base if a.situacao == "desativado")
        return (
            f"Base: {n} sistemas ativos · "
            f"fora: {confirmar} sem resposta, {fora} descontinuados"
        )
    return f"Base: {n} sistemas no filtro · fora da base: {len(base) - n}"


def ativos(
    todos: Sequence[AtivoNaBase],
    recorte: Recorte,
    *,
    natureza: str | None = None,
    camada: str | None = None,
    hospedagem: str | None = None,
    q: str | None = None,
    pagina: int | None = None,
    limite: int | None = None,
    plataforma: bool = False,
    a_confirmar: bool = False,
    sem_uso_90d: bool = False,
) -> list[AtivoDaBase]:
    lista = recorte.aplicar(todos)
    if a_confirmar:
        lista = [a for a in lista if a.a_confirmar]
    if sem_uso_90d:
        lista = [a for a in lista if a.sem_uso_90d]
    if natureza:
        lista = [a for a in lista if a.natureza == natureza]
    if plataforma:
        # Antes do limite: senão a plataforma certa sai cortada (ajustes pós-teste, D6).
        lista = em_ordem_de_plataforma(
            [a for a in lista if pode_ser_plataforma(a.natureza)], lambda a: a.natureza
        )
    if camada:
        lista = [a for a in lista if a.camada == camada]
    if hospedagem:
        lista = [a for a in lista if hospedagem in a.hospedagens]
    termo = nome_normalizado(q or "")
    if termo:
        lista = [a for a in lista if contem_o_termo(nome_normalizado(a.nome), termo)]
    if pagina:
        inicio_da_pagina = (pagina - 1) * TAMANHO_DA_PAGINA
        lista = lista[inicio_da_pagina : inicio_da_pagina + TAMANHO_DA_PAGINA]
    return [_ativo_da_base(a) for a in lista[:limite]]


def _ativo_da_base(a: AtivoNaBase) -> AtivoDaBase:
    return AtivoDaBase(
        id=a.id,
        nome=a.nome,
        descricao=a.descricao,
        tipo=a.tipo,
        situacao=a.situacao,
        torre_id=a.torre_id,
        torre_nome=a.torre_nome,
        n2_id=a.n2_id,
        n2_nome=a.n2_nome,
        owner=a.owner,
        responsavel_tecnico=a.responsavel_tecnico,
        responsavel_negocio=a.responsavel_negocio,
        cmdb_codigo=a.cmdb,
        criticidade=a.criticidade,
        tolerancia=a.tolerancia,
        camada_arquitetura=a.camada,
        natureza=a.natureza,
        natureza_confirmada=a.natureza_confirmada,
        pai_id=a.pai_id,
        subtipo_extensao=a.subtipo,
        modelo_gestao=a.modelo_gestao,
        profundidade=a.profundidade,
        hospedagens=list(a.hospedagens),
        hospedagem_confirmada=a.hospedagem_confirmada,
        funcoes=list(a.funcoes),
        completude=round(a.completude * 100),
        pendencias=a.pendencias,
        divergencias_abertas=len(a.divergencias),
        selo=a.selo,
        suporte=a.suporte,
        radar=a.radar,
        na_fila=a.na_fila,
        critico=a.critico,
        sem_responsavel=a.sem_responsavel,
        a_confirmar=a.a_confirmar,
        sem_uso_90d=a.sem_uso_90d,
    )


def _nome_do_grupo(a: AtivoNaBase) -> str:
    """Diz o nome do grupo de fichas a completar do ativo ("Torre · N2", Sem torre, sem N2)."""
    torre = a.torre_nome or "Sem torre"
    return f"{torre} · {a.n2_nome}" if a.n2_nome else f"{torre} · sem N2"


def _por_torre(lista: Sequence[AtivoNaBase]) -> str:
    contagem = Counter(a.torre_nome or "sem torre" for a in lista)
    return ", ".join(f"{t} ({n})" for t, n in contagem.items())


def _onde_roda(lista: Sequence[AtivoNaBase]) -> OndeRodaResumo:
    return OndeRodaResumo(
        declarado=sum(1 for a in lista if a.hospedagem_confirmada),
        proposta=sum(
            1
            for a in lista
            if not a.hospedagem_confirmada
            and "confirmar" not in a.hospedagens
            and not a.hospedagem_da_varredura
        ),
        # A sugestão da varredura ainda não é informação: conta como sem resposta.
        a_confirmar=sum(
            1 for a in lista if "confirmar" in a.hospedagens or a.hospedagem_da_varredura
        ),
    )


def _tecnologias_vencendo(
    lista: Sequence[AtivoNaBase],
) -> list[tuple[str, int]]:
    contagem: Counter = Counter()
    for a in lista:
        for t in a.tecnologias:
            if t.situacao == "proximo":
                contagem[t.nome] += 1
    return sorted(contagem.items())


#: Sinais da base inteira, que não se recortam por Owner: as lacunas do mapa e a fila, que só
#: o superusuário trabalha.
_SINAIS_DA_BASE_INTEIRA = frozenset({"funcoes_sem_sistema", "fila_classificacao"})


def pessoas_da_conta(sessao: Session, usuario: UsuarioAtual) -> frozenset[UUID]:
    """Lista as pessoas ligadas à conta (pessoa do usuário, Owner, responsável, cadastro)."""
    return frozenset(sessao.scalars(select(Pessoa.id).where(Pessoa.usuario_id == usuario.id)))


#: A conta sem o painel de pendências (o perfil Comum).
SEM_O_PAINEL = (
    "As pendências são do Owner e do superusuário. Peça o perfil Owner a um superusuário."
)


def owner_do_painel(sessao: Session, usuario: UsuarioAtual) -> frozenset[UUID] | None:
    """Diz de quem são os ativos do painel de pendências (alcance, Owner, superusuário, recorte).

    Returns:
        None para a base inteira (superusuário); as pessoas da conta para o Owner.
    Raises:
        NaoAutorizado: a conta não vê o painel.
    """
    alcance = alcance_das_pendencias(usuario)
    if alcance is None:
        raise NaoAutorizado(SEM_O_PAINEL)
    return None if alcance == PENDENCIAS_DE_TODOS else pessoas_da_conta(sessao, usuario)


def _alcance_do_owner(
    todos: Sequence[AtivoNaBase], owner: frozenset[UUID] | None
) -> tuple[Sequence[AtivoNaBase], Callable[[Sinal | None], bool]]:
    """Recorta o painel de pendências pelo Owner (alcance, carteira, sinais, base inteira).

    Args:
        todos: a base inteira do inventário.
        owner: as pessoas do Owner que vê o painel; nulo é a base inteira (superusuário).
    Returns:
        Os ativos que o painel conta e o filtro dos sinais: tira o sinal vazio e, para o
        Owner, os sinais da base inteira.
    """
    if owner is None:
        return todos, lambda s: s is not None
    return (
        [a for a in todos if a.owner_id in owner],
        lambda s: s is not None and s.chave not in _SINAIS_DA_BASE_INTEIRA,
    )


def inicio(
    sessao: Session,
    todos: Sequence[AtivoNaBase],
    recorte: Recorte,
    owner: frozenset[UUID] | None = None,
) -> InicioSaida:
    """Monta o painel de pendências (início, indicadores, sinais, fichas a completar).

    Args:
        owner: as pessoas do Owner que vê o painel; com elas, tudo se conta só sobre os ativos
            de que ele é Owner, e saem os sinais da base inteira. Nulo é a base inteira.
    """
    base, mostra_o_sinal = _alcance_do_owner(todos, owner)
    visiveis = recorte.aplicar(base)
    funcoes = list(sessao.scalars(select(Funcao.id)))
    com_sistema = {f for a in visiveis for f in a.funcoes}
    # A fila não segue o filtro de situação (P2), mas segue o de torre (G7).
    fila = [a for a in base if a.na_fila and recorte.da_torre(a)]
    em_uso = [a for a in visiveis if a.situacao != "desativado"]
    criticos_sem_suporte = [a for a in em_uso if a.critico and a.suporte in SEM_SUPORTE_PADRAO]
    verificar = [a for a in em_uso if a.selo == "verificar"]
    vencendo = [
        a
        for a in visiveis
        if a.selo == "aprovado"
        and a.selo_dias_para_vencer is not None
        and a.selo_dias_para_vencer <= DIAS_DO_SELO_VENCENDO
    ]
    proibidos = [a for a in em_uso if a.radar == "proibido"]
    com_divergencia = [a for a in visiveis if a.divergencias]
    sem_responsavel = [a for a in visiveis if a.sem_responsavel]
    sem_n2 = [a for a in visiveis if not a.n2_id]
    sem_criticidade = [a for a in visiveis if not a.criticidade]
    critico_sem_tolerancia = [a for a in visiveis if a.critico and not a.tolerancia]
    vencem = _tecnologias_vencendo(visiveis)
    lacunas = [f for f in funcoes if f not in com_sistema]

    def sinal(chave: str, lista_ou_n, titulo: str, texto: str) -> Sinal | None:
        ids = [] if isinstance(lista_ou_n, int) else _ids(lista_ou_n)
        n = lista_ou_n if isinstance(lista_ou_n, int) else len(ids)
        return Sinal(chave=chave, n=n, titulo=titulo, texto=texto, ids=ids) if n else None

    com_sugestao = [a for a in visiveis if a.a_confirmar]
    sem_uso = [a for a in visiveis if a.sem_uso_90d]
    sinais = [
        sinal(
            "selo_verificar",
            verificar,
            "fichas aprovadas com selo em “verificação necessária”"
            if len(verificar) > 1
            else "ficha aprovada com selo em “verificação necessária”",
            f"Reaprovação pendente · por torre: {_por_torre(verificar)}",
        ),
        sinal(
            "selo_vencendo",
            vencendo,
            "fichas com selo vencendo em 30 dias",
            "Reaprovação pendente",
        ),
        sinal(
            "tecnologia_proibida",
            proibidos,
            "sistemas sobre tecnologia proibida pela Arquitetura"
            if len(proibidos) > 1
            else "sistema sobre tecnologia proibida pela Arquitetura",
            "Sair com prioridade ou registrar exceção.",
        ),
        sinal(
            "critico_sem_suporte",
            criticos_sem_suporte,
            "sistemas críticos sobre tecnologia sem suporte padrão"
            if len(criticos_sem_suporte) > 1
            else "sistema crítico sobre tecnologia sem suporte padrão",
            "",
        ),
        sinal(
            "tecnologias_vencendo",
            len(vencem),
            "tecnologias em uso chegam ao fim do suporte em 12 meses"
            if len(vencem) > 1
            else "tecnologia em uso chega ao fim do suporte em 12 meses",
            "; ".join(f"{t}: {_plural(n, 'sistema', 'sistemas')}" for t, n in vencem) + ".",
        ),
        sinal(
            "sugestoes_da_varredura",
            com_sugestao,
            "fichas com sugestões da varredura para confirmar"
            if len(com_sugestao) > 1
            else "ficha com sugestões da varredura para confirmar",
            "Vieram das varreduras e esperam uma pessoa confirmar, corrigir ou descartar.",
        ),
        sinal(
            "sem_uso_90d",
            sem_uso,
            "sistemas sem uso há mais de 90 dias"
            if len(sem_uso) > 1
            else "sistema sem uso há mais de 90 dias",
            "Pela medição de uso mais recente.",
        ),
        sinal(
            "divergencia",
            com_divergencia,
            "fichas com informação divergente entre fontes",
            "Bloqueia avanço e aprovação",
        ),
        sinal(
            "fila_classificacao",
            fila,
            f"{'ativo' if len(fila) == 1 else 'ativos'} na fila de classificação",
            "",
        ),
        sinal(
            "sem_responsavel",
            sem_responsavel,
            "sistemas sem responsável técnico",
            "Bloqueia preenchimento e aprovação",
        ),
        sinal(
            "sem_n2",
            sem_n2,
            "sistemas sem N2 definido",
            "",
        ),
        sinal(
            "funcoes_sem_sistema",
            len(lacunas),
            "funções de negócio sem sistema",
            "Lacuna real ou vínculo pendente.",
        ),
        sinal(
            "critico_sem_tolerancia",
            critico_sem_tolerancia,
            "críticos/altos sem tolerância à parada",
            "Campo pendente: tolerância à parada",
        ),
        sinal(
            "sem_criticidade",
            sem_criticidade,
            "sistemas sem criticidade",
            "Campo obrigatório da Camada 1 da ficha.",
        ),
    ]

    # Pendência por torre e N2, nunca por pessoa (refinamento de campos, PR 7): o ranking por
    # nome expunha quem tinha mais itens.
    # O grupo é o par de ids: dois N2 de mesmo nome em "Sem torre" não se fundem.
    por_grupo: dict[tuple[str | None, str | None], list[AtivoNaBase]] = defaultdict(list)
    for a in visiveis:
        if a.pendencias:
            por_grupo[(a.torre_id, a.n2_id)].append(a)
    ranking = sorted(
        ((_nome_do_grupo(lista[0]), lista) for lista in por_grupo.values()),
        key=lambda x: (-sum(a.pendencias for a in x[1]), x[0]),
    )[:RANKING_DE_FICHAS]

    n = len(visiveis)
    com_dono = sum(1 for a in visiveis if a.responsavel_tecnico and a.n2_id)
    com_dependencias = sum(1 for a in visiveis if a.respondeu("d1") and a.respondeu("d2"))
    onde = _onde_roda(visiveis)
    completas = sum(1 for a in visiveis if a.completude >= 1)
    n_torres = len({a.torre_id for a in visiveis if a.torre_id})
    n_n2 = len({a.n2_id for a in visiveis if a.n2_id})
    return InicioSaida(
        numeros=NumerosDoInicio(
            sistemas_em_uso=_numero(visiveis),
            na_fila=_numero(fila),
            sem_responsavel=_numero(sem_responsavel),
            com_divergencia=_numero(com_divergencia),
            selo_aprovado=_numero([a for a in visiveis if a.selo == "aprovado"]),
            selo_verificar=_numero([a for a in visiveis if a.selo == "verificar"]),
            selo_nunca=_numero([a for a in visiveis if a.selo == "nunca"]),
            # A reclassificação vale na hora: o número fica para o front em produção (§10).
            reclassificacoes_pendentes=_numero([]),
            criticos_sem_suporte=_numero(criticos_sem_suporte),
            completude_media=_media(visiveis),
            sugestoes_da_varredura=_numero([a for a in visiveis if a.a_confirmar]),
        ),
        texto_base=_texto_da_base(n, base, recorte),
        indicadores=[
            IndicadorDoInicio(
                valor=str(n), rotulo="sistemas em uso", sub=f"{n_torres} torres · {n_n2} N2"
            ),
            IndicadorDoInicio(
                valor=f"{porcentagem(com_dono, n)}%",
                rotulo="têm responsável técnico e N2",
                sub=f"{com_dono} de {n} sistemas",
            ),
            IndicadorDoInicio(
                valor=f"{_media(visiveis)}%",
                rotulo="de completude média das fichas",
                sub=f"{completas} de {n} fichas completas",
            ),
            IndicadorDoInicio(
                valor=f"{porcentagem(com_dependencias, n)}%",
                rotulo="têm dependências registradas",
                sub=f"{onde.a_confirmar} sem “onde roda” informado",
            ),
        ],
        sinais=[s for s in sinais if mostra_o_sinal(s)],
        fichas_a_completar=[
            FichaACompletar(
                grupo=nome,
                sistemas=_ids(lista),
                n_sistemas=len(lista),
                completude=_media(lista),
                itens=sum(a.pendencias for a in lista),
                torre_id=lista[0].torre_id,
                n2_id=lista[0].n2_id,
            )
            for nome, lista in ranking
        ],
        onde_roda=onde,
        vinculos=sum(len(a.funcoes) for a in visiveis),
    )


def minhas_fichas(
    sessao: Session, base: Sequence[AtivoNaBase], usuario: UsuarioAtual
) -> MinhasFichasSaida:
    """Lista as fichas de que a pessoa é Owner (minhas fichas, carteira, Owner, edição).

    O Owner é quem edita o ativo: cada um vê só a própria lista.
    """
    pessoas = pessoas_da_conta(sessao, usuario)
    fichas = [
        MinhaFicha(
            id=a.id,
            nome=a.nome,
            papel="Owner",
            completude=round(a.completude * 100),
            pendencias=a.pendencias,
        )
        for a in base
        if a.situacao != "desativado" and a.owner_id in pessoas
    ]
    fichas.sort(key=lambda f: (-f.pendencias, f.nome))
    return MinhasFichasSaida(fichas=fichas)


def capabilities(
    sessao: Session, todos: Sequence[AtivoNaBase], recorte: Recorte, impacto: UUID | None = None
) -> CapabilitiesSaida:
    visiveis = recorte.aplicar(todos)
    # Componente técnico fica num bloco à parte, fora da leitura de sobreposição e lacuna
    # (refinamento de campos, PR 8): "Infraestrutura" inflava o "Suporte corporativo".
    componentes = [a for a in visiveis if a.natureza == "componente"]
    por_funcao: dict[str, list[UUID]] = defaultdict(list)
    for a in visiveis:
        if a.natureza == "componente":
            continue
        for f in a.funcoes:
            por_funcao[f].append(a.id)
    estados = (
        {f.id: f.estado for f in simular_parada.simulacao(sessao, impacto).funcoes}
        if impacto
        else {}
    )
    funcoes = _agrupar_funcoes(sessao)
    blocos = []
    for b in sessao.scalars(select(BlocoDeCapability).order_by(BlocoDeCapability.ordem)):
        grupos: dict[str, list[Funcao]] = {}
        for f in funcoes.get(b.id, ()):
            grupos.setdefault(f.grupo or "", []).append(f)
        nos = []
        distintos: set[UUID] = set()
        lacunas = 0
        for ordem, (nome, lista) in enumerate(grupos.items()):
            funcoes_no_mapa = []
            for f in lista:
                ids = por_funcao.get(f.id, [])
                distintos.update(ids)
                lacunas += 0 if ids else 1
                funcoes_no_mapa.append(
                    FuncaoNoMapa(
                        id=f.id,
                        nome=f.nome,
                        nome_exibicao=f.nome,
                        ordem=f.ordem,
                        n_ativos=len(ids),
                        ativos=ids,
                        estado=estados.get(f.id),
                    )
                )
            nos.append(
                GrupoNoMapa(
                    id=f"{b.id}-{ordem}", nome=nome, ordem=ordem, layout={}, funcoes=funcoes_no_mapa
                )
            )
        blocos.append(
            BlocoNoMapa(
                id=b.id,
                nome=b.nome,
                area=b.area or b.id,
                ordem=b.ordem,
                layout={},
                n_ativos=len(distintos),
                n_lacunas=lacunas,
                grupos=nos,
            )
        )
    todas = [f for lista in funcoes.values() for f in lista]
    return CapabilitiesSaida(
        total_funcoes=len(todas),
        funcoes_sem_sistema=sum(1 for f in todas if not por_funcao.get(f.id)),
        funcoes_com_varios=sum(1 for f in todas if len(por_funcao.get(f.id, ())) >= 2),
        total_vinculos=sum(len(v) for v in por_funcao.values()),
        blocos=blocos,
        componentes=[a.id for a in sorted(componentes, key=lambda x: x.nome)],
    )


def _agrupar_funcoes(sessao: Session) -> dict[str, list[Funcao]]:
    grupos: dict[str, list[Funcao]] = defaultdict(list)
    for f in sessao.scalars(select(Funcao).order_by(Funcao.ordem)):
        grupos[f.bloco_id].append(f)
    return grupos


def _mini(a: AtivoNaBase) -> AtivoMini:
    return AtivoMini(
        id=a.id,
        nome=a.nome,
        status=a.situacao,
        torre=a.torre_nome or "",
        resp=a.responsavel_tecnico or "",
        n2=a.n2_nome or "",
    )


def tech_for_business(
    sessao: Session, base: BaseDoInventario, recorte: Recorte, agrupar: str
) -> TechForBusinessSaida:
    """Monta a visão de negócio: a árvore ou o agrupado (Tech for Business, organograma).

    Args:
        base: a fotografia; torre, N2 e líder saem da estrutura dela, nunca da tabela de agora.
    """
    visiveis = recorte.aplicar(base)
    if agrupar == "org":
        arvore = _arvore(base.estrutura, visiveis, recorte)
        return TechForBusinessSaida(arvore=arvore, agrupado=None)
    agrupado = _agrupado(sessao, base.estrutura, visiveis, agrupar)
    return TechForBusinessSaida(arvore=None, agrupado=agrupado)


def _arvore(
    estrutura: EstruturaDaBase, visiveis: Sequence[AtivoNaBase], recorte: Recorte
) -> Arvore:
    """Monta a árvore torre, N2 e ativos da visão de negócio (organograma, estrutura, Sem torre).

    Todo ativo da base aparece: o da torre desativada, em "Sem torre". A estrutura é a da
    mesma fotografia dos ativos, então a torre de cada ativo está nela.
    """
    por_n2: dict[str | None, dict[str | None, list[AtivoNaBase]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for a in visiveis:
        por_n2[a.torre_id][a.n2_id].append(a)
    n2s: dict[str, list[N2NaBase]] = defaultdict(list)
    for x in estrutura.n2s:
        n2s[x.torre_id].append(x)
    lideres: dict[str, list[LiderNaBase]] = defaultdict(list)
    for x in estrutura.lideres:
        lideres[x.torre_id].append(x)

    def no(id: str, nome: str, owner: str | None, lista: Sequence[AtivoNaBase]) -> N2NaArvore:
        return N2NaArvore(
            id=id,
            n2=nome,
            owner=owner or A_DEFINIR,
            n_ativos=len(lista),
            ativos=[_mini(a) for a in lista],
        )

    def montar(id: str | None, nome: str, lider: str, bp: bool = False) -> TorreNaArvore:
        grupos = por_n2.get(id, {})
        todos = [a for lista in grupos.values() for a in lista]
        da_torre = n2s.get(id, [])
        ids_da_torre = {x.id for x in da_torre}
        return TorreNaArvore(
            id=id,
            torre=nome,
            lider=lider,
            titulo=GRUPO_DE_BPS if bp else "",
            nota="",
            bp=bp,
            n_ativos=len(todos),
            n_sem_responsavel=sum(1 for a in todos if a.sem_responsavel),
            n2=[
                *(no(x.id, x.nome, x.owner, grupos.get(x.id, ())) for x in da_torre),
                # O N2 da torre desativada, em "Sem torre".
                *(
                    no(k, lista[0].n2_nome or k, lista[0].owner, lista)
                    for k, lista in grupos.items()
                    if k and k not in ids_da_torre
                ),
            ],
            sem_n2=[_mini(a) for a in grupos.get(None, ())],
        )

    torres = [
        montar(t.id, t.nome, nome_do_lider(lideres.get(t.id, ()), sem_lider=""), t.dos_bps)
        for t in estrutura.torres
        if recorte.torre in (TODAS_AS_TORRES, t.id)
        and torre_aparece_nas_telas(t.ativa, t.dos_bps)
        and (t.ativa or t.id in por_n2 or recorte.torre == t.id)
        # O grupo dos BPs sem nenhum BP some da página.
        and not (t.dos_bps and not n2s.get(t.id) and t.id not in por_n2)
    ]
    if None in por_n2:
        torres.append(montar(None, "Sem torre", ""))
    lider = estrutura.lider_da_ti
    return Arvore(
        lider=LiderNaArvore(nome=lider[0], cargo=lider[1]) if lider else None,
        torres=torres,
    )


def _na_ordem_das_torres(
    estrutura: EstruturaDaBase, grupos: Mapping[str, list[AtivoNaBase]]
) -> dict[str, list[AtivoNaBase]]:
    """Ordena os grupos por torre na ordem da Administração (organograma, sequência, mover).

    Args:
        grupos: os ativos pelo nome da torre; o nome vazio, sem torre, fica por último.
    """
    posicao = {t.nome: i for i, t in enumerate(estrutura.torres)}
    return dict(sorted(grupos.items(), key=lambda x: posicao.get(x[0], len(posicao))))


def _agrupado(
    sessao: Session, estrutura: EstruturaDaBase, visiveis: Sequence[AtivoNaBase], por: str
) -> Agrupado:
    rotulos = {
        "natureza": {x.codigo: x.rotulo for x in sessao.scalars(select(Natureza))},
        "gestao": {x.codigo: x.rotulo for x in sessao.scalars(select(ModeloGestao))},
        "status": {x.codigo: x.rotulo for x in sessao.scalars(select(SituacaoAtivo))},
    }.get(por, {})
    chaves = {
        "resp": lambda a: (a.responsavel_tecnico or "",),
        "natureza": lambda a: (a.natureza or "",),
        "gestao": lambda a: (a.modelo_gestao or "",),
        "status": lambda a: (a.situacao or "",),
        "torre": lambda a: (a.torre_nome or "",),
    }[por]
    grupos: dict[str, list[AtivoNaBase]] = defaultdict(list)
    for a in visiveis:
        for chave in chaves(a):
            grupos[chave].append(a)
    if por == "torre":
        grupos = _na_ordem_das_torres(estrutura, grupos)
    return Agrupado(
        por=por,
        rotulo=ROTULOS_DE_AGRUPAMENTO[por],
        total=len(visiveis),
        grupos=[
            GrupoDaBase(
                chave=chave,
                rotulo=rotulos.get(chave, chave),
                vazio=not chave,
                n=len(lista),
                ativos=[_mini(a) for a in lista],
            )
            for chave, lista in grupos.items()
        ],
    )


def onde_roda(sessao: Session, todos: Sequence[AtivoNaBase], recorte: Recorte) -> OndeRodaSaida:
    visiveis = recorte.aplicar(todos)
    camadas = list(sessao.scalars(select(CamadaArquitetura).order_by(CamadaArquitetura.ordem)))
    hosts = list(sessao.scalars(select(Hospedagem).order_by(Hospedagem.ordem)))
    celulas: dict[tuple[str, str], list[UUID]] = defaultdict(list)
    for a in visiveis:
        for h in a.hospedagens:
            celulas[(a.camada or "", h)].append(a.id)
    resumo = _onde_roda(visiveis)
    return OndeRodaSaida(
        total=len(visiveis),
        camadas=[
            CamadaNaMatriz(id=c.codigo, nome=c.rotulo, sub=c.subtitulo or "") for c in camadas
        ],
        hosts=[
            HospedagemNaMatriz(
                id=h.codigo, nome=h.rotulo, sub=h.subtitulo or "", muted=h.e_pendencia
            )
            for h in hosts
        ],
        celulas=[
            CelulaOnde(camada=c, host=h, n=len(ids), ids=ids) for (c, h), ids in celulas.items()
        ],
        resumo=resumo,
        texto=(
            f"{resumo.declarado} declarados pelo responsável, {resumo.proposta} com "
            f"proposta e {resumo.a_confirmar} sem resposta."
        ),
    )


def risco(
    todos: Sequence[AtivoNaBase], recorte: Recorte, relogio: Relogio = _SISTEMA
) -> RiscoSaida:
    em_uso = [
        a for a in recorte.aplicar(todos) if a.tipo == "sistema" and a.situacao != "desativado"
    ]
    base = [a for a in em_uso if a.tecnologias_se_aplicam]
    celulas: dict[tuple[str, str], list[UUID]] = defaultdict(list)
    for a in base:
        celulas[(a.criticidade or "", a.suporte)].append(a.id)
    criticos = [a for a in base if a.critico and a.suporte in SEM_SUPORTE_PADRAO]
    sem_dado = [a for a in base if a.suporte == "sem-dado"]
    tempo = _linha_do_tempo(base, relogio.hoje())
    frase = (
        f"{_plural(len(criticos), CRITICO_RODA[0], CRITICO_RODA[1])} "
        "sobre tecnologia sem suporte padrão do fabricante."
        if criticos
        else "Entre os sistemas com tecnologia informada, nenhum crítico roda sem suporte padrão; "
        f"{len(sem_dado)} dos {len(base)} sistemas fora de SaaS ainda não informaram "
        "as tecnologias."
    )
    return RiscoSaida(
        frase=frase,
        base=len(base),
        nao_se_aplica=len(em_uso) - len(base),
        linhas=[Rotulo(id=i, rotulo=r) for i, r in LINHAS_DE_RISCO],
        colunas=[Rotulo(id=i, rotulo=r) for i, r in COLUNAS_DE_RISCO],
        celulas=[
            CelulaRisco(
                criticidade=c,
                suporte=s,
                n=len(ids),
                ids=ids,
                quente=c in ("Crítica", "Alta") and s in SEM_SUPORTE_PADRAO,
            )
            for (c, s), ids in celulas.items()
        ],
        criticos_sem_suporte=_ids(criticos),
        sem_dado=_ids(sem_dado),
        com_excecao=_ids([a for a in base if a.suporte == "excecao"]),
        linha_do_tempo=tempo,
    )


def _linha_do_tempo(base: Sequence[AtivoNaBase], hoje: date) -> Tempo:
    por_tecnologia: dict[UUID, list[AtivoNaBase]] = defaultdict(list)
    excecoes: set[tuple[UUID, UUID]] = set()
    dados = {}
    for a in base:
        for t in a.tecnologias:
            por_tecnologia[t.id].append(a)
            dados[t.id] = t
            if t.com_excecao:
                excecoes.add((a.id, t.id))
    linhas = [
        LinhaDoTempo(
            tecnologia_id=t.id,
            nome=t.nome,
            tipo=t.tipo,
            status=t.situacao,
            radar=t.radar,
            padrao=t.fim_padrao,
            est=t.fim_estendido,
            sistemas=_ids(por_tecnologia[t.id]),
            criticos=_ids([a for a in por_tecnologia[t.id] if a.critico]),
            ativos=[
                AtivoNoRisco(
                    id=a.id,
                    nome=a.nome,
                    criticidade=a.criticidade,
                    com_excecao=(a.id, t.id) in excecoes,
                )
                for a in por_tecnologia[t.id]
            ],
        )
        for t in sorted(dados.values(), key=lambda x: (x.fim_padrao or date.max, x.nome))
    ]
    datas = [d for x in linhas for d in (x.padrao, x.est) if d]
    return Tempo(
        hoje=hoje,
        inicio=min([*datas, hoje]),
        fim=max([*datas, somar_meses(hoje, 12)]),
        linhas=linhas,
        proximos_12m=[
            x.tecnologia_id
            for x in linhas
            if x.padrao and hoje < x.padrao <= hoje + JANELA_DE_12_MESES
        ],
    )


def tech_plataformas(todos: Sequence[AtivoNaBase], recorte: Recorte) -> PlataformasSaida:
    base = todos
    achadas = plataformas(recorte.aplicar(base), {a.id: a for a in base})
    rotulos = dict(GRUPOS)

    def item(a: AtivoNaBase) -> ItemNaPlataforma:
        return ItemNaPlataforma(id=a.id, nome=a.nome, situacao=a.situacao, riscos=list(riscos(a)))

    saida = [
        PlataformaSaida(
            id=p.pai.id,
            nome=p.pai.nome,
            natureza=p.pai.natureza,
            hospedagens=list(p.pai.hospedagens),
            responsavel_tecnico=p.pai.responsavel_tecnico,
            n_itens=p.n_itens,
            grupos=[
                GrupoNaPlataforma(chave=k, rotulo=rotulos[k], itens=[item(a) for a in lista])
                for k, lista in p.grupos.items()
                if lista
            ],
        )
        for p in achadas
    ]
    com_risco = {i.id for p in saida for g in p.grupos for i in g.itens if i.riscos}
    return PlataformasSaida(
        n_plataformas=len(saida),
        n_itens=sum(p.n_itens for p in saida),
        n_com_risco=len(com_risco),
        plataformas=saida,
    )


def padroes(
    sessao: Session, todos: Sequence[AtivoNaBase], recorte: Recorte, relogio: Relogio = _SISTEMA
) -> PadroesSaida:
    visiveis = recorte.aplicar(todos)
    em_uso = [a for a in visiveis if a.tipo == "sistema" and a.situacao != "desativado"]
    usos: Counter = Counter(t.id for a in em_uso for t in a.tecnologias)
    tipos = {t.codigo: t.rotulo for t in sessao.scalars(select(TipoTecnologia))}
    hoje = relogio.hoje()
    posicao = 0

    def item(t: Tecnologia, numerar: bool) -> ItemRadar:
        nonlocal posicao
        posicao += 1 if numerar else 0
        return ItemRadar(
            id=t.id,
            nome=nome_da_tecnologia(t.produto, t.versao, t.fabricante),
            tipo=t.tipo,
            tipo_rotulo=tipos.get(t.tipo, t.tipo),
            radar=t.radar,
            radar_fonte=t.radar_fonte,
            decidido=t.radar_decidido_em is not None,
            status=situacao_de_suporte(t.fim_suporte_padrao, t.fim_suporte_estendido, hoje),
            n_ativos=usos.get(t.id, 0),
            posicao=posicao if numerar else None,
        )

    catalogo = sorted(
        sessao.scalars(select(Tecnologia).where(Tecnologia.ativa)),
        key=lambda t: nome_da_tecnologia(t.produto, t.versao, t.fabricante),
    )
    aneis = [
        AnelRadar(
            radar=r.codigo,
            rotulo=r.rotulo,
            descricao=r.descricao or "",
            itens=[item(t, True) for t in catalogo if t.radar == r.codigo],
        )
        for r in sessao.scalars(select(Radar).order_by(Radar.ordem))
    ]
    sem_posicao = [item(t, False) for t in catalogo if not t.radar]
    propostas = sum(1 for t in catalogo if t.radar_fonte == FONTE_DA_PROPOSTA)
    fora = [a for a in em_uso if a.radar in FORA_DO_PADRAO]
    proibido = [a for a in fora if a.radar == "proibido"]
    criticos = [a for a in fora if a.critico]
    if fora:
        criticos_txt = (
            f"; {len(criticos)} {'são críticos' if len(criticos) > 1 else 'é crítico'}"
            if criticos
            else ""
        )
        frase = (
            f"{_plural(len(fora), 'sistema usa', 'sistemas usam')} tecnologia que a Arquitetura "
            f"quer fora da Aegea (Evitar ou Proibido){criticos_txt}."
        )
    else:
        frase = (
            "Entre os sistemas com tecnologia informada, nenhum usa versão marcada como "
            "Evitar ou Proibido."
        )
    return PadroesSaida(
        frase=frase,
        sub=(
            f"A posição de cada versão é decisão da Arquitetura; hoje {propostas} são proposta "
            f"e {len(sem_posicao)} estão sem posição."
        ),
        aneis=aneis,
        sem_posicao=sem_posicao,
        n_proposta=propostas,
        n_sem_posicao=len(sem_posicao),
        padroes_em_uso=PadroesEmUso(
            fora=_ids(fora), proibido=_ids(proibido), criticos=_ids(criticos)
        ),
    )


def avaliacao(todos: Sequence[AtivoNaBase], recorte: Recorte) -> AvaliacaoSaida:
    base = todos
    visiveis = recorte.aplicar(base)
    por_funcao = Counter(f for a in visiveis for f in a.funcoes)
    atividades = cobertura(visiveis, sum(1 for n in por_funcao.values() if n >= 2))
    linhas = [(a, i) for a in atividades for i in a.indicadores]
    fortes = [i for _, i in linhas if i.pct >= 80]
    fracos = sorted(
        [(a, i) for a, i in linhas if i.n_base and i.nivel.startswith("N3")],
        key=lambda x: x[1].pct,
    )[:3]
    distantes = "; ".join(i.label.lower() for _, i in fracos)
    return AvaliacaoSaida(
        texto_base=_texto_da_base(len(visiveis), base, recorte),
        destaques=Destaques(
            kicker="Gartner IT Score I&O · evidências",
            headline=(
                f"Nível 2 ({len(fortes)} indicadores ≥ 80%) · maiores lacunas para N3: {distantes}"
            ),
            sub=(
                "6 de 25 atividades · evidência para autoavaliação (não é a nota Gartner) · "
                "N2–N4 = nível do indicador"
            ),
            pontos=[
                PontoDestaque(
                    label=a.en,
                    n=f"{i.pct}%",
                    txt=f"{i.label} ({i.nivel}): {i.n_ok} de {i.n_base} sistemas.",
                    cta=f"Ver os {i.n_falta} que faltam",
                    atividade=a.en,
                    indicador=i.label,
                    ids_falta=[UUID(x) for x in i.ids_falta],
                )
                for a, i in fracos
            ],
        ),
        atividades=[
            AtividadeDaAvaliacao(
                en=a.en,
                pt=a.pt,
                objetivo=a.objetivo,
                base=a.base,
                ok=a.ok,
                pct=a.pct,
                indicadores=[
                    IndicadorDaAvaliacao(
                        label=i.label,
                        nivel=i.nivel,
                        nota=i.nota,
                        n_base=i.n_base,
                        n_ok=i.n_ok,
                        n_falta=i.n_falta,
                        pct=i.pct,
                        ids_ok=[UUID(x) for x in i.ids_ok],
                        ids_falta=[UUID(x) for x in i.ids_falta],
                    )
                    for i in a.indicadores
                ],
            )
            for a in atividades
        ],
    )


def busca(
    todos: Sequence[AtivoNaBase],
    recorte: Recorte,
    q: str,
    limite: int | None,
    nomes_das_funcoes: Mapping[str, str] | None = None,
) -> BuscaSaida:
    """Por nome, descrição, responsável, tecnologia, área usuária e função do mapa (PR 8 do
    refinamento: "jurídico" traz os sistemas do jurídico). Quem bate no nome vem antes."""
    funcoes = nomes_das_funcoes or {}
    termo = nome_normalizado(q)
    if not termo:
        return BuscaSaida(q=q, total=0, resultados=[])
    achados = []
    for a in recorte.aplicar(todos):
        nome = nome_normalizado(a.nome)
        if nome.startswith(termo):
            peso = 0
        elif contem_o_termo(nome, termo):
            peso = 1
        elif any(
            contem_o_termo(nome_normalizado(texto), termo)
            for texto in (
                a.descricao,
                a.responsavel_tecnico or "",
                a.responsavel_negocio or "",
                *(t.nome for t in a.tecnologias),
                *(funcoes.get(f, "") for f in a.funcoes),
            )
        ):
            peso = 2
        else:
            continue
        achados.append((peso, a.nome, a))
    achados.sort(key=lambda x: (x[0], x[1]))
    return BuscaSaida(
        q=q,
        total=len(achados),
        resultados=[
            ResultadoDaBusca(
                id=a.id,
                nome=a.nome,
                descricao=a.descricao,
                resp=a.responsavel_tecnico or "",
                n2=a.n2_nome or "",
                owner=a.owner or "",
                torre=a.torre_nome or "",
                status=a.situacao,
            )
            for _, _, a in achados[:limite]
        ],
    )
