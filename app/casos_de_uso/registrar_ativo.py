"""O registro: pré-checagens sem gravar e a conclusão, numa transação só."""

from __future__ import annotations

from dataclasses import dataclass, replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.gravar import inserir
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoArea,
    AtivoEvento,
    AtivoFuncao,
    AtivoHospedagem,
    Triagem,
)
from app.banco.tabelas_organizacao import Area, Torre
from app.banco.tabelas_vocabulario import (
    Funcao,
    Hospedagem,
    ModeloGestao,
    Natureza,
    PalavraDeAtivo,
    Profundidade,
    TermoDeTecnologia,
)
from app.casos_de_uso import ligacoes_por_resposta
from app.casos_de_uso.ler_ficha import catalogo_de_perguntas, montar_ficha
from app.casos_de_uso.responder_ficha import reaplicar_derivados
from app.dominio.classificacao import (
    PERGUNTAS_DE_PRODUTO,
    VALORES_DAS_RESPOSTAS,
    RespostasDoRegistro,
    camada_de,
    classificar,
    conferir_produto,
    conferir_respostas,
    pede_produto_digital,
    respostas_do_json,
)
from app.dominio.completude import CAMPOS_DA_CAMADA_1
from app.dominio.derivados import origens_da_triagem
from app.dominio.erros import Conflito, RegraViolada
from app.dominio.funil import ResultadoDoFunil, avaliar
from app.dominio.identidade import UsuarioAtual
from app.dominio.nome_do_ativo import (
    conferir_identificacao,
    nome_normalizado,
    parece_tecnologia,
)
from app.dominio.organizacao import codigo_do_nome
from app.dominio.perguntas import NIVEIS_DA_PROFUNDIDADE
from app.dominio.politica import exigir_torre_ao_registrar
from app.dominio.profundidade import profundidade_da_triagem
from app.esquemas.ativos import (
    AvisosDaIdentificacao,
    DuplicadoParecido,
    Ficha,
    IdentificacaoEntrada,
    IdentificacaoSaida,
    PerguntasPrevistas,
    ProfundidadeSaida,
    RegistroDeAtivo,
)

JA_EXISTE = (
    "Já existe um ativo com este nome. Abra a ficha existente ou diferencie o nome "
    "(ex.: unidade ou ambiente)."
)
PARECE_TECNOLOGIA = (
    "O nome parece uma tecnologia: cadastre no Catálogo de tecnologias "
    "ou confirme que é uma instância própria."
)


TETO_DE_PARECIDOS = 5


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


def checar_identificacao(sessao: Session, dados: IdentificacaoEntrada) -> IdentificacaoSaida:
    normalizado = nome_normalizado(dados.nome)
    igual = sessao.scalar(select(Ativo.id).where(Ativo.nome_normalizado == normalizado))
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
        bloqueio = JA_EXISTE
    elif tecnologias and not dados.instancia_propria:
        bloqueio = PARECE_TECNOLOGIA

    return IdentificacaoSaida(
        ok=bloqueio is None,
        bloqueio=bloqueio,
        avisos=AvisosDaIdentificacao(
            duplicado_parecido=[DuplicadoParecido(id=i, nome=n, torre=t) for i, n, t in parecidos],
            parece_tecnologia=list(tecnologias),
        ),
    )


def _pai(sessao: Session, respostas: RespostasDoRegistro) -> Ativo | None:
    if not respostas.pai:
        return None
    try:
        return sessao.get(Ativo, UUID(respostas.pai))
    except ValueError:
        return None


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


def prever_profundidade(sessao: Session, triagem: list[str]) -> ProfundidadeSaida:
    codigo = profundidade_da_triagem(triagem)
    dicionario = sessao.get(Profundidade, codigo)
    # Só as da ficha: restrita e retirada não são pedidas a ninguém.
    gerais = [
        p
        for p in catalogo_de_perguntas(sessao)
        if not p.so_para_naturezas and p.destino == "ficha"
    ]
    return ProfundidadeSaida(
        profundidade=codigo,
        perguntas_previstas=PerguntasPrevistas(
            camada_1=len(CAMPOS_DA_CAMADA_1),
            intermediaria=sum(
                1 for p in gerais if p.nivel in NIVEIS_DA_PROFUNDIDADE["intermediaria"]
            ),
            profunda=sum(1 for p in gerais if p.nivel in NIVEIS_DA_PROFUNDIDADE["profunda"]),
        ),
        tempo_estimado=dicionario.tempo_estimado,
        meses_do_selo=dicionario.meses_do_selo,
    )


def _codigo_livre(sessao: Session, nome: str) -> str:
    """Slug estável. Nomes diferentes podem dar o mesmo slug: "a b" e "a-b"."""
    try:
        base = codigo_do_nome(nome)
    except RegraViolada:
        base = "ativo"
    existentes = set(sessao.scalars(select(Ativo.codigo).where(Ativo.codigo.like(f"{base}%"))))
    if base not in existentes:
        return base
    numero = 2
    while f"{base}-{numero}" in existentes:
        numero += 1
    return f"{base}-{numero}"


def _hospedagens_iniciais(
    sessao: Session, r: RespostasDoRegistro, natureza: str | None, gestao: str, pai: Ativo | None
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
    respostas: dict
    pai: Ativo | None
    pai_id: UUID | None
    natureza: str | None
    confirmar: str | None
    subtipo: str | None
    parte_de_id: UUID | None
    gestao: str
    areas: list[UUID]
    produto_digital: bool
    profundidade: str
    camada: str


def calcular_classificacao(
    sessao: Session,
    respostas_brutas: dict,
    produto: dict,
    modelo_gestao: str,
    areas_pedidas: list[UUID],
    triagem: list[str],
) -> ClassificacaoCalculada:
    conferir_respostas(respostas_brutas)
    conferir_produto(produto)
    # A natureza é recalculada aqui: o que o front calculou não vale.
    respostas = respostas_do_json(respostas_brutas)
    pai = _pai(sessao, respostas)
    if respostas.pai and pai is None:
        raise RegraViolada("Escolha um sistema principal que exista no inventário.")
    c = classificar(respostas, pai_e_desenvolvida=bool(pai and pai.natureza == "desenvolvida"))
    if c.falta:
        raise RegraViolada(c.falta)
    gestao = sessao.get(ModeloGestao, modelo_gestao)
    if gestao is None:
        raise RegraViolada("Escolha o modelo de gestão.")
    areas = list(dict.fromkeys(areas_pedidas))
    conhecidas = set(sessao.scalars(select(Area.id).where(Area.id.in_(areas))))
    if len(conhecidas) != len(areas):
        raise RegraViolada("Escolha áreas usuárias cadastradas.")
    if pede_produto_digital(c.natureza) and any(k not in produto for k in PERGUNTAS_DE_PRODUTO):
        raise RegraViolada("Responda as três perguntas de produto digital.")
    profundidade = profundidade_da_triagem(triagem)
    camada = (
        camada_de(c, respostas.uso, camada_do_pai=pai.camada_arquitetura if pai else None) or "app"
    )
    return ClassificacaoCalculada(
        c=c,
        respostas_lidas=respostas,
        respostas={**respostas_brutas, "produto": produto},
        pai=pai,
        pai_id=UUID(c.pai) if c.pai and c.natureza else None,
        natureza=c.natureza,
        confirmar=c.confirmar,
        subtipo=c.subtipo,
        parte_de_id=UUID(c.parte_de) if c.parte_de else None,
        gestao=gestao.codigo,
        areas=areas,
        produto_digital=pede_produto_digital(c.natureza)
        and all(produto.get(k) == "sim" for k in PERGUNTAS_DE_PRODUTO),
        profundidade=profundidade,
        camada=camada,
    )


def registrar(sessao: Session, dados: RegistroDeAtivo, autor: UsuarioAtual) -> Ficha:
    exigir_torre_ao_registrar(autor, dados.torre_id)
    conferir_identificacao(dados.nome, dados.descricao)
    nome = " ".join(dados.nome.split())
    normalizado = nome_normalizado(nome)
    if sessao.scalar(select(Ativo.id).where(Ativo.nome_normalizado == normalizado)):
        raise Conflito(JA_EXISTE)
    if _parece_tecnologia(sessao, nome) and not dados.instancia_propria:
        raise RegraViolada(PARECE_TECNOLOGIA)

    if dados.torre_id is not None and sessao.get(Torre, dados.torre_id) is None:
        raise RegraViolada("Escolha uma torre cadastrada.")
    funcoes = set(dados.funcoes)
    if set(sessao.scalars(select(Funcao.id).where(Funcao.id.in_(funcoes)))) != funcoes:
        raise RegraViolada("Escolha funções do mapa de processos.")
    hospedagens = set(dados.hospedagens)
    # "A confirmar" é a falta de resposta: quem não sabe não manda nada.
    respostas_de_onde_roda = set(
        sessao.scalars(
            select(Hospedagem.codigo).where(
                Hospedagem.codigo.in_(hospedagens), Hospedagem.e_pendencia.is_(False)
            )
        )
    )
    if respostas_de_onde_roda != hospedagens:
        raise RegraViolada("Escolha onde ele roda entre as opções da lista.")
    calc = calcular_classificacao(
        sessao,
        dados.respostas_do_registro,
        dados.produto,
        dados.modelo_gestao,
        dados.areas,
        dados.triagem,
    )
    c, respostas, pai, areas = calc.c, calc.respostas_lidas, calc.pai, calc.areas
    exigir_principal_em_uso(pai)
    if hospedagens and respostas.dentro == "sim":
        raise RegraViolada(
            "Ele roda dentro de outro sistema e herda dele onde roda. "
            "Se o sistema principal estiver errado, corrija na ficha dele."
        )
    gestao = sessao.get(ModeloGestao, calc.gestao)
    profundidade = calc.profundidade
    marcar_autor_na_sessao(sessao, autor.id)
    ativo = Ativo(
        codigo=_codigo_livre(sessao, nome),
        nome=nome,
        nome_normalizado=normalizado,
        instancia_propria=dados.instancia_propria,
        descricao=dados.descricao.strip(),
        tipo="sistema",
        situacao="implementacao",
        torre_id=dados.torre_id,
        camada_arquitetura=calc.camada,
        natureza=c.natureza,
        natureza_confirmada=bool(c.natureza),
        pai_id=calc.pai_id,
        subtipo_extensao=calc.subtipo,
        parte_de_id=calc.parte_de_id,
        produto_digital=calc.produto_digital,
        respostas_do_registro=calc.respostas,
        modelo_gestao=gestao.codigo,
        gestao_confirmada=True,
        profundidade=profundidade,
        classificacao_origem="registro",
        # Quem registra e escolhe as caixas do mapa está declarando: nascem confirmadas.
        funcoes_confirmadas=bool(funcoes),
        hospedagem_confirmada=bool(hospedagens),
        versao=1,
        criado_por=autor.id,
    )
    inserir(sessao, ativo, ao_colidir=JA_EXISTE)
    sessao.add_all(AtivoFuncao(ativo_id=ativo.id, funcao_id=f) for f in sorted(funcoes))

    sessao.add_all(
        AtivoArea(ativo_id=ativo.id, area_id=area, principal=i == 0) for i, area in enumerate(areas)
    )
    onde_roda = sorted(hospedagens) or _hospedagens_iniciais(
        sessao, respostas, c.natureza, gestao.codigo, pai
    )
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
    rotulo_da_natureza = (
        sessao.get(Natureza, c.natureza).rotulo if c.natureza else "natureza a confirmar"
    )
    sessao.add(
        AtivoEvento(
            ativo_id=ativo.id,
            tipo="registrado",
            texto=(
                f"Ativo registrado por {autor.nome}: {rotulo_da_natureza} · {gestao.rotulo} · "
                f"{sessao.get(Profundidade, profundidade).rotulo}"
            ),
            dados={"natureza": c.natureza, "porque": c.porque, "confirmar": c.confirmar},
            por=autor.id,
        )
    )
    sessao.flush()
    reaplicar_derivados(sessao, ativo)
    ligacoes_por_resposta.ligar_respostas_anteriores(sessao, ativo, autor)
    return montar_ficha(sessao, ativo, autor)
