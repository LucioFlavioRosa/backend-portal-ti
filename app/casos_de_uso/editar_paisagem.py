"""Editar a Camada 1, as funções, a hospedagem, e desativar. A classificação não muda aqui."""

from __future__ import annotations

import re
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoArea,
    AtivoEvento,
    AtivoFuncao,
    AtivoHospedagem,
)
from app.banco.tabelas_organizacao import N2, Area, Pessoa, Torre
from app.banco.tabelas_vocabulario import (
    Criticidade,
    Funcao,
    Hospedagem,
    SituacaoAtivo,
    ToleranciaParada,
)
from app.casos_de_uso import achar_ou_cadastrar_pessoa
from app.casos_de_uso.edicao_de_ativo import (
    carimbar,
    conferir_versao,
    para_editar,
    quebrar_selo,
    quebrar_selo_dos_dependentes,
)
from app.casos_de_uso.elevar_profundidade import elevar_o_ativo
from app.casos_de_uso.ler_ficha import alvo_da_edicao, buscar_ativo, montar_ficha
from app.casos_de_uso.responder_ficha import reaplicar_derivados
from app.dominio.erros import Conflito, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.inventario import SITUACOES_DA_BASE
from app.dominio.nome_do_ativo import DESCRICAO_MINIMA
from app.dominio.politica import (
    exigir_definir_responsaveis,
    exigir_edicao_da_ficha,
)
from app.esquemas.ativos import (
    Ficha,
    FuncoesEdicao,
    HospedagemEdicao,
    PaisagemEdicao,
)
from app.esquemas.organizacao import PessoaNova

RESPONSAVEL_SEM_EMAIL = (
    "Escolha uma pessoa com e-mail: busque no diretório ou entre as pessoas cadastradas. "
    "Empresa ou equipe de suporte vai em "
    "Quem dá suporte"
    " ou no fornecedor."
)
ATIVO_DESCONTINUADO_NAO_VOLTA = (
    "Ativo descontinuado não volta a ficar ativo. "
    "Se ele voltou a ser usado, registre um ativo novo."
)

#: Quem pode mudar estes é `define_responsaveis`, não quem só edita a ficha.
CAMPOS_DE_RESPONSABILIDADE = (
    "torre_id",
    "n2_id",
    "responsavel_tecnico_id",
    "responsavel_negocio_id",
)
#: O responsável também pode vir por nome; o caso de uso o troca pelo id.
RESPONSAVEL_INFORMADO = {
    "responsavel_tecnico_id": "responsavel_tecnico_informado",
    "responsavel_negocio_id": "responsavel_negocio_informado",
}
#: O link de "Como pedir acesso ou suporte": a mesma regra que o banco confere (0022).
LINK = re.compile(r"https?://\S+", re.IGNORECASE)
TAMANHO_DO_LINK = 2048
CAMPOS_DE_CLASSIFICACAO = frozenset(
    {"natureza", "modelo_gestao", "profundidade", "pai_id", "triagem", "camada_arquitetura"}
)
MOTIVO_DA_QUEBRA = {
    "descricao": "O que faz alterado",
    "situacao": "Situação alterada",
    "cmdb_codigo": "Código na CMDB alterado",
    "acesso_suporte_url": "Como pedir acesso ou suporte alterado",
    "criticidade": "Criticidade alterada",
    "tolerancia": "Tolerância à parada alterada",
    "torre_id": "Torre alterada",
    "n2_id": "N2 da torre alterado",
    "responsavel_tecnico_id": "Responsável técnico alterado",
    "responsavel_negocio_id": "Responsável de negócio alterado",
}


def _exigir_no_dicionario(sessao: Session, tabela, codigo: str | None, frase: str) -> None:  # noqa: ANN001
    if codigo is not None and sessao.get(tabela, codigo) is None:
        raise RegraViolada(frase)


def editar_paisagem(sessao: Session, id: UUID, dados: PaisagemEdicao, autor: UsuarioAtual) -> Ficha:
    a = buscar_ativo(sessao, id, trava=True)
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))

    extras = set(dados.model_extra or ())
    if extras & CAMPOS_DE_CLASSIFICACAO:
        raise RegraViolada("A classificação muda por pedido de reclassificação.")
    if extras:
        raise RegraViolada(f"Campo desconhecido: {sorted(extras)[0]}.")
    conferir_versao(a, dados.versao)

    enviados = dados.model_fields_set - {"versao", *RESPONSAVEL_INFORMADO.values()}
    # Responsável por nome: vira o id de quem já está no cadastro, ou fica para cadastrar.
    informados = {c for c, i in RESPONSAVEL_INFORMADO.items() if getattr(dados, i) is not None}
    # Antes de procurar: achar toma a trava da pessoa, e quem não pode não entra na fila.
    # O front só manda o responsável por nome quando ele muda.
    if informados:
        nova_torre = dados.torre_id if "torre_id" in enviados else a.torre_id
        exigir_definir_responsaveis(autor, a.torre_id, nova_torre)
    dados, a_cadastrar = _responsaveis_informados(sessao, dados)
    enviados |= informados
    mudam = {
        c for c in enviados & set(CAMPOS_DE_RESPONSABILIDADE) if getattr(dados, c) != getattr(a, c)
    } | set(a_cadastrar)
    if mudam:
        nova_torre = dados.torre_id if "torre_id" in enviados else a.torre_id
        exigir_definir_responsaveis(autor, a.torre_id, nova_torre)
    # Só depois da permissão: quem não define responsáveis não cria pessoa nenhuma.
    if a_cadastrar:
        # A mesma pessoa nos dois campos é um cadastro só.
        por_chave: dict[str, UUID] = {}
        novos = {}
        for campo, pessoa in a_cadastrar.items():
            k = achar_ou_cadastrar_pessoa.chave(pessoa)
            if k not in por_chave:
                por_chave[k] = achar_ou_cadastrar_pessoa.cadastrar(sessao, pessoa, autor)
            novos[campo] = por_chave[k]
        dados = dados.model_copy(update=novos)
    # Descontinuar é definitivo (P23, que substitui a P15): ninguém reativa.
    if "situacao" in enviados and a.situacao == "desativado" and dados.situacao != a.situacao:
        raise RegraViolada(ATIVO_DESCONTINUADO_NAO_VOLTA)

    _conferir_valores(sessao, a, dados, enviados)
    marcar_autor_na_sessao(sessao, autor.id)
    antes = {c: getattr(a, c) for c in MOTIVO_DA_QUEBRA}
    areas_antes = areas_de(sessao, a) if "areas" in enviados else None

    if "descricao" in enviados:
        a.descricao = (dados.descricao or "").strip()
    for campo in ("situacao", "cmdb_codigo"):
        if campo in enviados:
            setattr(a, campo, getattr(dados, campo))
    if "acesso_suporte_url" in enviados:
        a.acesso_suporte_url = (dados.acesso_suporte_url or "").strip() or None
    # Salvar a proposta da triagem com o mesmo valor é confirmá-la: deixa de ser derivada.
    if "criticidade" in enviados and (
        dados.criticidade != a.criticidade or a.criticidade_origem == "derivada"
    ):
        a.criticidade = dados.criticidade
        a.criticidade_origem = "Plataforma" if dados.criticidade else None
    if "tolerancia" in enviados and dados.tolerancia != a.tolerancia:
        a.tolerancia = dados.tolerancia
        a.tolerancia_origem = "Plataforma" if dados.tolerancia else None
    _aplicar_responsabilidade(sessao, a, dados, enviados)
    # Lista vazia não apaga: quem usa saiu das regras, e os vínculos antigos ficam guardados.
    if "areas" in enviados and dados.areas:
        trocar_areas(sessao, a, dados.areas)
    elevar_o_ativo(sessao, a, autor.id)

    carimbar(a)
    sessao.flush()
    # Preencher o que estava vazio não derruba o selo; mudar um valor que existia, sim (§12.2).
    motivos = [m for c, m in MOTIVO_DA_QUEBRA.items() if antes[c] and antes[c] != getattr(a, c)]
    if areas_antes and areas_antes != areas_de(sessao, a):
        motivos.append("\"Quem usa\" alterado")
    quebrar_selo(sessao, a.id, motivos, autor.id)
    if antes["situacao"] != a.situacao:
        quebrar_selo_dos_dependentes(sessao, a, autor.id)
    reaplicar_derivados(sessao, a)
    return montar_ficha(sessao, a, autor)


def _responsaveis_informados(
    sessao: Session, dados: PaisagemEdicao
) -> tuple[PaisagemEdicao, dict[str, PessoaNova]]:
    """Quem já está no cadastro vira o id; quem não está volta à parte, para cadastrar
    depois da permissão. Achar não grava nada."""
    achados: dict[str, object] = {}
    a_cadastrar: dict[str, PessoaNova] = {}
    for campo_do_id, campo_informado in RESPONSAVEL_INFORMADO.items():
        informada = getattr(dados, campo_informado)
        if campo_informado not in dados.model_fields_set or informada is None:
            continue
        if campo_do_id in dados.model_fields_set:
            raise RegraViolada("Informe o responsável pela lista ou pelo nome, não pelos dois.")
        # Responsável é uma pessoa com e-mail (refinamento de campos, PR 8): sem ele, ela não
        # recebe pendência nem aprova selo. Empresa e equipe vão para a o2 ou o fornecedor.
        if not (informada.email or "").strip():
            raise RegraViolada(RESPONSAVEL_SEM_EMAIL)
        pessoa_id = achar_ou_cadastrar_pessoa.achar(sessao, informada)
        if pessoa_id is None:
            a_cadastrar[campo_do_id] = informada
        else:
            achados[campo_do_id] = pessoa_id
    return dados.model_copy(update=achados), a_cadastrar


def areas_de(sessao: Session, a: Ativo) -> list:
    """Em ordem: a primeira é a principal, e trocá-la é mudança."""
    return list(
        sessao.scalars(
            select(AtivoArea.area_id)
            .where(AtivoArea.ativo_id == a.id)
            .order_by(AtivoArea.principal.desc(), AtivoArea.area_id)
        )
    )


def _conferir_valores(sessao: Session, a: Ativo, dados: PaisagemEdicao, enviados: set[str]) -> None:
    link = (dados.acesso_suporte_url or "").strip()
    if (
        "acesso_suporte_url" in enviados
        and link
        and (not LINK.fullmatch(link) or len(link) > TAMANHO_DO_LINK)
    ):
        raise RegraViolada("Informe o link do catálogo de serviços, começando por https://.")
    if "descricao" in enviados and len((dados.descricao or "").strip()) < DESCRICAO_MINIMA:
        raise RegraViolada("Descreva o que ele faz, com ao menos 5 caracteres.")
    if "situacao" in enviados:
        if dados.situacao == "desativado":
            raise RegraViolada("Use a desativação para descontinuar um ativo.")
        if dados.situacao is None or sessao.get(SituacaoAtivo, dados.situacao) is None:
            raise RegraViolada("Escolha uma situação da lista.")
    _exigir_no_dicionario(
        sessao, Criticidade, dados.criticidade, "Escolha uma criticidade da lista."
    )
    _exigir_no_dicionario(
        sessao, ToleranciaParada, dados.tolerancia, "Escolha uma tolerância da lista."
    )

    _exigir_no_dicionario(sessao, Torre, dados.torre_id, "Escolha uma torre cadastrada.")
    for campo in ("responsavel_tecnico_id", "responsavel_negocio_id"):
        pessoa_id = getattr(dados, campo)
        if pessoa_id is None or campo not in enviados:
            continue
        escolhida = sessao.get(Pessoa, pessoa_id)
        if escolhida is None:
            raise RegraViolada("Escolha uma pessoa cadastrada.")
        if not escolhida.email and pessoa_id != getattr(a, campo):
            raise RegraViolada(RESPONSAVEL_SEM_EMAIL)
    if "areas" in enviados and dados.areas:
        conhecidas = set(sessao.scalars(select(Area.id).where(Area.id.in_(dados.areas))))
        if conhecidas != set(dados.areas):
            raise RegraViolada("Escolha áreas cadastradas em Organização.")
    if dados.n2_id is not None:
        n2 = sessao.get(N2, dados.n2_id)
        torre = dados.torre_id if "torre_id" in enviados else a.torre_id
        if n2 is None or n2.torre_id != torre:
            raise RegraViolada("Escolha um N2 da torre deste ativo.")


def _aplicar_responsabilidade(
    sessao: Session, a: Ativo, dados: PaisagemEdicao, enviados: set[str]
) -> None:
    for campo in CAMPOS_DE_RESPONSABILIDADE:
        if campo in enviados:
            setattr(a, campo, getattr(dados, campo))
    # Mudou de torre sem dizer o N2: o antigo não pertence mais a ela.
    if "torre_id" in enviados and "n2_id" not in enviados and a.n2_id is not None:
        n2 = sessao.get(N2, a.n2_id)
        if n2 is not None and n2.torre_id != a.torre_id:
            a.n2_id = None


def trocar_areas(sessao: Session, a: Ativo, areas: list[UUID]) -> None:
    desejadas = list(dict.fromkeys(areas))
    atuais = {
        v.area_id: v for v in sessao.scalars(select(AtivoArea).where(AtivoArea.ativo_id == a.id))
    }
    for area_id, vinculo in atuais.items():
        if area_id not in desejadas:
            sessao.delete(vinculo)
    for i, area_id in enumerate(desejadas):
        if area_id in atuais:
            atuais[area_id].principal = i == 0
        else:
            sessao.add(AtivoArea(ativo_id=a.id, area_id=area_id, principal=i == 0))


def _trocar_filhos(sessao: Session, modelo, coluna, a: Ativo, desejados: set[str]) -> None:  # noqa: ANN001
    """Só o que mudou: apagar e regravar tudo encheria a trilha de ruído."""
    atuais = set(sessao.scalars(select(coluna).where(modelo.ativo_id == a.id)))
    if atuais - desejados:
        sessao.execute(
            delete(modelo).where(modelo.ativo_id == a.id, coluna.in_(atuais - desejados))
        )
    sessao.add_all(modelo(ativo_id=a.id, **{coluna.key: d}) for d in desejados - atuais)


def trocar_hospedagens(sessao: Session, a: Ativo, desejadas: set[str]) -> None:
    _trocar_filhos(sessao, AtivoHospedagem, AtivoHospedagem.hospedagem, a, desejadas)


def editar_funcoes(sessao: Session, id: UUID, dados: FuncoesEdicao, autor: UsuarioAtual) -> Ficha:
    a = para_editar(sessao, id, autor, dados.versao)
    desejadas = set(dados.funcoes)
    conhecidas = set(sessao.scalars(select(Funcao.id).where(Funcao.id.in_(desejadas))))
    if conhecidas != desejadas:
        raise RegraViolada("Escolha funções de negócio do Mapa de Capabilities.")
    antes = set(sessao.scalars(select(AtivoFuncao.funcao_id).where(AtivoFuncao.ativo_id == a.id)))
    if antes and antes != desejadas:
        quebrar_selo(sessao, a.id, ["Funções de negócio alteradas"], autor.id)
    _trocar_filhos(sessao, AtivoFuncao, AtivoFuncao.funcao_id, a, desejadas)
    # Sem a caixa "Confirmo as funções" (§6.1 do refinamento): quem salva confirma.
    a.funcoes_confirmadas = True
    carimbar(a)
    sessao.flush()
    reaplicar_derivados(sessao, a)
    return montar_ficha(sessao, a, autor)


def editar_hospedagem(
    sessao: Session, id: UUID, dados: HospedagemEdicao, autor: UsuarioAtual
) -> Ficha:
    a = para_editar(sessao, id, autor, dados.versao)
    desejadas = set(dados.hospedagens)
    # "A confirmar" é a ausência de resposta: não convive com uma resposta.
    if len(desejadas) > 1:
        desejadas.discard("confirmar")
    conhecidas = set(
        sessao.scalars(select(Hospedagem.codigo).where(Hospedagem.codigo.in_(desejadas)))
    )
    if conhecidas != desejadas:
        raise RegraViolada("Escolha onde ele roda entre as opções da lista.")
    antes = set(
        sessao.scalars(select(AtivoHospedagem.hospedagem).where(AtivoHospedagem.ativo_id == a.id))
    )
    if antes - {"confirmar"} and antes != desejadas:
        quebrar_selo(sessao, a.id, ["Onde roda alterado"], autor.id)
        quebrar_selo_dos_dependentes(sessao, a, autor.id)
    _trocar_filhos(sessao, AtivoHospedagem, AtivoHospedagem.hospedagem, a, desejadas)
    # Sem a caixa "Confirmo onde ele roda" (§6.1 do refinamento): quem salva confirma.
    a.hospedagem_confirmada = desejadas != {"confirmar"}
    # Salvar onde roda é confirmar ou corrigir a sugestão da varredura: ela deixa de ser sugestão.
    a.hospedagem_varredura_fonte = a.hospedagem_varredura_em = None
    carimbar(a)
    sessao.flush()
    reaplicar_derivados(sessao, a)
    return montar_ficha(sessao, a, autor)


def desativar(
    sessao: Session,
    id: UUID,
    versao: int,
    autor: UsuarioAtual,
    *,
    motivo: str | None = None,
    substituido_por: UUID | None = None,
) -> Ficha:
    """Nada se apaga: a situação muda e o histórico fica, com o motivo e o substituto."""
    a = buscar_ativo(sessao, id, trava=True)
    exigir_definir_responsaveis(autor, a.torre_id)
    if a.situacao == "desativado":
        raise Conflito("Este ativo já está descontinuado.")
    conferir_versao(a, versao)
    substituto = sessao.get(Ativo, substituido_por) if substituido_por else None
    if substituido_por and (
        substituto is None
        or substituto.id == a.id
        # A base em uso, a mesma que a tela oferece: "a confirmar" não garante uso.
        or substituto.situacao not in SITUACOES_DA_BASE
    ):
        raise RegraViolada("Escolha como substituto outro ativo, que esteja em uso.")
    motivo = (motivo or "").strip() or None
    marcar_autor_na_sessao(sessao, autor.id)
    a.situacao = "desativado"
    quebrar_selo(sessao, a.id, [MOTIVO_DA_QUEBRA["situacao"]], autor.id)
    quebrar_selo_dos_dependentes(sessao, a, autor.id)
    carimbar(a)
    sessao.add(
        AtivoEvento(
            ativo_id=a.id,
            tipo="desativado",
            texto=" ".join(
                [
                    f"Ativo descontinuado por {autor.nome}.",
                    *([f"Motivo: {motivo}."] if motivo else []),
                    *([f"Substituído por {substituto.nome}."] if substituto else []),
                ]
            ),
            dados={"motivo": motivo, "substituido_por": str(substituto.id) if substituto else None},
            por=autor.id,
        )
    )
    sessao.flush()
    return montar_ficha(sessao, a, autor)
