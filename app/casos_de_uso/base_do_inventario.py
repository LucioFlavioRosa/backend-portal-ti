"""Monta a base em bloco: o número de consultas não cresce com o de ativos.

A regra é a mesma da ficha (`dominio/`); o que muda é ler tudo de uma vez em vez de por ativo.
`test_base_bate_com_a_ficha` garante que as duas contas não se separam.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from uuid import UUID

from sqlalchemy import ColumnElement, Engine, func, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import (
    Ativo,
    AtivoFuncao,
    AtivoHospedagem,
    AtivoImpactoFuncao,
    AtivoTecnologia,
    Dependencia,
    DivergenciaResolvida,
    ExcecaoDeTecnologia,
    PedidoDeReclassificacao,
    Resposta,
    SeloAprovacao,
    SeloQuebra,
    SugestaoEmConflito,
    Tecnologia,
    Triagem,
)
from app.banco.tabelas_organizacao import N2, LiderDaTi, LiderDaTorre, Pessoa, Torre
from app.banco.tabelas_vocabulario import (
    Criticidade,
    Funcao,
    ModeloGestao,
    ToleranciaParada,
)
from app.casos_de_uso import consultar_uso, consultar_varredura
from app.casos_de_uso.consultar_dependencias import lado_da_ligacao, outro_da_ligacao
from app.casos_de_uso.ler_ficha import (
    FONTES_DA_FERRAMENTA,
    NATUREZAS_DENTRO_DO_PAI,
    catalogo_de_perguntas,
    contexto_do_ativo,
    dados_do_registro_na_completude,
    esta_na_fila,
    motivo_da_fila,
)
from app.casos_de_uso.manter_organizacao import ORDEM_DA_TORRE, ORDEM_DO_LIDER, ORDEM_DO_N2
from app.configuracao import obter_configuracao
from app.dominio.catalogo import (
    TecnologiaDoAtivo,
    nome_da_tecnologia,
    pior_radar,
    situacao_de_suporte,
    situacao_do_ativo,
)
from app.dominio.completude import (
    NAO_SEI,
    PaisagemDoAtivo,
    campos_em_falta,
    completude,
    respondidas_da_ficha,
)
from app.dominio.dependencias import (
    SEM_DADOS,
    SEM_IMPACTO,
    SEM_INFRA,
    Ligacao,
    Marcas,
    resumos,
)
from app.dominio.divergencias import FatosDaFicha, abertas, divergencias
from app.dominio.inventario import (
    AtivoNaBase,
    BaseDoInventario,
    EstruturaDaBase,
    LiderNaBase,
    N2NaBase,
    TecnologiaNaBase,
    TorreNaBase,
)
from app.dominio.perguntas import (
    FERRAMENTA_DA_AUTOMACAO,
    herdadas,
    herdam_se_vazias,
    obrigatorias,
    opcionais,
)
from app.dominio.relogio import Relogio, RelogioDoSistema
from app.dominio.selo import MESES_DO_SELO, FatoDatado, Quebra, avaliar
from app.dominio.varredura import ORIGEM as ORIGEM_DA_VARREDURA

_SISTEMA = RelogioDoSistema()


def _agrupar(linhas: Iterable[tuple]) -> dict:
    """A primeira coluna vira a chave; o resto, a lista."""
    grupos: dict = defaultdict(list)
    for chave, *resto in linhas:
        grupos[chave].append(resto[0] if len(resto) == 1 else tuple(resto))
    return grupos


def _em_json(*colunas, ordem: Iterable) -> ColumnElement:  # noqa: ANN002
    """Junta as linhas numa lista JSON, na ordem dada, para ler várias tabelas numa ida só."""
    return func.json_agg(aggregate_order_by(func.json_build_array(*colunas), *ordem))


def ler_estrutura(sessao: Session) -> EstruturaDaBase:
    """Lê torres, N2, líderes em vigor e o líder da TI (estrutura, organograma, impressão).

    É a impressão da estrutura: duas leituras diferem sempre que algo visível mudou, em qualquer
    ordem de commit, o que o máximo de `atualizado_em` não garante. Custo: uma consulta, uma ida
    ao banco, com algumas dezenas de linhas; cada leitura de tela a paga.
    """
    torres, n2s, lideres, lider_da_ti = sessao.execute(
        select(
            select(
                _em_json(
                    Torre.id,
                    Torre.nome,
                    Torre.ativo,
                    Torre.ordem,
                    Torre.business_partners,
                    ordem=(*ORDEM_DA_TORRE, Torre.id),
                )
            ).scalar_subquery(),
            select(
                _em_json(
                    N2.id, N2.torre_id, N2.nome, N2.owner, N2.ordem, ordem=(*ORDEM_DO_N2, N2.id)
                )
            ).scalar_subquery(),
            select(
                _em_json(
                    LiderDaTorre.torre_id,
                    func.coalesce(Pessoa.nome, LiderDaTorre.nome),
                    ordem=(LiderDaTorre.torre_id, *ORDEM_DO_LIDER, LiderDaTorre.id),
                )
            )
            .select_from(LiderDaTorre)
            .outerjoin(Pessoa, Pessoa.id == LiderDaTorre.pessoa_id)
            .where(LiderDaTorre.ativo)
            .scalar_subquery(),
            select(func.json_build_array(LiderDaTi.nome, LiderDaTi.cargo)).scalar_subquery(),
        )
    ).one()
    return EstruturaDaBase(
        torres=tuple(TorreNaBase(*x) for x in torres or ()),
        n2s=tuple(N2NaBase(*x) for x in n2s or ()),
        lideres=tuple(LiderNaBase(*x) for x in lideres or ()),
        lider_da_ti=tuple(lider_da_ti) if lider_da_ti else None,
    )


def _torre_nas_telas(
    torre_do_ativo: str | None, n2: N2NaBase | None, torres_nas_telas: Mapping[str, str]
) -> str | None:
    """Diz em que torre o ativo aparece nas telas (torre do N2, torre desativada, Sem torre).

    Com N2, vale a torre em que o N2 está hoje: mover o N2 leva os ativos dele. O cadastro do
    ativo não muda, e a ficha mostra a torre gravada nele.

    Args:
        torre_do_ativo: a torre gravada no ativo (`ativo.torre_id`).
        n2: o N2 do ativo, como está hoje na tabela, ou None.
        torres_nas_telas: as torres que aparecem nas telas, do id para o nome.
    Returns:
        O id da torre, ou None para "Sem torre" (torre desativada, ou o ativo sem torre).
    """
    torre = n2.torre_id if n2 is not None else torre_do_ativo
    return torre if torre in torres_nas_telas else None


def carregar_consistente(sessao: Session) -> BaseDoInventario:
    """Lê os ativos e a estrutura no mesmo instante (fotografia, base, REPEATABLE READ).

    Uma ligação nunca aponta para o que não foi lido, e a torre e o N2 de cada ativo estão na
    estrutura que vai junto.

    Com a sessão ligada a um Engine, abre a própria transação em REPEATABLE READ. Ligada a uma
    Connection, lê na transação de quem chamou, com o isolamento dela: só em REPEATABLE READ
    (ou SERIALIZABLE) a estrutura e os ativos são do mesmo instante. Em READ COMMITTED, um
    commit entre as consultas pode deixar o ativo num N2 que a estrutura não tem.

    Args:
        sessao: a sessão do pedido; a de produção é ligada a um Engine.
    """
    conexao = sessao.get_bind()
    if not isinstance(conexao, Engine):
        return _com_a_estrutura(sessao)
    with Session(conexao.execution_options(isolation_level="REPEATABLE READ")) as s:
        return _com_a_estrutura(s)


def _com_a_estrutura(sessao: Session) -> BaseDoInventario:
    """Lê a estrutura uma vez e monta os ativos com ela mesma (fotografia, torre, N2)."""
    estrutura = ler_estrutura(sessao)
    return BaseDoInventario(carregar(sessao, estrutura=estrutura), estrutura)


def _a_de_agora_sem(sessao: Session, estrutura: EstruturaDaBase | None) -> EstruturaDaBase:
    """Devolve a estrutura dada ou, sem ela, lê a de agora (estrutura, padrão, fotografia)."""
    return estrutura if estrutura is not None else ler_estrutura(sessao)


def carregar(
    sessao: Session, relogio: Relogio = _SISTEMA, estrutura: EstruturaDaBase | None = None
) -> list[AtivoNaBase]:
    """Monta os ativos da base, cada um na torre e no N2 da estrutura (base, inventário, telas).

    Args:
        estrutura: a estrutura que vai junto com os ativos; sem ela, lê a de agora.
    """
    ativos = list(sessao.scalars(select(Ativo).order_by(Ativo.nome)))
    nomes = {a.id: a.nome for a in ativos}
    hoje = relogio.hoje()

    estrutura = _a_de_agora_sem(sessao, estrutura)
    torres = estrutura.nomes_das_torres_nas_telas()
    n2s = {n.id: n for n in estrutura.n2s}
    pessoas = {i: n for i, n in sessao.execute(select(Pessoa.id, Pessoa.nome))}
    hospedagens = _agrupar(
        sessao.execute(
            select(AtivoHospedagem.ativo_id, AtivoHospedagem.hospedagem).order_by(
                AtivoHospedagem.hospedagem
            )
        )
    )
    funcoes = _agrupar(
        sessao.execute(
            select(AtivoFuncao.ativo_id, AtivoFuncao.funcao_id).order_by(AtivoFuncao.funcao_id)
        )
    )
    triagens = {t.ativo_id: t for t in sessao.scalars(select(Triagem).where(Triagem.vigente))}
    respostas: dict[UUID, dict[str, object]] = defaultdict(dict)
    # A sugestão da varredura não conta como resposta (§15.2): só entra na conta do que espera
    # confirmação. As contas saem das consultas que a base já faz (`test_uma_base_so`).
    a_confirmar: dict[UUID, int] = defaultdict(int)
    # A sugestão no módulo segura a herança, como na ficha, até ser confirmada ou descartada.
    sugeridas: dict[UUID, set[str]] = defaultdict(set)
    perguntas = catalogo_de_perguntas(sessao)
    # A base é a mesma para todos: a sugestão em pergunta restrita fica fora da conta (P56).
    para_todos = {p.id for p in perguntas if p.destino == "ficha"}
    for ativo_id, pergunta, valor, origem in sessao.execute(
        select(Resposta.ativo_id, Resposta.pergunta_id, Resposta.valor, Resposta.origem)
    ):
        if origem == ORIGEM_DA_VARREDURA:
            a_confirmar[ativo_id] += pergunta in para_todos
            sugeridas[ativo_id].add(pergunta)
        elif valor:
            respostas[ativo_id][pergunta] = valor
    #: O complemento da o2: a empresa terceira que a completude confere.
    empresas_terceiras: dict[UUID, str] = dict(
        sessao.execute(
            select(Resposta.ativo_id, Resposta.complemento).where(
                Resposta.pergunta_id == "o2",
                Resposta.origem != ORIGEM_DA_VARREDURA,
                Resposta.complemento.is_not(None),
            )
        ).all()
    )
    torre_dos_bps = estrutura.torre_dos_bps()
    torres_com_lider = {x.torre_id for x in estrutura.lideres}

    excecoes: dict[UUID, dict[UUID, list]] = defaultdict(lambda: defaultdict(list))
    for ativo_id, tecnologia_id, ate in sessao.execute(
        select(
            ExcecaoDeTecnologia.ativo_id,
            ExcecaoDeTecnologia.tecnologia_id,
            ExcecaoDeTecnologia.valida_ate,
        ).where(ExcecaoDeTecnologia.revogada_em.is_(None))
    ):
        excecoes[ativo_id][tecnologia_id].append(ate)
    catalogo_por_id = {t.id: t for t in sessao.scalars(select(Tecnologia))}
    ligadas = _agrupar(
        sessao.execute(
            select(
                AtivoTecnologia.ativo_id, AtivoTecnologia.tecnologia_id, AtivoTecnologia.origem
            ).join(Tecnologia, Tecnologia.id == AtivoTecnologia.tecnologia_id)
            .order_by(Tecnologia.produto, Tecnologia.versao)
        )
    )

    aprovacoes: dict[UUID, SeloAprovacao] = {}
    for z in sessao.scalars(select(SeloAprovacao).order_by(SeloAprovacao.aprovado_em)):
        aprovacoes[z.ativo_id] = z
    quebras = _agrupar(
        sessao.execute(
            select(SeloQuebra.ativo_id, SeloQuebra.motivo, SeloQuebra.ocorrida_em).order_by(
                SeloQuebra.ocorrida_em
            )
        )
    )
    resolvidas: dict[UUID, set[tuple[str, str]]] = defaultdict(set)
    for ativo_id, d, assinatura in sessao.execute(
        select(
            DivergenciaResolvida.ativo_id,
            DivergenciaResolvida.divergencia_id,
            DivergenciaResolvida.assinatura,
        )
    ):
        resolvidas[ativo_id].add((d, assinatura))
    # §8.5: o pedido aprovado antes da reclassificação direta também resolveu a divergência.
    for ativo_id, d, assinatura in sessao.execute(
        select(
            PedidoDeReclassificacao.ativo_id,
            PedidoDeReclassificacao.divergencia_id,
            PedidoDeReclassificacao.divergencia_assinatura,
        ).where(
            PedidoDeReclassificacao.situacao == "aprovado",
            PedidoDeReclassificacao.divergencia_id.is_not(None),
        )
    ):
        resolvidas[ativo_id].add((d, assinatura))

    em_conflito: dict[UUID, list[SugestaoEmConflito]] = defaultdict(list)
    for s in sessao.scalars(select(SugestaoEmConflito)):
        em_conflito[s.ativo_id].append(s)
    assuntos = consultar_varredura.assuntos_do_catalogo(perguntas)
    usos = consultar_uso.todas(sessao)
    situacoes = consultar_uso.rotulos_de_situacao(sessao)

    ligacoes: dict[UUID, list[Ligacao]] = defaultdict(list)
    trocam: dict[UUID, set] = defaultdict(set)
    ferramenta_de: dict[UUID, list[UUID]] = defaultdict(list)
    plataforma_de: dict[UUID, UUID] = {}
    for d in sessao.scalars(select(Dependencia).order_by(Dependencia.criado_em, Dependencia.id)):
        # A dependência a confirmar fica fora das contas, dos parceiros e da plataforma.
        if d.a_confirmar:
            for ponta in {d.origem_id, d.destino_id} - {None}:
                a_confirmar[ponta] += 1
            continue
        for ponta in {d.origem_id, d.destino_id} - {None}:
            ligacoes[ponta].append(
                Ligacao(
                    tipo=d.tipo,
                    outro=outro_da_ligacao(d, ponta, nomes),
                    lado=lado_da_ligacao(d, ponta),
                    grau=d.grau,
                    detalhada=bool(d.meio and d.frequencia and d.mantido_por),
                )
            )
        if d.tipo == "dados":
            if d.destino_externo:
                trocam[d.origem_id].add(d.destino_externo)
            else:
                trocam[d.origem_id].add(d.destino_id)
                trocam[d.destino_id].add(d.origem_id)
        if d.fonte in FONTES_DA_FERRAMENTA and d.destino_id:
            ferramenta_de[d.origem_id].append(d.destino_id)
            # A primeira ligação de ferramenta diz em que plataforma o ativo roda.
            plataforma_de.setdefault(d.destino_id, d.origem_id)
    funcoes_declaradas = _agrupar(
        sessao.execute(
            select(AtivoImpactoFuncao.ativo_id, Funcao.nome, AtivoImpactoFuncao.grau)
            .join(Funcao, Funcao.id == AtivoImpactoFuncao.funcao_id)
            .order_by(Funcao.ordem)
        )
    )

    faixas = {c.codigo: c.faixa for c in sessao.scalars(select(Criticidade))}
    horas = {t.codigo: t.horas for t in sessao.scalars(select(ToleranciaParada))}
    gestoes = {g.codigo: g.rotulo for g in sessao.scalars(select(ModeloGestao))}
    por_contexto: dict = {}

    def _pai_da_heranca(a: Ativo) -> UUID | None:
        """A mesma regra de `ler_ficha.de_quem_herda`, com o que a base já leu."""
        if a.natureza in NATUREZAS_DENTRO_DO_PAI:
            return a.pai_id
        if not herdadas(a.natureza, (a.respostas_do_registro or {}).get("quem")):
            return None
        return plataforma_de.get(a.id)

    def _respostas_com_herdadas(a: Ativo) -> dict:
        """O herdado conta como a resposta do pai: Avaliação e divergências leem o mesmo
        valor que a ficha mostra."""
        proprias = respostas.get(a.id, {})
        pai = _pai_da_heranca(a)
        if pai is None:
            return proprias
        do_pai = respostas.get(pai, {})
        quem = (a.respostas_do_registro or {}).get("quem")
        # Módulo e extensão: a resposta própria vence, e o pai preenche só o que está vazio.
        vazias = {
            p: do_pai.get(p)
            for p in herdam_se_vazias(a.natureza)
            if not proprias.get(p) and p not in sugeridas.get(a.id, ())
        }
        return {**proprias, **vazias, **{p: do_pai.get(p) for p in herdadas(a.natureza, quem)}}

    def _d2_do_pai(a: Ativo, resp: dict, calculadas: Mapping[str, str]) -> dict[str, str]:
        """Sem d2 no módulo, vale a do pai, que sai das ligações dele, como na ficha."""
        pai = _pai_da_heranca(a)
        if (
            pai is None
            or "d2" not in herdam_se_vazias(a.natureza)
            or calculadas.get("d2")
            or resp.get("d2")
            or "d2" in sugeridas.get(a.id, ())
        ):
            return {}
        do_pai = respostas.get(pai, {})
        if do_pai.get("d2") == NAO_SEI:
            return {}
        marcas_do_pai = Marcas(sem_infra=do_pai.get("d2") == SEM_INFRA)
        return {"d2": resumos(ligacoes.get(pai, ()), (), marcas_do_pai)["d2"]}

    def perguntas_de(a: Ativo) -> tuple[frozenset[str], frozenset[str]]:
        pai = _pai_da_heranca(a)
        ctx = contexto_do_ativo(
            a, tuple(hospedagens.get(a.id, ())), nomes.get(pai) if pai else None
        )
        if ctx not in por_contexto:
            pedidas = frozenset(p.id for p in obrigatorias(perguntas, ctx))
            por_contexto[ctx] = (pedidas, pedidas | {p.id for p in opcionais(perguntas, ctx)})
        return por_contexto[ctx]

    base = []
    com_tecnologias = obter_configuracao().tecnologias_na_completude
    for a in ativos:
        # A sugestão da varredura não vale para regra nenhuma (suporte, radar, mapa).
        hosp = (
            ("confirmar",)
            if consultar_varredura.hospedagem_da_varredura(a)
            else tuple(hospedagens.get(a.id, ()))
        )
        n2 = n2s.get(a.n2_id) if a.n2_id else None
        torre_nas_telas = _torre_nas_telas(a.torre_id, n2, torres)
        resp = _respostas_com_herdadas(a)
        tecnico = pessoas.get(a.responsavel_tecnico_id)
        negocio = pessoas.get(a.responsavel_negocio_id)
        das_excecoes = excecoes.get(a.id, {})

        tecnologias = []
        para_regra = []
        origens = []
        sem_suporte = []
        for tid, origem in ligadas.get(a.id, ()):
            t = catalogo_por_id[tid]
            situacao = situacao_de_suporte(t.fim_suporte_padrao, t.fim_suporte_estendido, hoje)
            com_excecao = any(ate >= hoje for ate in das_excecoes.get(tid, ()))
            nome = nome_da_tecnologia(t.produto, t.versao, t.fabricante)
            origens.append(origem)
            # A sugestão da varredura conta só na completude (proposta); fora disso, espera.
            if origem == ORIGEM_DA_VARREDURA:
                continue
            para_regra.append(TecnologiaDoAtivo(situacao, com_excecao, t.radar))
            tecnologias.append(
                TecnologiaNaBase(
                    id=t.id,
                    nome=nome,
                    tipo=t.tipo,
                    situacao=situacao,
                    radar=t.radar,
                    radar_fonte=t.radar_fonte,
                    com_excecao=com_excecao,
                    origem=origem,
                    fim_padrao=t.fim_suporte_padrao,
                    fim_estendido=t.fim_suporte_estendido,
                )
            )
            if situacao == "sem" and not com_excecao and origem != "exemplo":
                sem_suporte.append(
                    FatoDatado(nome, t.fim_suporte_estendido or t.fim_suporte_padrao)
                )
        suporte = situacao_do_ativo(a.natureza, hosp, para_regra)

        triagem = triagens.get(a.id)
        achadas = divergencias(
            FatosDaFicha(
                triagem=tuple(triagem.respostas) if triagem else (),
                criticidade=a.criticidade,
                faixa_da_criticidade=faixas.get(a.criticidade),
                criticidade_origem=a.criticidade_origem,
                tolerancia=a.tolerancia,
                horas_da_tolerancia=horas.get(a.tolerancia),
                tolerancia_origem=a.tolerancia_origem,
                gestao=a.modelo_gestao,
                gestao_confirmada=a.gestao_confirmada,
                rotulos_de_gestao=gestoes,
                hospedagens=hosp,
                hospedagem_confirmada=a.hospedagem_confirmada,
                s1=resp.get("s1"),
                s3=resp.get("s3"),
                o2=resp.get("o2"),
                sistemas_que_trocam_dados=len(trocam.get(a.id, ())),
                varredura=consultar_varredura.conflitos(
                    em_conflito.get(a.id, ()),
                    resp,
                    hosp,
                    a.hospedagem_confirmada,
                    assuntos,
                ),
                situacao=a.situacao,
                rotulos_de_situacao=situacoes,
                uso=usos.get(a.id),
                hoje=hoje,
            )
        )
        titulos = tuple(d.titulo for d in abertas(achadas, resolvidas.get(a.id, ())))

        aprovacao = aprovacoes.get(a.id)
        vencidas = [
            FatoDatado(nome_da_tecnologia(t.produto, t.versao, t.fabricante), max(datas))
            for tid, datas in das_excecoes.items()
            for t in (catalogo_por_id[tid],)
        ]
        estado = avaliar(
            aprovacao.aprovado_em if aprovacao else None,
            MESES_DO_SELO,
            hoje,
            quebras=[Quebra(m, q) for m, q in quebras.get(a.id, ())],
            titulos_das_divergencias=titulos,
            excecoes_vencidas=vencidas,
            sem_suporte=sem_suporte if suporte != "na" else (),
        )

        paisagem = PaisagemDoAtivo(
            natureza=a.natureza,
            gestao=a.modelo_gestao,
            quem=(a.respostas_do_registro or {}).get("quem"),
            descricao=a.descricao,
            responsavel_tecnico=str(a.responsavel_tecnico_id) if a.responsavel_tecnico_id else None,
            owner=n2.owner if n2 else None,
            cmdb=a.cmdb_codigo,
            acesso_suporte=a.acesso_suporte_url,
            n2=a.n2_id,
            situacao=a.situacao,
            funcoes_confirmadas=a.funcoes_confirmadas,
            tem_funcoes=bool(funcoes.get(a.id)),
            hospedagem_confirmada=a.hospedagem_confirmada,
            hospedagem_da_varredura=consultar_varredura.hospedagem_da_varredura(a),
            hospedagens=hosp,
            responsavel_negocio=(
                str(a.responsavel_negocio_id) if a.responsavel_negocio_id else None
            ),
            criticidade=a.criticidade,
            criticidade_origem=a.criticidade_origem,
            tolerancia=a.tolerancia,
            ferramenta_da_automacao=resp.get(FERRAMENTA_DA_AUTOMACAO.id),
            origens_das_tecnologias=tuple(origens),
            tipo=a.tipo,
            tecnologias_na_completude=com_tecnologias,
            **dados_do_registro_na_completude(
                a,
                torre_tem_lider=a.torre_id in torres_com_lider,
                torre_dos_bps=torre_dos_bps,
                suporte=respostas.get(a.id, {}).get("o2"),
                empresa_terceira=empresas_terceiras.get(a.id),
            ),
        )
        marcas = Marcas(
            sem_dados=resp.get("d1") == SEM_DADOS,
            sem_infra=resp.get("d2") == SEM_INFRA,
            sem_impacto=resp.get("d3") == SEM_IMPACTO,
        )
        calculadas = resumos(ligacoes.get(a.id, ()), funcoes_declaradas.get(a.id, ()), marcas)
        calculadas = {**calculadas, **_d2_do_pai(a, resp, calculadas)}
        # "Não sei" não conta como respondida (refinamento de campos, §6.3).
        respondidas = respondidas_da_ficha(resp, calculadas)
        pedidas, aplicaveis = perguntas_de(a)
        faltam = len(campos_em_falta(paisagem))

        base.append(
            AtivoNaBase(
                id=a.id,
                nome=a.nome,
                descricao=a.descricao,
                tipo=a.tipo,
                situacao=a.situacao,
                torre_id=torre_nas_telas,
                torre_nome=torres.get(torre_nas_telas),
                n2_id=a.n2_id,
                n2_nome=n2.nome if n2 else None,
                owner=n2.owner if n2 else None,
                responsavel_tecnico=tecnico,
                responsavel_negocio=negocio,
                cmdb=a.cmdb_codigo,
                criticidade=a.criticidade,
                tolerancia=a.tolerancia,
                camada=a.camada_arquitetura,
                natureza=a.natureza,
                natureza_confirmada=a.natureza_confirmada,
                pai_id=a.pai_id,
                parte_de_id=a.parte_de_id,
                subtipo=a.subtipo_extensao,
                modelo_gestao=a.modelo_gestao,
                gestao_confirmada=a.gestao_confirmada,
                profundidade=a.profundidade,
                hospedagens=hosp,
                hospedagem_confirmada=a.hospedagem_confirmada,
                funcoes=tuple(funcoes.get(a.id, ())),
                funcoes_confirmadas=a.funcoes_confirmadas,
                # O "Não sei" gravado não some sob o texto calculado: a Avaliação lê como a ficha.
                respostas={
                    **resp,
                    **{p: t for p, t in calculadas.items() if t and resp.get(p) != NAO_SEI},
                },
                perguntas_aplicaveis=aplicaveis,
                tecnologias=tuple(tecnologias),
                usam_como_ferramenta=tuple(ferramenta_de.get(a.id, ())),
                na_fila=esta_na_fila(a),
                motivo_da_fila=motivo_da_fila(a),
                completude=completude(paisagem, obrigatorias=pedidas, respondidas=respondidas),
                pendencias=faltam + len(pedidas - respondidas),
                divergencias=titulos,
                selo=estado.estado,
                selo_dias_para_vencer=estado.dias_para_vencer,
                suporte=suporte,
                radar=pior_radar(a.natureza, hosp, para_regra),
                responsavel_tecnico_id=a.responsavel_tecnico_id,
                responsavel_negocio_id=a.responsavel_negocio_id,
                owner_id=a.owner_id,
                hospedagem_da_varredura=consultar_varredura.hospedagem_da_varredura(a),
                sem_uso_90d=bool(usos.get(a.id) and usos[a.id].sem_uso_90d),
                a_confirmar=(
                    a_confirmar.get(a.id, 0)
                    + origens.count(ORIGEM_DA_VARREDURA)
                    + int(consultar_varredura.hospedagem_da_varredura(a))
                ),
            )
        )
    return base
