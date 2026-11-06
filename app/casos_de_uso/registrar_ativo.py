"""O registro: pré-checagens sem gravar e a conclusão, numa transação só."""

from __future__ import annotations

from dataclasses import replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.gravar import inserir
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoArea,
    AtivoEvento,
    AtivoHospedagem,
    Triagem,
)
from app.banco.tabelas_organizacao import Area, Torre
from app.banco.tabelas_vocabulario import (
    ModeloGestao,
    Natureza,
    PalavraDeAtivo,
    Profundidade,
    TermoDeTecnologia,
)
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
    gerais = [p for p in catalogo_de_perguntas(sessao) if not p.so_para_naturezas]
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
    if natureza in {"modulo", "extensao"} and pai is not None:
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


def registrar(sessao: Session, dados: RegistroDeAtivo, autor: UsuarioAtual) -> Ficha:
    exigir_torre_ao_registrar(autor, dados.torre_id)
    conferir_identificacao(dados.nome, dados.descricao)
    nome = " ".join(dados.nome.split())
    normalizado = nome_normalizado(nome)
    if sessao.scalar(select(Ativo.id).where(Ativo.nome_normalizado == normalizado)):
        raise Conflito(JA_EXISTE)
    if _parece_tecnologia(sessao, nome) and not dados.instancia_propria:
        raise RegraViolada(PARECE_TECNOLOGIA)

    conferir_respostas(dados.respostas_do_registro)
    conferir_produto(dados.produto)
    # A natureza é recalculada aqui: o que o front calculou não vale.
    respostas = respostas_do_json(dados.respostas_do_registro)
    pai = _pai(sessao, respostas)
    if respostas.pai and pai is None:
        raise RegraViolada("Escolha um sistema principal que exista no inventário.")
    c = classificar(respostas, pai_e_desenvolvida=bool(pai and pai.natureza == "desenvolvida"))
    if c.falta:
        raise RegraViolada(c.falta)

    gestao = sessao.get(ModeloGestao, dados.modelo_gestao)
    if gestao is None:
        raise RegraViolada("Escolha o modelo de gestão.")
    if dados.torre_id is not None and sessao.get(Torre, dados.torre_id) is None:
        raise RegraViolada("Escolha uma torre cadastrada.")
    areas = list(dict.fromkeys(dados.areas))
    conhecidas = set(sessao.scalars(select(Area.id).where(Area.id.in_(areas))))
    if len(conhecidas) != len(areas):
        raise RegraViolada("Escolha áreas usuárias cadastradas.")
    if pede_produto_digital(c.natureza) and any(
        k not in dados.produto for k in PERGUNTAS_DE_PRODUTO
    ):
        raise RegraViolada("Responda as três perguntas de produto digital.")
    profundidade = profundidade_da_triagem(dados.triagem)

    marcar_autor_na_sessao(sessao, autor.id)
    camada = (
        camada_de(c, respostas.uso, camada_do_pai=pai.camada_arquitetura if pai else None) or "app"
    )
    ativo = Ativo(
        codigo=_codigo_livre(sessao, nome),
        nome=nome,
        nome_normalizado=normalizado,
        instancia_propria=dados.instancia_propria,
        descricao=dados.descricao.strip(),
        tipo="sistema",
        situacao="implementacao",
        torre_id=dados.torre_id,
        camada_arquitetura=camada,
        natureza=c.natureza,
        natureza_confirmada=bool(c.natureza),
        pai_id=UUID(c.pai) if c.pai and c.natureza else None,
        subtipo_extensao=c.subtipo,
        parte_de_id=UUID(c.parte_de) if c.parte_de else None,
        produto_digital=pede_produto_digital(c.natureza)
        and all(dados.produto.get(k) == "sim" for k in PERGUNTAS_DE_PRODUTO),
        respostas_do_registro={**dados.respostas_do_registro, "produto": dados.produto},
        modelo_gestao=gestao.codigo,
        gestao_confirmada=True,
        profundidade=profundidade,
        classificacao_origem="registro",
        versao=1,
        criado_por=autor.id,
    )
    inserir(sessao, ativo, ao_colidir=JA_EXISTE)

    sessao.add_all(
        AtivoArea(ativo_id=ativo.id, area_id=area, principal=i == 0) for i, area in enumerate(areas)
    )
    sessao.add_all(
        AtivoHospedagem(ativo_id=ativo.id, hospedagem=h)
        for h in _hospedagens_iniciais(sessao, respostas, c.natureza, gestao.codigo, pai)
    )
    sessao.add(
        Triagem(
            ativo_id=ativo.id,
            respostas=list(dados.triagem),
            origens=["declarada"] * len(dados.triagem),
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
    return montar_ficha(sessao, ativo, autor)
