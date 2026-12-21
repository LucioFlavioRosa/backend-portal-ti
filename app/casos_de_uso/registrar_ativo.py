"""O registro: pré-checagens sem gravar e a conclusão, numa transação só."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.gravar import inserir
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoEvento,
    AtivoFuncao,
    AtivoHospedagem,
    Dependencia,
    Triagem,
)
from app.banco.tabelas_organizacao import Pessoa, Torre
from app.banco.tabelas_vocabulario import (
    Hospedagem,
    ModeloGestao,
    Natureza,
    PalavraDeAtivo,
    Profundidade,
    TermoDeTecnologia,
)
from app.casos_de_uso import ligacoes_por_resposta
from app.casos_de_uso.achar_ou_cadastrar_pessoa import pessoa_da_conta
from app.casos_de_uso.edicao_de_ativo import anotar_desativacao, conferir_funcoes
from app.casos_de_uso.editar_paisagem import conferir_pessoa_escolhida
from app.casos_de_uso.ler_ficha import (
    FONTE_DA_FERRAMENTA_DO_REGISTRO,
    catalogo_de_perguntas,
    de_quem_herda_pela_classificacao,
    montar_ficha,
)
from app.casos_de_uso.listar_fora_do_inventario import citados_com_o_nome
from app.casos_de_uso.natureza_que_vale import (
    SEM_ESCOLHA,
    EscolhaDaNatureza,
    anotar_a_escolha,
    escolha_da_natureza,
    natureza_declarada_que_vale,
)
from app.casos_de_uso.responder_ficha import reaplicar_derivados
from app.configuracao import obter_configuracao
from app.dominio.classificacao import (
    PERGUNTAS_DE_PRODUTO,
    SITUACOES_DO_REGISTRO,
    VALORES_DAS_RESPOSTAS,
    Classificacao,
    RespostasDoRegistro,
    camada_de,
    classificar,
    conferir_produto,
    conferir_respostas,
    e_produto_digital,
    gestao_fixa,
    pede_ferramenta,
    pede_produto_digital,
    respostas_do_json,
)
from app.dominio.completude import CAMPOS_DA_CAMADA_1, campos_aplicaveis_da_camada_1
from app.dominio.dados_do_registro import FALTA_GESTAO, suporte_por_terceiro, texto_dado
from app.dominio.derivados import FonteDosDerivados, origens_da_triagem
from app.dominio.erros import Conflito, Falta, NaoAutorizado, RegraViolada
from app.dominio.funil import ResultadoDoFunil, avaliar
from app.dominio.identidade import UsuarioAtual
from app.dominio.inventario import SITUACAO_FINAL
from app.dominio.nao_sei import (
    GESTAO_NAO_SEI,
    conferir_marcas,
    exige_funcao,
    marcas_que_valem,
    na_ordem_da_lista,
)
from app.dominio.nome_do_ativo import (
    conferir_identificacao,
    exigir_tamanho_da_identificacao,
    nome_normalizado,
    parece_tecnologia,
)
from app.dominio.organizacao import codigo_do_nome, codigo_livre
from app.dominio.perguntas import (
    ContextoDoAtivo,
    herdadas,
    herdam_se_vazias,
    obrigatorias,
)
from app.dominio.politica import e_superusuario, tem_perfil_de_owner
from app.dominio.profundidade import profundidade_da_triagem
from app.dominio.selo import MESES_DO_SELO
from app.esquemas.ativos import (
    AtivoExistente,
    AvisosDaIdentificacao,
    CitadoForaDoInventario,
    DuplicadoParecido,
    Ficha,
    IdentificacaoEntrada,
    IdentificacaoSaida,
    PerguntasPrevistas,
    ProfundidadeEntrada,
    ProfundidadeSaida,
    RegistroDeAtivo,
    RespostaDoRegistro,
)

JA_EXISTE = (
    "Já existe um ativo com este nome. Abra a ficha existente ou diferencie o nome "
    "(ex.: unidade ou ambiente)."
)
JA_EXISTE_DESCONTINUADO = (
    "Este nome é de um ativo descontinuado, que não volta a ficar ativo. Diferencie o nome "
    "do novo (ex.: unidade, ambiente ou ano)."
)
PARECE_TECNOLOGIA = (
    "O nome parece uma tecnologia: cadastre no Catálogo de tecnologias "
    "ou confirme que é uma instância própria."
)


TETO_DE_PARECIDOS = 5
#: O status que a carga dá a quem ninguém respondeu; o registro pela planilha o usa.
SITUACAO_A_CONFIRMAR = "confirmar"


def _situacao_do_registro(situacao: str | None, como_pendencia: bool) -> str:
    """Confere o status do registro (situação, estado); em pendência, sem status vira "a confirmar".

    Raises:
        RegraViolada: o status não está entre as opções da lista.
    """
    if como_pendencia:
        situacao = situacao or SITUACAO_A_CONFIRMAR
    if situacao in SITUACOES_DO_REGISTRO or (como_pendencia and situacao == SITUACAO_A_CONFIRMAR):
        return situacao
    raise RegraViolada("Escolha o status entre as opções da lista.")


def _exige_funcao(natureza: str | None, nao_sei: set[str], como_pendencia: bool) -> bool:
    """Diz se o registro precisa de uma função de negócio agora (em pendência, não precisa)."""
    return not como_pendencia and exige_funcao(natureza, nao_sei)


def _lista_de(sessao: Session, coluna) -> list[str]:  # noqa: ANN001
    return list(sessao.scalars(select(coluna)))


def _parece_tecnologia(sessao: Session, nome: str) -> tuple[str, ...]:
    # O catálogo entra na etapa 6, com a tabela `tecnologia`.
    return parece_tecnologia(
        nome,
        termos=sessao.scalars(
            select(TermoDeTecnologia.rotulo).order_by(TermoDeTecnologia.ordem)
        ).all(),
        palavras=_lista_de(sessao, PalavraDeAtivo.rotulo),
    )


def nome_em_uso(sessao: Session, nome: str) -> str | None:
    """Diz se o nome já é de outro ativo (duplicado, nome repetido, conflito de nome).

    Returns:
        A frase da recusa, que diferencia o ativo descontinuado; nulo se o nome está livre.
    """
    ocupado = _nome_ocupado(sessao, nome)
    return ocupado[0] if ocupado else None


def _nome_ocupado(sessao: Session, nome: str) -> tuple[str, AtivoExistente] | None:
    """Diz a frase da recusa e o ativo que já tem o nome (duplicado, nome repetido)."""
    existente = _ativo_com_o_nome(sessao, nome)
    if existente is None:
        return None
    frase = JA_EXISTE_DESCONTINUADO if existente.situacao == SITUACAO_FINAL else JA_EXISTE
    return frase, AtivoExistente(id=existente.id, nome=existente.nome)


def _ativo_com_o_nome(sessao: Session, nome: str):  # noqa: ANN202
    """Acha o ativo que já usa o nome, sem diferença de grafia (id, nome e situação)."""
    return sessao.execute(
        select(Ativo.id, Ativo.nome, Ativo.situacao).where(
            Ativo.nome_normalizado == nome_normalizado(nome)
        )
    ).first()


def recusar_nome_em_uso(sessao: Session, nome: str) -> None:
    """Recusa o nome que já é de outro ativo, dizendo qual (duplicado, nome repetido, 409).

    Raises:
        Conflito: com `ativo_existente {id, nome}` junto da frase, para a tela ligar à ficha.
    """
    ocupado = _nome_ocupado(sessao, nome)
    if ocupado is not None:
        raise _conflito_do_nome(*ocupado)


def _inserir_o_ativo(sessao: Session, ativo: Ativo) -> None:
    """Grava o ativo novo; a colisão do nome diz qual ativo já o tem (409, duplicado)."""
    try:
        inserir(sessao, ativo, ao_colidir=JA_EXISTE)
    except Conflito as colisao:
        # Outro pedido gravou o mesmo nome depois da conferência.
        ocupado = _nome_ocupado(sessao, ativo.nome)
        if ocupado is None:
            raise
        raise _conflito_do_nome(*ocupado) from colisao


def _conflito_do_nome(frase: str, existente: AtivoExistente) -> Conflito:
    return Conflito(frase, dados={"ativo_existente": existente.model_dump(mode="json")})


def checar_identificacao(sessao: Session, dados: IdentificacaoEntrada) -> IdentificacaoSaida:
    """Confere a identificação do ativo novo antes do registro (nome, duplicado, citado).

    Avisa também dos sistemas fora do inventário já citados com nome igual ou parecido (CA-427).

    Raises:
        RegraViolada: nome ou descrição acima do máximo, como no registro.
    """
    exigir_tamanho_da_identificacao(dados.nome, dados.descricao)
    normalizado = nome_normalizado(dados.nome)
    igual = nome_em_uso(sessao, dados.nome)
    parecidos = sessao.execute(
        select(Ativo.id, Ativo.nome, Torre.nome)
        .outerjoin(Torre, Torre.id == Ativo.torre_id)
        .where(Ativo.nome.op("%")(dados.nome), Ativo.nome_normalizado != normalizado)
        .limit(TETO_DE_PARECIDOS)
    )
    tecnologias = () if igual else _parece_tecnologia(sessao, dados.nome)

    bloqueio = None
    try:
        conferir_identificacao(dados.nome, dados.descricao)
    except RegraViolada as erro:
        bloqueio = str(erro)
    if igual:
        bloqueio = igual
    elif tecnologias and not dados.instancia_propria:
        bloqueio = PARECE_TECNOLOGIA

    return IdentificacaoSaida(
        ok=bloqueio is None,
        bloqueio=bloqueio,
        avisos=AvisosDaIdentificacao(
            duplicado_parecido=[DuplicadoParecido(id=i, nome=n, torre=t) for i, n, t in parecidos],
            parece_tecnologia=list(tecnologias),
            citado_sem_cadastro=[
                CitadoForaDoInventario(nome=c.nome, n_ativos=c.n_ativos)
                for c in citados_com_o_nome(sessao, dados.nome, TETO_DE_PARECIDOS)
            ],
        ),
    )


def _pai(sessao: Session, respostas: RespostasDoRegistro) -> Ativo | None:
    if not respostas.pai:
        return None
    try:
        return sessao.get(Ativo, UUID(respostas.pai))
    except ValueError:
        return None


def classificacao_prevista(
    sessao: Session, respostas_brutas: dict
) -> tuple[Classificacao, RespostasDoRegistro, Ativo | None]:
    """Calcula a classificação das respostas da régua sem gravar (natureza prevista, prévia).

    Returns:
        A classificação, as respostas lidas e o sistema principal escolhido (ou nulo).
    Raises:
        RegraViolada: resposta fora da lista.
    """
    conferir_respostas(respostas_brutas)
    r = respostas_do_json(respostas_brutas)
    pai = _pai(sessao, r)
    c = classificar(r, pai_e_desenvolvida=bool(pai and pai.natureza == "desenvolvida"))
    return c, r, pai


def escolha_no_registro_novo(sessao: Session, dados: RegistroDeAtivo) -> EscolhaDaNatureza:
    """Confere se a natureza das respostas difere do tipo declarado (registro novo, escolha, vale).

    Raises:
        RegraViolada: resposta da régua fora da lista.
    """
    c, _r, _pai = classificacao_prevista(sessao, dados.respostas_do_registro)
    return escolha_da_natureza(
        sessao, c.natureza, dados.natureza_declarada, dados.natureza_que_vale
    )


def natureza_escolhida_no_registro(
    sessao: Session, dados: RegistroDeAtivo, *, como_pendencia: bool
) -> tuple[EscolhaDaNatureza, Classificacao | None]:
    """Dá a escolha da natureza do registro novo e a informada que vale (qual vale, tipo, escolha).

    Args:
        como_pendencia: o registro pela planilha, que não pergunta: vale a natureza das
            respostas, sem escolha no histórico.
    Returns:
        A escolha e a classificação do tipo informado; esta é nula quando vale a das respostas.
    Raises:
        RegraViolada: resposta da régua fora da lista, ou tipo informado que precisa de algo
            que as respostas não dão.
    """
    escolha = SEM_ESCOLHA if como_pendencia else escolha_no_registro_novo(sessao, dados)
    r = respostas_do_json(dados.respostas_do_registro)
    return escolha, natureza_declarada_que_vale(escolha, r)


def avaliar_funil(
    sessao: Session,
    respostas_brutas: dict,
    antes_bruto: dict | None,
    ultima: str | None,
) -> ResultadoDoFunil:
    conferir_respostas(respostas_brutas)
    if antes_bruto is not None:
        conferir_respostas(antes_bruto)
    if ultima and ultima != "pai" and ultima not in VALORES_DAS_RESPOSTAS:
        raise RegraViolada(f"Resposta desconhecida: {ultima}.")
    respostas = respostas_do_json(respostas_brutas)
    pai = _pai(sessao, respostas)
    resultado = avaliar(
        respostas,
        pai_e_desenvolvida=(pai.natureza == "desenvolvida") if pai else None,
        antes=respostas_do_json(antes_bruto) if antes_bruto is not None else None,
        ultima="quem_dentro" if ultima == "quemDentro" else ultima,
    )
    descartadas = resultado.descartadas_pela_ultima
    if descartadas and ultima:
        # Volta com o nome da chave que o front mandou.
        return replace(resultado, descartadas_pela_ultima=replace(descartadas, pergunta=ultima))
    return resultado


def _contexto_previsto(
    sessao: Session, dados: ProfundidadeEntrada, profundidade: str
) -> ContextoDoAtivo:
    """O contexto que o ativo terá ao concluir, com o que o assistente já sabe."""
    criticidade = "Alta" if dados.triagem[:1] == ["sim"] else None
    if dados.respostas_do_registro is None:
        return ContextoDoAtivo(profundidade=profundidade, criticidade=criticidade)
    c, r, pai = classificacao_prevista(sessao, dados.respostas_do_registro)
    plataforma = None
    if dados.ferramenta_id and pede_ferramenta(c.natureza, r.quem):
        plataforma = sessao.get(Ativo, dados.ferramenta_id)
        # O registro recusaria a descontinuada: a prévia conta como se ela não viesse.
        if plataforma is not None and plataforma.situacao == "desativado":
            plataforma = None
    dentro = pai if r.dentro == "sim" else None
    herda = dentro if c.natureza in {"modulo", "extensao"} else plataforma
    hospedagens = (
        _hospedagens_de(sessao, dentro) or _hospedagens_de(sessao, plataforma) or dados.hospedagens
    )
    return ContextoDoAtivo(
        natureza=c.natureza,
        profundidade=profundidade,
        gestao=gestao_fixa(c.natureza) or dados.modelo_gestao,
        subtipo=c.subtipo,
        produto_digital=e_produto_digital(c.natureza, dados.produto),
        quem=r.quem,
        hospedagens=tuple(hospedagens),
        criticidade=criticidade,
        herda_de=(
            herda.nome
            if herda and (herdadas(c.natureza, r.quem) or herdam_se_vazias(c.natureza))
            else None
        ),
    )


def prever_profundidade(sessao: Session, dados: ProfundidadeEntrada) -> ProfundidadeSaida:
    codigo = profundidade_da_triagem(dados.triagem)
    dicionario = sessao.get(Profundidade, codigo)
    catalogo = catalogo_de_perguntas(sessao)
    ctx = _contexto_previsto(sessao, dados, codigo)
    # Só as da ficha: restrita e retirada não são pedidas a ninguém. Toda profundidade
    # pede as mesmas, então a previsão por degrau repete o número (P91).
    quantas_na_ficha = sum(1 for p in catalogo if not p.so_para_naturezas and p.destino == "ficha")
    return ProfundidadeSaida(
        campos_da_camada_1=len(
            campos_aplicaveis_da_camada_1(
                ctx, com_tecnologias=obter_configuracao().tecnologias_na_completude
            )
        ),
        perguntas_obrigatorias=len(obrigatorias(catalogo, ctx)),
        profundidade=codigo,
        perguntas_previstas=PerguntasPrevistas(
            camada_1=len(CAMPOS_DA_CAMADA_1),
            intermediaria=quantas_na_ficha,
            profunda=quantas_na_ficha,
        ),
        tempo_estimado=dicionario.tempo_estimado,
        meses_do_selo=MESES_DO_SELO,
    )


def _codigo_livre(sessao: Session, nome: str) -> str:
    """Slug estável. Nomes diferentes podem dar o mesmo slug: "a b" e "a-b"."""
    try:
        base = codigo_do_nome(nome)
    except RegraViolada:
        base = "ativo"
    existentes = sessao.scalars(select(Ativo.codigo).where(Ativo.codigo.like(f"{base}%")))
    return codigo_livre(base, set(existentes))


def _onde_roda_sem_resposta(
    sessao: Session,
    r: RespostasDoRegistro,
    natureza: str | None,
    gestao: str | None,
    pai: Ativo | None,
    *,
    nao_sei: bool,
) -> list[str]:
    """Dá onde roda o ativo que não respondeu: a proposta, ou "a confirmar" (hospedagem, Não sei).

    Quem disse "Não sei" fica sem resposta: a proposta não ocupa o lugar dela.
    """
    if nao_sei:
        return ["confirmar"]
    return _hospedagens_iniciais(sessao, r, natureza, gestao, pai)


def _hospedagens_iniciais(
    sessao: Session,
    r: RespostasDoRegistro,
    natureza: str | None,
    gestao: str | None,
    pai: Ativo | None,
) -> list[str]:
    """Só propostas: quem confirma é a pessoa, na Camada 1."""
    # Tudo o que roda dentro de outro sistema herda dele: módulo, extensão, parte de uma
    # solução da Aegea, e também o que ainda está a classificar.
    if r.dentro == "sim" and pai is not None:
        herdadas = list(
            sessao.scalars(
                select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == pai.id)
            )
        )
        if herdadas:
            return herdadas
    if r.quem == "fornecedor" and gestao == "fornecedor" and natureza != "automacao_to":
        return ["saas"]
    return ["confirmar"]


def exigir_principal_em_uso(pai: Ativo | None, atual: str | None = None) -> None:
    """Só na escolha: o principal que já era o do ativo continua valendo depois de desativado.

    Um pedido feito antes da desativação, ou a correção de uma divergência do módulo, não
    trocam o principal e não podem ficar presos por isso.
    """
    if pai is not None and pai.situacao == "desativado" and str(pai.id) != atual:
        raise RegraViolada(
            "O sistema principal escolhido foi desativado. Escolha um que esteja em uso."
        )


@dataclass(frozen=True)
class ClassificacaoCalculada:
    """O que o servidor conclui das respostas: o registro, a fila e o pedido usam o mesmo."""

    c: object
    respostas_lidas: RespostasDoRegistro
    #: Nulas quando só a natureza foi escolhida: a régua gravada fica como está.
    respostas: dict | None
    pai: Ativo | None
    pai_id: UUID | None
    natureza: str | None
    confirmar: str | None
    subtipo: str | None
    parte_de_id: UUID | None
    #: Nulo só com a gestão em "Não sei" no registro: o ativo nasce na fila (D16).
    gestao: str | None
    #: O nome da gestão para o histórico; "gestão a definir" com a gestão em "Não sei".
    rotulo_da_gestao: str
    produto_digital: bool
    #: Nula sem triagem no pedido: a profundidade do ativo fica.
    profundidade: str | None
    camada: str


#: O campo da régua de classificação nas recusas que apontam o campo (C.2).
CAMPO_DA_REGUA = "respostas_do_registro"


def conferir_onde_roda_do_registro(sessao: Session, hospedagens: set[str]) -> None:
    """Confere onde roda no registro: só opções da lista, sem "a confirmar" (hospedagem).

    "A confirmar" é a falta de resposta: quem não sabe marca "Não sei" ou não manda nada.

    Raises:
        RegraViolada: opção fora da lista ou "a confirmar", com o campo `onde_roda`.
    """
    respostas = set(
        sessao.scalars(
            select(Hospedagem.codigo).where(
                Hospedagem.codigo.in_(hospedagens), Hospedagem.e_pendencia.is_(False)
            )
        )
    )
    if respostas != hospedagens:
        raise RegraViolada("Escolha onde ele roda entre as opções da lista.", campo="onde_roda")


def suporte_do_corpo(dados: RegistroDeAtivo) -> RespostaDoRegistro | None:
    """Acha a resposta da o2 (quem dá suporte) no corpo do registro (suporte, empresa terceira)."""
    return next((r for r in dados.respostas_da_ficha if r.pergunta_id == "o2"), None)


def principal_da_escolhida(sessao: Session, escolhida: Classificacao) -> Ativo | None:
    """Acha o principal da natureza escolhida (pai, parte de); nulo quando ela não tem um."""
    principal = escolhida.pai or escolhida.parte_de
    return sessao.get(Ativo, UUID(principal)) if principal else None


def roda_dentro_de_outro(dados: RegistroDeAtivo, escolhida: Classificacao | None = None) -> bool:
    """Diz se o ativo novo roda dentro de um sistema principal e herda dele (dentro, herança).

    Args:
        escolhida: a natureza escolhida no lugar da das respostas; vale o principal dela, e a
            régua que diz "roda dentro de outro" não conta.
    """
    if escolhida is not None:
        return bool(escolhida.pai or escolhida.parte_de)
    return dados.respostas_do_registro.get("dentro") == "sim"


def herda_onde_roda(dados: RegistroDeAtivo, escolhida: Classificacao | None = None) -> bool:
    """Diz se o ativo novo herda onde roda da plataforma ou do sistema principal (herança).

    Args:
        escolhida: a natureza escolhida no lugar da das respostas (ver `roda_dentro_de_outro`).
    """
    return bool(dados.ferramenta_id) or roda_dentro_de_outro(dados, escolhida)


def marcas_do_corpo(
    dados: RegistroDeAtivo, *, natureza: str | None, escolhida: Classificacao | None = None
) -> frozenset[str]:
    """Confere e devolve as marcas "Não sei" do corpo do registro (campos_nao_sei, marca).

    O valor e a marca do mesmo campo nunca vão juntos; a marca que outra regra torna sem
    efeito (torre, herança, componente, suporte interno) sai.

    Args:
        natureza: a natureza calculada pela régua.
        escolhida: a natureza escolhida no lugar da das respostas (decide a herança).
    Returns:
        As marcas que ficam gravadas.
    Raises:
        RegraViolada: marca fora da lista, repetida, de campo que não aceita "Não sei", ou
            junto com um valor (com o `campo`).
    """
    suporte = suporte_do_corpo(dados)
    respondidos = {
        "familia": texto_dado(dados.familia),
        "natureza_declarada": bool(dados.natureza_declarada),
        "fornecedor": texto_dado(dados.respostas_do_registro.get("fornecedor")),
        "torre": bool(dados.torre_id),
        "lider_da_torre": dados.lider_da_torre_id is not None,
        "n2": bool(dados.n2_id),
        "responsavel_tecnico": bool(
            dados.responsavel_tecnico_id or dados.responsavel_tecnico_informado
        ),
        "bp": bool(dados.bp_n2_id) or dados.bp_nao_se_aplica,
        "responsavel_negocio": bool(
            dados.responsavel_negocio_id
            or dados.responsavel_negocio_informado
            or dados.responsavel_negocio_nao_se_aplica
        ),
        "criticidade": bool(dados.criticidade),
        "tolerancia": bool(dados.tolerancia),
        "funcoes": bool(dados.funcoes),
        "empresa_terceira": texto_dado(suporte.complemento if suporte else None),
        "acesso_canal": bool(dados.acesso_canal),
        "onde_roda": bool(dados.hospedagens),
    }
    conferir_marcas(dados.campos_nao_sei, respondidos)
    return marcas_que_valem(
        dados.campos_nao_sei,
        herda_onde_roda=herda_onde_roda(dados, escolhida),
        pede_funcoes=natureza != "componente",
        pede_empresa=suporte_por_terceiro(
            None if suporte is None or suporte.nao_sei else suporte.valor
        ),
    )


def gestao_escolhida(
    sessao: Session, codigo: str | None, *, aceita_nao_sei: bool
) -> ModeloGestao | None:
    """Acha o modelo de gestão escolhido, ou aceita o "Não sei" do registro (gestão, fila).

    Returns:
        O modelo de gestão; nulo só com o "Não sei" aceito.
    Raises:
        RegraViolada: gestão sem resposta ou fora da lista, com o campo `modelo_gestao`.
    """
    gestao = sessao.get(ModeloGestao, codigo) if codigo else None
    if gestao is not None or (aceita_nao_sei and codigo == GESTAO_NAO_SEI):
        return gestao
    # Só o registro oferece o "Não sei"; a fila e a reclassificação pedem a gestão.
    frase = FALTA_GESTAO if aceita_nao_sei else "Escolha o modelo de gestão."
    raise RegraViolada(frase, campo="modelo_gestao")


def faltas_da_classificacao(
    sessao: Session,
    respostas_brutas: dict,
    produto: dict,
    modelo_gestao: str | None,
    *,
    aceita_gestao_nao_sei: bool,
    escolhida: Classificacao | None = None,
    aceita_sem_produto: bool = False,
) -> list[Falta]:
    """Lista todas as faltas da classificação, sem gravar (régua, gestão, produto digital).

    Args:
        escolhida: a natureza escolhida no lugar da das respostas; a gestão e o produto digital
            seguem ela, e a régua incompleta não falta. Nula, vale a das respostas.
        aceita_sem_produto: o produto digital sem resposta não falta (a pendência antiga que a
            edição do registro não cria).
    Returns:
        As faltas da régua, da gestão e do produto digital, cada uma com o campo.
    Raises:
        RegraViolada: resposta fora da lista da régua ou do produto.
    """
    conferir_respostas(respostas_brutas)
    conferir_produto(produto)
    respostas = respostas_do_json(respostas_brutas)
    pai = _pai(sessao, respostas)
    c = classificar(respostas, pai_e_desenvolvida=bool(pai and pai.natureza == "desenvolvida"))
    faltas = []
    if respostas.pai and pai is None:
        faltas.append(
            Falta(CAMPO_DA_REGUA, "Escolha um sistema principal que exista no inventário.")
        )
    elif c.falta and escolhida is None:
        # Com a natureza escolhida, a régua incompleta não decide nada: fica como veio.
        faltas.append(Falta(CAMPO_DA_REGUA, c.falta))
    natureza = (escolhida or c).natureza
    try:
        gestao_escolhida(
            sessao, gestao_fixa(natureza) or modelo_gestao, aceita_nao_sei=aceita_gestao_nao_sei
        )
    except RegraViolada as erro:
        faltas.append(Falta("modelo_gestao", str(erro)))
    sem_resposta = any(k not in produto for k in PERGUNTAS_DE_PRODUTO)
    if pede_produto_digital(natureza) and sem_resposta and not aceita_sem_produto:
        faltas.append(Falta("produto", "Responda se ele é gerido como produto digital."))
    return faltas


def calcular_classificacao(
    sessao: Session,
    respostas_brutas: dict,
    produto: dict,
    modelo_gestao: str | None,
    triagem: list[str] | None,
    *,
    aceita_gestao_nao_sei: bool = False,
    escolhida: Classificacao | None = None,
    camada: str | None = None,
    aceita_sem_produto: bool = False,
) -> ClassificacaoCalculada:
    """Calcula a classificação que o servidor grava (natureza, gestão, profundidade, camada).

    Args:
        modelo_gestao: o código escolhido, ou `ns` ("Não sei").
        triagem: as quatro respostas que dão a profundidade; nula, a do ativo fica.
        aceita_gestao_nao_sei: o registro aceita a gestão em "Não sei", que deixa o ativo na
            fila; a conclusão da fila e a reclassificação, não.
        escolhida: a natureza escolhida no lugar da das respostas, com o principal, o subtipo e o
            "parte de" dela, que passam a ser o principal de quem herda. Nula, vale a
            classificação das respostas.
        camada: a camada que fica com a natureza escolhida; nula, sai da natureza.
        aceita_sem_produto: ver `faltas_da_classificacao`.
    Raises:
        RegraViolada: resposta fora da lista, régua incompleta, gestão ou produto sem resposta.
    """
    faltas = faltas_da_classificacao(
        sessao,
        respostas_brutas,
        produto,
        modelo_gestao,
        aceita_gestao_nao_sei=aceita_gestao_nao_sei,
        escolhida=escolhida,
        aceita_sem_produto=aceita_sem_produto,
    )
    if faltas:
        raise RegraViolada.das_faltas(faltas)
    # A natureza é recalculada aqui: o que o front calculou não vale.
    respostas = respostas_do_json(respostas_brutas)
    pai = _pai(sessao, respostas)
    c = escolhida or classificar(
        respostas, pai_e_desenvolvida=bool(pai and pai.natureza == "desenvolvida")
    )
    if escolhida is not None:
        pai = principal_da_escolhida(sessao, escolhida)
    return montar_a_classificacao(
        sessao,
        c,
        respostas,
        {**respostas_brutas, "produto": produto},
        pai=pai,
        produto=produto,
        modelo_gestao=modelo_gestao,
        profundidade=profundidade_da_triagem(triagem) if triagem is not None else None,
        camada=camada,
    )


def montar_a_classificacao(  # noqa: PLR0913
    sessao: Session,
    c: Classificacao,
    respostas: RespostasDoRegistro,
    a_gravar: dict | None,
    *,
    pai: Ativo | None,
    produto: dict,
    modelo_gestao: str | None,
    profundidade: str | None,
    camada: str | None,
) -> ClassificacaoCalculada:
    """Monta a classificação a gravar a partir da natureza (gestão fixa, camada, produto digital).

    Args:
        c: a natureza, com o principal, o subtipo e o "parte de" dela.
        respostas: a régua lida; o uso dela decide a camada de quem não roda dentro de outro.
        a_gravar: a régua que passa a ficar gravada; nula, fica a do ativo.
        pai: o sistema principal (ou o "parte de"); a camada de quem roda dentro dele é a dele.
        produto: a resposta de produto que vale, para o produto digital.
        modelo_gestao: o código escolhido; o componente técnico fica sempre com a TI.
        profundidade: a da triagem; nula, fica a do ativo.
        camada: a que fica; nula, sai da natureza ("app" quando a regra não decide).
    """
    # O componente é sempre da TI: o passo da gestão nem aparece para ele.
    codigo_da_gestao = gestao_fixa(c.natureza) or modelo_gestao
    gestao = sessao.get(ModeloGestao, codigo_da_gestao) if codigo_da_gestao else None
    camada = (
        camada
        or camada_de(c, respostas.uso, camada_do_pai=pai.camada_arquitetura if pai else None)
        or "app"
    )
    return ClassificacaoCalculada(
        c=c,
        respostas_lidas=respostas,
        respostas=a_gravar,
        pai=pai,
        pai_id=UUID(c.pai) if c.pai and c.natureza else None,
        natureza=c.natureza,
        confirmar=c.confirmar,
        subtipo=c.subtipo,
        parte_de_id=UUID(c.parte_de) if c.parte_de else None,
        gestao=gestao.codigo if gestao else None,
        rotulo_da_gestao=gestao.rotulo if gestao else "gestão a definir",
        produto_digital=e_produto_digital(c.natureza, produto),
        profundidade=profundidade,
        camada=camada,
    )


#: O componente registrado com os sistemas que o usam: cada um depende dele.
FONTE_DO_COMPONENTE = "registro:componente"


def _em_uso(sessao: Session, ativo_id: UUID, mensagem: str) -> Ativo:
    ativo = sessao.get(Ativo, ativo_id)
    if ativo is None or ativo.situacao == "desativado":
        raise RegraViolada(mensagem)
    return ativo


def _plataforma(
    sessao: Session, dados: RegistroDeAtivo, natureza: str | None, quem: str | None
) -> Ativo | None:
    if dados.ferramenta_id is None:
        return None
    if not pede_ferramenta(natureza, quem):
        raise RegraViolada(
            "A ferramenta vale só para automação, dados e apps feitos pela área em low-code."
        )
    return _em_uso(
        sessao, dados.ferramenta_id, "Escolha uma ferramenta que esteja em uso no inventário."
    )


def sistemas_que_usam(sessao: Session, ids: list[UUID], natureza: str | None) -> list[Ativo]:
    if not ids:
        return []
    if natureza != "componente":
        raise RegraViolada("Os sistemas que usam valem só para o componente técnico.")
    return [
        _em_uso(sessao, i, "Escolha sistemas que estejam em uso no inventário.")
        for i in dict.fromkeys(ids)
    ]


def ligar_quem_usa(
    sessao: Session, componente: Ativo, sistemas: list[Ativo], autor: UsuarioAtual
) -> None:
    """Cada sistema depende do componente. A ligação de infraestrutura que já existe fica."""
    ja_ligados = set(
        sessao.scalars(
            select(Dependencia.destino_id).where(
                Dependencia.origem_id == componente.id, Dependencia.tipo == "infra"
            )
        )
    )
    for s in sistemas:
        if s.id == componente.id or s.id in ja_ligados:
            continue
        sessao.add(
            Dependencia(
                origem_id=componente.id,
                destino_id=s.id,
                tipo="infra",
                situacao="ativa",
                fonte=FONTE_DO_COMPONENTE,
                declarada_no_ativo=componente.id,
                criado_por=autor.id,
            )
        )


def _hospedagens_de(sessao: Session, a: Ativo | None) -> list[str]:
    if a is None:
        return []
    return list(
        sessao.scalars(
            select(AtivoHospedagem.hospedagem)
            .where(AtivoHospedagem.ativo_id == a.id)
            .order_by(AtivoHospedagem.hospedagem)
        )
    )


def _onde_roda_do_registro(
    sessao: Session,
    hospedagens: set[str],
    plataforma: Ativo | None,
    calc: ClassificacaoCalculada,
    *,
    nao_sei: bool,
) -> list[str]:
    """Dá onde roda o ativo novo: o declarado, o da plataforma, o herdado ou a proposta."""
    return (
        sorted(hospedagens)
        or _hospedagens_de(sessao, plataforma)
        or _onde_roda_sem_resposta(
            sessao, calc.respostas_lidas, calc.natureza, calc.gestao, calc.pai, nao_sei=nao_sei
        )
    )


def contexto_do_registro_novo(
    sessao: Session, dados: RegistroDeAtivo, *, como_pendencia: bool = False
) -> tuple[ContextoDoAtivo, FonteDosDerivados]:
    """Prevê o contexto do ativo novo antes de gravar (contexto previsto, herança, onde roda).

    É o contexto que `registrar_completo` lê ao gravar as respostas da ficha: a natureza que
    vale, a gestão, quem construiu, onde roda (o declarado, o herdado ou a proposta), o
    produto digital e de quem herda. Profundidade e criticidade ficam nulas: nenhuma regra da
    resposta as lê, e a paisagem ainda pode elevar a profundidade.

    Args:
        como_pendencia: o registro pela planilha, que não pergunta qual natureza vale.
    Returns:
        O contexto e a fonte dos derivados que conferem as respostas da ficha.
    Raises:
        RegraViolada: o que o registro recusa antes das respostas (régua fora da lista, tipo
            informado sem o que ele pede, ferramenta fora de uso, marca "Não sei" inválida).
    """
    _escolha, escolhida = natureza_escolhida_no_registro(
        sessao, dados, como_pendencia=como_pendencia
    )
    c, r, pai = classificacao_prevista(sessao, dados.respostas_do_registro)
    if escolhida is not None:
        c, pai = escolhida, principal_da_escolhida(sessao, escolhida)
    calc = montar_a_classificacao(
        sessao,
        c,
        r,
        None,
        pai=pai,
        produto=dados.produto,
        modelo_gestao=dados.modelo_gestao,
        profundidade=None,
        camada=None,
    )
    plataforma = _plataforma(sessao, dados, c.natureza, r.quem)
    nao_sei = marcas_do_corpo(dados, natureza=c.natureza, escolhida=escolhida)
    onde_roda = tuple(
        sorted(
            _onde_roda_do_registro(
                sessao, set(dados.hospedagens), plataforma, calc, nao_sei="onde_roda" in nao_sei
            )
        )
    )
    quem = dados.respostas_do_registro.get("quem")
    herda = de_quem_herda_pela_classificacao(
        sessao, c.natureza, calc.pai_id, quem, lambda: plataforma
    )
    ctx = ContextoDoAtivo(
        natureza=c.natureza,
        gestao=calc.gestao,
        subtipo=calc.subtipo,
        produto_digital=calc.produto_digital,
        quem=quem,
        hospedagens=onde_roda,
        herda_de=herda.nome if herda else None,
    )
    fonte = FonteDosDerivados(
        triagem=tuple(dados.triagem),
        origens=tuple(origens_da_triagem(dados.triagem, onde_roda)),
        gestao=calc.gestao,
        quem=quem,
        hospedagens=onde_roda,
        natureza=c.natureza,
    )
    return ctx, fonte


SO_QUEM_REGISTRA = (
    "Registra ativo novo quem tem o perfil Owner, ou um superusuário. "
    "Peça o perfil Owner a um superusuário."
)


def pode_registrar(u: UsuarioAtual) -> bool:
    """Diz se a pessoa registra ativo novo (cadastrar, criar ativo, novo sistema, Owner).

    Registra quem pode ser Owner (`politica.tem_perfil_de_owner`, a régua de
    `banco.contas_de_owner.pode_ser_owner`): os perfis Owner e Superusuário, com a conta em
    vigor. O comum só lê, mesmo sendo responsável de algum ativo.
    """
    return tem_perfil_de_owner(u)


def exigir_pode_registrar(u: UsuarioAtual) -> None:
    """Barra quem não registra ativo novo (perfil Owner, superusuário, registro).

    Raises:
        NaoAutorizado: a pessoa não tem o perfil Owner nem é superusuário.
    """
    if not pode_registrar(u):
        raise NaoAutorizado(SO_QUEM_REGISTRA)


SO_EM_PROPRIO_NOME = (
    "Quem tem o perfil Owner registra o ativo em seu próprio nome. "
    "Para outro Owner, peça a troca a um superusuário."
)


def conferir_owner_de_quem_registra(
    sessao: Session, dados: RegistroDeAtivo, autor: UsuarioAtual
) -> None:
    """Confere, sem gravar, que o perfil Owner registra em nome próprio (Owner, dono, próprio).

    Raises:
        RegraViolada: quem tem o perfil Owner escolheu ou digitou outro Owner, com o campo
            `owner`.
    """
    if e_superusuario(autor):
        return
    if dados.owner_informado is not None:
        raise RegraViolada(SO_EM_PROPRIO_NOME, campo="owner")
    if dados.owner_id is None:
        return
    conta = sessao.get(Usuario, autor.id)
    propria = sessao.scalar(
        select(Pessoa.id)
        .where(or_(Pessoa.usuario_id == conta.id, Pessoa.email == conta.email))
        .limit(1)
    )
    if dados.owner_id != propria:
        raise RegraViolada(SO_EM_PROPRIO_NOME, campo="owner")


def com_o_owner_de_quem_registra(
    sessao: Session, dados: RegistroDeAtivo, autor: UsuarioAtual
) -> RegistroDeAtivo:
    """Põe quem registra como Owner do ativo novo (registrar em nome próprio, dono, Owner).

    O superusuário escolhe o Owner entre as pessoas ou o digita, e o corpo fica como veio.
    Quem tem o perfil Owner vira o Owner: sem `owner_id`, ou com o da própria pessoa, o corpo
    leva a pessoa ligada à conta (achada pelo e-mail ou cadastrada).

    Returns:
        O corpo com o `owner_id` de quem registra, ou o mesmo corpo para o superusuário.
    Raises:
        RegraViolada: quem tem o perfil Owner escolheu ou digitou outro Owner.
        Conflito: o e-mail da conta está numa pessoa ligada a outra conta.
    """
    if e_superusuario(autor):
        return dados
    pessoa = pessoa_da_conta(sessao, sessao.get(Usuario, autor.id), autor.id)
    if dados.owner_informado is not None or dados.owner_id not in (None, pessoa.id):
        raise RegraViolada(SO_EM_PROPRIO_NOME, campo="owner")
    return dados.model_copy(update={"owner_id": pessoa.id})


def concluir_registro(sessao: Session, ativo: Ativo, autor: UsuarioAtual) -> Ficha:
    """Conclui o ativo recém-registrado (derivados, ligações por resposta, montar a ficha)."""
    reaplicar_derivados(sessao, ativo)
    ligacoes_por_resposta.ligar_respostas_anteriores(sessao, ativo, autor)
    return montar_ficha(sessao, ativo, autor)


def _anotar_registro(
    sessao: Session,
    ativo: Ativo,
    autor: UsuarioAtual,
    calc: ClassificacaoCalculada,
    rotulo_da_gestao: str,
) -> None:
    """Grava no histórico o ativo registrado (evento do registro; nascido desativado, a baixa)."""
    c = calc.c
    rotulo_da_natureza = (
        sessao.get(Natureza, c.natureza).rotulo if c.natureza else "na fila de classificação"
    )
    sessao.add(
        AtivoEvento(
            ativo_id=ativo.id,
            tipo="registrado",
            texto=(
                f"Ativo registrado por {autor.nome}: {rotulo_da_natureza} · {rotulo_da_gestao} · "
                f"{sessao.get(Profundidade, calc.profundidade).rotulo}"
            ),
            dados={"natureza": c.natureza, "porque": c.porque, "confirmar": c.confirmar},
            por=autor.id,
        )
    )
    if ativo.situacao == SITUACAO_FINAL:
        anotar_desativacao(sessao, ativo, autor)


def registrar[T](
    sessao: Session,
    dados: RegistroDeAtivo,
    autor: UsuarioAtual,
    *,
    ativo_id: UUID | None = None,
    depois: Callable[[Session, Ativo, UsuarioAtual], T] = concluir_registro,
    como_pendencia: bool = False,
) -> T:
    """Registra o ativo novo (cadastrar, criar ativo, Owner escolhido, Camada 1).

    Grava só a Camada 1 e o Owner: os blocos da ficha do corpo (`respostas_da_ficha`,
    `ligacoes`, paisagem) são ignorados aqui; quem os grava é `registrar_completo`. Quem
    registra não vira Owner nem responsável técnico: o Owner é o `owner_id` do corpo, uma
    pessoa cadastrada.

    Args:
        ativo_id: o id do ativo novo, quando quem chama precisa dele antes do insert; nulo,
            o banco escolhe.
        depois: o passo final, com o ativo já gravado (`flush` feito). O padrão,
            `concluir_registro`, reaplica os derivados e devolve a ficha.
        como_pendencia: o que ainda não foi respondido nasce como pendência da ficha: o
            status sem resposta ("a confirmar") e as funções de negócio vazias passam. É o
            registro pela planilha; o modal pede tudo.
    Returns:
        O que `depois` devolve: a ficha, no padrão.
    Raises:
        NaoAutorizado: a pessoa não registra ativo novo.
        RegraViolada: Owner que não é pessoa cadastrada, e as regras do registro.
    """
    exigir_pode_registrar(autor)
    # Sem Owner, o registro pela carga e pelo semeador; a rota cobra a falta antes. O Owner
    # digitado chega por `registrar_completo`, que o resolve pela paisagem, como o técnico.
    conferir_pessoa_escolhida(sessao, dados.owner_id, "owner")
    situacao = _situacao_do_registro(dados.situacao, como_pendencia)
    conferir_identificacao(dados.nome, dados.descricao)
    nome = " ".join(dados.nome.split())
    normalizado = nome_normalizado(nome)
    recusar_nome_em_uso(sessao, nome)
    if _parece_tecnologia(sessao, nome) and not dados.instancia_propria:
        raise RegraViolada(PARECE_TECNOLOGIA)

    if dados.torre_id is not None and sessao.get(Torre, dados.torre_id) is None:
        raise RegraViolada("Escolha uma torre cadastrada.", campo="torre")
    funcoes = set(dados.funcoes)
    hospedagens = set(dados.hospedagens)
    conferir_onde_roda_do_registro(sessao, hospedagens)
    escolha, escolhida = natureza_escolhida_no_registro(
        sessao, dados, como_pendencia=como_pendencia
    )
    calc = calcular_classificacao(
        sessao,
        dados.respostas_do_registro,
        dados.produto,
        dados.modelo_gestao,
        dados.triagem,
        aceita_gestao_nao_sei=True,
        escolhida=escolhida,
    )
    # As faltas recusam antes da pergunta.
    escolha.exigir()
    c, respostas, pai = calc.c, calc.respostas_lidas, calc.pai
    nao_sei = marcas_do_corpo(dados, natureza=c.natureza, escolhida=escolhida)
    conferir_funcoes(sessao, funcoes, exige_uma=_exige_funcao(c.natureza, nao_sei, como_pendencia))
    exigir_principal_em_uso(pai)
    if hospedagens and roda_dentro_de_outro(dados, escolhida):
        raise RegraViolada(
            "Ele roda dentro de outro sistema e herda dele onde roda. "
            "Se o sistema principal estiver errado, corrija na ficha dele."
        )
    plataforma = _plataforma(sessao, dados, c.natureza, respostas.quem)
    if plataforma is not None and hospedagens:
        raise RegraViolada(
            "Ele roda na plataforma escolhida e herda dela onde roda. "
            "Se estiver errado, corrija na ficha da plataforma."
        )
    quem_usa = sistemas_que_usam(sessao, dados.sistemas_que_usam, c.natureza)
    profundidade = calc.profundidade
    marcar_autor_na_sessao(sessao, autor.id)
    ativo = Ativo(
        id=ativo_id,
        codigo=_codigo_livre(sessao, nome),
        owner_id=dados.owner_id,
        nome=nome,
        nome_normalizado=normalizado,
        instancia_propria=dados.instancia_propria,
        descricao=dados.descricao.strip(),
        tipo="sistema",
        situacao=situacao,
        torre_id=dados.torre_id,
        camada_arquitetura=calc.camada,
        natureza=c.natureza,
        natureza_confirmada=bool(c.natureza),
        pai_id=calc.pai_id,
        subtipo_extensao=calc.subtipo,
        parte_de_id=calc.parte_de_id,
        produto_digital=calc.produto_digital,
        respostas_do_registro=calc.respostas,
        # A gestão em "Não sei" fica sem código: o ativo nasce na fila (D16).
        modelo_gestao=calc.gestao,
        gestao_confirmada=calc.gestao is not None,
        profundidade=profundidade,
        classificacao_origem="registro",
        # Quem registra e escolhe as caixas do mapa está declarando: nascem confirmadas.
        funcoes_confirmadas=bool(funcoes),
        hospedagem_confirmada=bool(hospedagens),
        campos_nao_sei=na_ordem_da_lista(nao_sei),
        versao=1,
        criado_por=autor.id,
    )
    _inserir_o_ativo(sessao, ativo)
    sessao.add_all(AtivoFuncao(ativo_id=ativo.id, funcao_id=f) for f in sorted(funcoes))
    onde_roda = _onde_roda_do_registro(
        sessao, hospedagens, plataforma, calc, nao_sei="onde_roda" in nao_sei
    )
    if plataforma is not None:
        sessao.add(
            Dependencia(
                origem_id=plataforma.id,
                destino_id=ativo.id,
                tipo="infra",
                situacao="ativa",
                fonte=FONTE_DA_FERRAMENTA_DO_REGISTRO,
                declarada_no_ativo=ativo.id,
                criado_por=autor.id,
            )
        )
    ligar_quem_usa(sessao, ativo, quem_usa, autor)
    sessao.add_all(AtivoHospedagem(ativo_id=ativo.id, hospedagem=h) for h in onde_roda)
    sessao.add(
        Triagem(
            ativo_id=ativo.id,
            respostas=list(dados.triagem),
            origens=origens_da_triagem(dados.triagem, onde_roda),
            profundidade=profundidade,
            respondida_por=autor.id,
            vigente=True,
        )
    )
    _anotar_registro(sessao, ativo, autor, calc, calc.rotulo_da_gestao)
    anotar_a_escolha(sessao, ativo, autor, escolha)
    sessao.flush()
    return depois(sessao, ativo, autor)
