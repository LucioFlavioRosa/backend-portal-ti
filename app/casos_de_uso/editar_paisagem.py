"""Editar a Camada 1, as funções, a hospedagem, e desativar. A classificação não muda aqui."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.banco.autoria import marcar_autor_na_sessao
from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_ativos import (
    Ativo,
    AtivoFuncao,
    AtivoHospedagem,
)
from app.banco.tabelas_organizacao import N2, LiderDaTorre, Pessoa, Torre
from app.banco.tabelas_vocabulario import (
    Criticidade,
    Hospedagem,
    Natureza,
    SituacaoAtivo,
    ToleranciaParada,
)
from app.casos_de_uso import achar_ou_cadastrar_pessoa, edicao_de_ativo
from app.casos_de_uso.edicao_de_ativo import (
    anotar_desativacao,
    carimbar,
    conferir_versao,
    para_editar,
    quebrar_selo,
    quebrar_selo_dos_dependentes,
    tirar_nao_sei_dos_respondidos,
)
from app.casos_de_uso.elevar_profundidade import elevar_o_ativo
from app.casos_de_uso.ler_ficha import alvo_da_edicao, buscar_ativo, montar_ficha
from app.casos_de_uso.listar_owners import exigir_owner_escolhido
from app.casos_de_uso.responder_ficha import reaplicar_derivados
from app.dominio.dados_do_registro import conferir_nao_se_aplica, conferir_textos
from app.dominio.erros import Conflito, NaoAutorizado, RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.dominio.inventario import SITUACOES_DA_BASE
from app.dominio.limites_de_entrada import CMDB_MAXIMO, DESCRICAO_MAXIMA, exigir_ate
from app.dominio.links import e_link_http, link_com_credenciais
from app.dominio.nao_sei import codigo_do_campo, exige_funcao
from app.dominio.nome_do_ativo import DESCRICAO_MINIMA
from app.dominio.politica import e_superusuario, exigir_edicao_da_ficha
from app.dominio.tabela_de_rotulos import rotulos_por_codigo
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
SO_O_SUPERUSUARIO_CADASTRA_PESSOA = (
    "Esta pessoa ainda não está cadastrada, e só um superusuário cadastra pessoa nova. "
    "Escolha uma pessoa da lista ou peça o cadastro a um superusuário."
)
LINK_COM_CREDENCIAIS = (
    "O link não pode trazer usuário nem senha. Informe só o endereço do catálogo de serviços."
)
FORA_DO_CADASTRO = (
    "Escolha a pessoa na lista: o e-mail informado não é de ninguém do cadastro de pessoas "
    "nem de uma conta do portal. Quem não está na lista entra pelo diretório, com um "
    "superusuário."
)
LISTA_OU_NOME = "Informe o responsável pela lista ou pelo nome, não pelos dois."
SO_O_SUPERUSUARIO_TROCA_O_OWNER = (
    "Só um superusuário troca o Owner do ativo. Peça a um superusuário."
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
    "lider_da_torre_id",
    "owner_id",
    "bp_n2_id",
    "bp_nao_se_aplica",
    "responsavel_negocio_nao_se_aplica",
)
#: O responsável também pode vir por nome; o caso de uso o troca pelo id. O Owner, não: vem
#: só da lista de Owners.
RESPONSAVEL_INFORMADO = {
    "responsavel_tecnico_id": "responsavel_tecnico_informado",
    "responsavel_negocio_id": "responsavel_negocio_informado",
}
#: O campo que a recusa de pessoa aponta: o nome da API sem o `_id` (C.2).
CAMPO_DA_PESSOA = {
    "responsavel_tecnico_id": "responsavel_tecnico",
    "responsavel_negocio_id": "responsavel_negocio",
    "owner_id": "owner",
}
#: Texto livre do registro (protótipo HTML): vazio grava nulo.
TEXTOS_DO_REGISTRO = ("familia", "acesso_outro_canal", "tecnologias_texto")
CAMPOS_DE_CLASSIFICACAO = frozenset(
    {"natureza", "modelo_gestao", "profundidade", "pai_id", "triagem", "camada_arquitetura"}
)
MOTIVO_DA_QUEBRA = rotulos_por_codigo(
    """
descricao | Descrição alterada
situacao | Status alterado
cmdb_codigo | Código na CMDB alterado
acesso_suporte_url | Link para pedir acesso ou suporte alterado
criticidade | Criticidade alterada
tolerancia | Tolerância à parada alterada
torre_id | Torre alterada
n2_id | N2 da torre alterado
responsavel_tecnico_id | Responsável técnico alterado
responsavel_negocio_id | Responsável de negócio alterado
familia | Família do produto alterada
lider_da_torre_id | Líder da torre alterado
owner_id | Owner alterado
bp_n2_id | BP de negócio alterado
acesso_canal | Como pedir acesso ou suporte alterado
bp_nao_se_aplica | BP de negócio alterado
responsavel_negocio_nao_se_aplica | Responsável de negócio alterado
    """
)


def _nao_sei_respondidos(a: Ativo, enviados: set[str]) -> list[str]:
    """Lista os códigos "Não sei" dos campos enviados que ficaram com valor (marca, resposta)."""
    return [
        codigo for campo in enviados if (codigo := codigo_do_campo(campo)) and getattr(a, campo)
    ]


def _exigir_no_dicionario(sessao: Session, tabela, codigo: str | None, frase: str) -> None:  # noqa: ANN001
    if codigo is not None and sessao.get(tabela, codigo) is None:
        raise RegraViolada(frase)


def reaplicar_e_montar(sessao: Session, a: Ativo, autor: UsuarioAtual) -> Ficha:
    """Conclui a edição da paisagem (reaplicar derivados, propostas, montar a ficha)."""
    reaplicar_derivados(sessao, a)
    return montar_ficha(sessao, a, autor)


def _troca_o_owner(a: Ativo, dados: PaisagemEdicao) -> bool:
    return "owner_id" in dados.model_fields_set and dados.owner_id != a.owner_id


def exigir_quem_edita_a_paisagem(
    sessao: Session, a: Ativo, dados: PaisagemEdicao, autor: UsuarioAtual
) -> None:
    """Confere quem edita a paisagem (permissão, Owner do ativo, troca do Owner, superusuário).

    Raises:
        NaoAutorizado: sem a edição da ficha, ou troca do Owner por quem não é superusuário.
    """
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
    if _troca_o_owner(a, dados) and not e_superusuario(autor):
        raise NaoAutorizado(SO_O_SUPERUSUARIO_TROCA_O_OWNER)


def _conferir_o_owner(sessao: Session, a: Ativo, dados: PaisagemEdicao) -> None:
    # O Owner que não muda não se confere de novo: o ativo antigo pode ter um fora da lista.
    troca = _troca_o_owner(a, dados)
    exigir_owner_escolhido(
        sessao, dados.owner_id if troca else None, dados.owner_informado, nulo_vale=not troca
    )


def editar_paisagem[T](
    sessao: Session,
    id: UUID,
    dados: PaisagemEdicao,
    autor: UsuarioAtual,
    *,
    depois: Callable[[Session, Ativo, UsuarioAtual], T] = reaplicar_e_montar,
    conferir_quem_edita: Callable[
        [Session, Ativo, PaisagemEdicao, UsuarioAtual], None
    ] = exigir_quem_edita_a_paisagem,
) -> T:
    """Confere e grava os campos da paisagem do ativo (criticidade, N2, CMDB, responsáveis, link).

    Args:
        dados: só os campos enviados contam (`model_fields_set`); `versao` é a do ativo.
        depois: o passo final, com o ativo gravado. O padrão, `reaplicar_e_montar`, reaplica
            os derivados e devolve a ficha.
        conferir_quem_edita: a permissão, com a linha travada. O padrão exige a edição da
            ficha e o superusuário para trocar o Owner; o registro passa a de quem registra.
    Returns:
        O que `depois` devolve: a ficha, no padrão.
    Raises:
        Conflito: versão desatualizada.
        NaoAutorizado: sem permissão de editar a ficha, troca do Owner por quem não é
            superusuário, ou pessoa nova como responsável por quem não é superusuário.
        RegraViolada: campo desconhecido, valor fora do dicionário, Owner fora da lista ou
            informado por nome.
    """
    a = buscar_ativo(sessao, id, trava=True)
    conferir_quem_edita(sessao, a, dados, autor)
    extras = set(dados.model_extra or ())
    if extras & CAMPOS_DE_CLASSIFICACAO:
        raise RegraViolada("A classificação muda pela reclassificação.")
    if extras:
        raise RegraViolada(f"Campo desconhecido: {sorted(extras)[0]}.")
    conferir_versao(a, dados.versao)
    _conferir_o_owner(sessao, a, dados)

    fora = {"versao", "owner_informado", *RESPONSAVEL_INFORMADO.values()}
    enviados = dados.model_fields_set - fora
    # Responsável por nome: vira o id de quem já está no cadastro, ou fica para cadastrar.
    informados = {c for c, i in RESPONSAVEL_INFORMADO.items() if getattr(dados, i) is not None}
    dados, a_cadastrar = _responsaveis_informados(sessao, dados)
    enviados |= informados
    if a_cadastrar and not e_superusuario(autor):
        # O owner escolhe quem já existe; criar a pessoa (organização, global) não é dele.
        raise NaoAutorizado(
            SO_O_SUPERUSUARIO_CADASTRA_PESSOA, campo=CAMPO_DA_PESSOA[next(iter(a_cadastrar))]
        )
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
    _conferir_dados_do_registro(sessao, a, dados, enviados)
    marcar_autor_na_sessao(sessao, autor.id)
    antes = {c: getattr(a, c) for c in MOTIVO_DA_QUEBRA}

    # Sem autoflush: o banco recusa valor e marca juntos, e a marca só sai depois de o valor entrar.
    with sessao.no_autoflush:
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
        _aplicar_dados_do_registro(a, dados, enviados)
        tirar_nao_sei_dos_respondidos(a, _nao_sei_respondidos(a, enviados))
    elevar_o_ativo(sessao, a, autor.id)

    carimbar(a)
    sessao.flush()
    # Preencher o que estava vazio não derruba o selo; mudar um valor que existia, sim (§12.2).
    # A escolha e a marca "não se aplica" do mesmo campo dão um motivo só.
    motivos = list(
        dict.fromkeys(
            m for c, m in MOTIVO_DA_QUEBRA.items() if antes[c] and antes[c] != getattr(a, c)
        )
    )
    quebrar_selo(sessao, a.id, motivos, autor.id)
    if antes["situacao"] != a.situacao:
        quebrar_selo_dos_dependentes(sessao, a, autor.id)
    return depois(sessao, a, autor)


def achar_pessoa_informada(sessao: Session, informada: PessoaNova, campo: str) -> UUID | None:
    """Acha a pessoa informada pelo e-mail no cadastro ou numa conta do portal (lista, diretório).

    Nunca um nome digitado: a pessoa vem do cadastro de pessoas, ou de uma conta do portal,
    que o campo sugere. Achar não grava nada.

    Args:
        campo: o campo da API, para a recusa apontar.
    Returns:
        O id da pessoa já cadastrada; nulo quando o e-mail é de uma conta ainda sem pessoa.
    Raises:
        RegraViolada: sem e-mail, ou e-mail fora do cadastro e das contas.
    """
    # Responsável é uma pessoa com e-mail (refinamento de campos, PR 8): sem ele, ela não
    # recebe pendência nem aprova selo. Empresa e equipe vão para a o2 ou o fornecedor.
    if not (informada.email or "").strip():
        raise RegraViolada(RESPONSAVEL_SEM_EMAIL, campo=campo)
    pessoa_id = achar_ou_cadastrar_pessoa.achar(sessao, informada)
    if pessoa_id is None and not _e_de_uma_conta(sessao, informada.email):
        raise RegraViolada(FORA_DO_CADASTRO, campo=campo)
    return pessoa_id


def _e_de_uma_conta(sessao: Session, email: str) -> bool:
    consulta = select(Usuario.id).where(func.lower(Usuario.email) == email.strip().lower())
    return sessao.scalar(consulta.limit(1)) is not None


def conferir_pessoa_escolhida(
    sessao: Session, pessoa_id: UUID, campo: str, *, atual: UUID | None = None
) -> None:
    """Confere a pessoa escolhida da lista: cadastrada e com e-mail (responsável, Owner).

    Args:
        campo: o campo da API, para a recusa apontar.
        atual: quem já está no campo; reenviado igual, passa mesmo sem e-mail.
    Raises:
        RegraViolada: pessoa que não existe, ou sem e-mail.
    """
    escolhida = sessao.get(Pessoa, pessoa_id)
    if escolhida is None:
        raise RegraViolada("Escolha uma pessoa cadastrada.", campo=campo)
    if not escolhida.email and pessoa_id != atual:
        raise RegraViolada(RESPONSAVEL_SEM_EMAIL, campo=campo)


def conferir_bp(sessao: Session, bp_n2_id: str) -> None:
    """Confere o BP de negócio: um N2 do grupo dos Business Partners (BP, parceiro, negócio).

    Raises:
        RegraViolada: N2 que não existe ou fora do grupo dos Business Partners.
    """
    bp = sessao.get(N2, bp_n2_id)
    grupo = sessao.get(Torre, bp.torre_id) if bp else None
    if grupo is None or not grupo.business_partners:
        raise RegraViolada(
            "Escolha o BP de negócio entre os Business Partners cadastrados.", campo="bp"
        )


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
        campo = CAMPO_DA_PESSOA[campo_do_id]
        if campo_do_id in dados.model_fields_set:
            raise RegraViolada(LISTA_OU_NOME, campo=campo)
        pessoa_id = achar_pessoa_informada(sessao, informada, campo)
        if pessoa_id is None:
            a_cadastrar[campo_do_id] = informada
        else:
            achados[campo_do_id] = pessoa_id
    return dados.model_copy(update=achados), a_cadastrar


def _conferir_link(link: str, gravado: str | None) -> None:
    """Confere o link do catálogo de serviços (URL, suporte, acesso): https, tamanho, sem senha.

    Args:
        gravado: o link de hoje; reenviado igual, não é conferido e não trava os outros campos.
    """
    if link == gravado:
        return
    if not e_link_http(link):
        raise RegraViolada("Informe o link do catálogo de serviços, começando por https://.")
    if link_com_credenciais(link):
        raise RegraViolada(LINK_COM_CREDENCIAIS)


def _conferir_textos(a: Ativo, dados: PaisagemEdicao, enviados: set[str]) -> None:
    """Link, descrição e código na CMDB: formato e tamanho do valor novo."""
    link = (dados.acesso_suporte_url or "").strip()
    if "acesso_suporte_url" in enviados and link:
        _conferir_link(link, a.acesso_suporte_url)
    if "descricao" in enviados and len((dados.descricao or "").strip()) < DESCRICAO_MINIMA:
        raise RegraViolada("Descreva o que ele faz, com ao menos 5 caracteres.")
    # O limite vale para o valor novo: o que já está gravado não trava a edição (P78).
    if "descricao" in enviados and (dados.descricao or "").strip() != a.descricao:
        exigir_ate((dados.descricao or "").strip(), DESCRICAO_MAXIMA, "O que ele faz")
    if "cmdb_codigo" in enviados and dados.cmdb_codigo != a.cmdb_codigo:
        exigir_ate(dados.cmdb_codigo, CMDB_MAXIMO, "O código na CMDB")


def _conferir_valores(sessao: Session, a: Ativo, dados: PaisagemEdicao, enviados: set[str]) -> None:
    _conferir_textos(a, dados, enviados)
    if "situacao" in enviados:
        if dados.situacao == "desativado":
            raise RegraViolada("Use a desativação para descontinuar um ativo.")
        if dados.situacao is None or sessao.get(SituacaoAtivo, dados.situacao) is None:
            raise RegraViolada("Escolha um status da lista.")
    _exigir_no_dicionario(
        sessao, Criticidade, dados.criticidade, "Escolha uma criticidade da lista."
    )
    _exigir_no_dicionario(
        sessao, ToleranciaParada, dados.tolerancia, "Escolha uma tolerância da lista."
    )

    _exigir_no_dicionario(sessao, Torre, dados.torre_id, "Escolha uma torre cadastrada.")
    for campo in ("responsavel_tecnico_id", "responsavel_negocio_id", "owner_id"):
        pessoa_id = getattr(dados, campo)
        if pessoa_id is None or campo not in enviados:
            continue
        conferir_pessoa_escolhida(
            sessao, pessoa_id, CAMPO_DA_PESSOA[campo], atual=getattr(a, campo)
        )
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
    # Mudou de torre sem dizer o N2 ou o líder: o antigo não pertence mais a ela.
    if "torre_id" in enviados and "n2_id" not in enviados and a.n2_id is not None:
        n2 = sessao.get(N2, a.n2_id)
        if n2 is not None and n2.torre_id != a.torre_id:
            a.n2_id = None
    if "torre_id" in enviados and "lider_da_torre_id" not in enviados and a.lider_da_torre_id:
        lider = sessao.get(LiderDaTorre, a.lider_da_torre_id)
        if lider is not None and lider.torre_id != a.torre_id:
            a.lider_da_torre_id = None


def _conferir_dados_do_registro(
    sessao: Session, a: Ativo, dados: PaisagemEdicao, enviados: set[str]
) -> None:
    """Confere os dados que o modal de registro pergunta (família, líder, BP, canal de acesso).

    Raises:
        RegraViolada: valor fora da lista ou da torre, ou escolha junto com "não se aplica".
    """
    conferir_textos(**{c: getattr(dados, c) for c in (*TEXTOS_DO_REGISTRO, "acesso_canal")})
    _exigir_no_dicionario(
        sessao, Natureza, dados.natureza_declarada, "Escolha o tipo entre as opções da lista."
    )
    torre = dados.torre_id if "torre_id" in enviados else a.torre_id
    if dados.lider_da_torre_id is not None:
        lider = sessao.get(LiderDaTorre, dados.lider_da_torre_id)
        if lider is None or lider.torre_id != torre or not lider.ativo:
            raise RegraViolada("Escolha um líder da torre deste ativo.")
    if dados.bp_n2_id is not None:
        conferir_bp(sessao, dados.bp_n2_id)
    for escolha, marca, frase in _ESCOLHA_OU_NAO_SE_APLICA:
        if escolha in enviados and marca in enviados:
            try:
                conferir_nao_se_aplica(getattr(dados, escolha), getattr(dados, marca), frase)
            except RegraViolada as erro:
                raise RegraViolada(str(erro), campo=codigo_do_campo(marca)) from erro


#: A escolha e a marca "não se aplica" que a exclui. Enviar uma limpa a outra; as duas juntas,
#: no mesmo pedido, são recusadas.
_ESCOLHA_OU_NAO_SE_APLICA = (
    (
        "bp_n2_id",
        "bp_nao_se_aplica",
        "Escolha o BP de negócio ou marque que não se aplica, não os dois.",
    ),
    (
        "responsavel_negocio_id",
        "responsavel_negocio_nao_se_aplica",
        "Escolha o responsável de negócio ou marque que não se aplica, não os dois.",
    ),
)


def _aplicar_dados_do_registro(a: Ativo, dados: PaisagemEdicao, enviados: set[str]) -> None:
    for campo in TEXTOS_DO_REGISTRO:
        if campo in enviados:
            setattr(a, campo, (getattr(dados, campo) or "").strip() or None)
    for campo in ("natureza_declarada", "acesso_canal"):
        if campo in enviados:
            setattr(a, campo, getattr(dados, campo))
    for escolha, marca, _ in _ESCOLHA_OU_NAO_SE_APLICA:
        if escolha in enviados and getattr(a, escolha) is not None:
            setattr(a, marca, False)
        if marca in enviados and getattr(a, marca):
            setattr(a, escolha, None)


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


def _editar_e_montar[D: (FuncoesEdicao, HospedagemEdicao)](
    sessao: Session,
    id: UUID,
    dados: D,
    autor: UsuarioAtual,
    trocar: Callable[[Session, Ativo, D, UsuarioAtual], None],
) -> Ficha:
    """Trava o ativo, confere a versão, aplica `trocar` e devolve a ficha (editar, gravar)."""
    a = para_editar(sessao, id, autor, dados.versao)
    trocar(sessao, a, dados, autor)
    return reaplicar_e_montar(sessao, a, autor)


def editar_funcoes(sessao: Session, id: UUID, dados: FuncoesEdicao, autor: UsuarioAtual) -> Ficha:
    return _editar_e_montar(sessao, id, dados, autor, trocar_funcoes)


def trocar_funcoes(sessao: Session, a: Ativo, dados: FuncoesEdicao, autor: UsuarioAtual) -> None:
    """Troca as funções de negócio do ativo já travado (capability, Para que serve, "Não sei")."""
    desejadas = set(dados.funcoes)
    edicao_de_ativo.conferir_funcoes(
        sessao, desejadas, exige_uma=exige_funcao(a.natureza, a.campos_nao_sei or ())
    )
    antes = set(sessao.scalars(select(AtivoFuncao.funcao_id).where(AtivoFuncao.ativo_id == a.id)))
    if antes and antes != desejadas:
        quebrar_selo(sessao, a.id, ["Funções de negócio alteradas"], autor.id)
    _trocar_filhos(sessao, AtivoFuncao, AtivoFuncao.funcao_id, a, desejadas)
    if desejadas:
        tirar_nao_sei_dos_respondidos(a, ["funcoes"])
    # Sem a caixa "Confirmo as funções" (§6.1 do refinamento): quem salva confirma.
    a.funcoes_confirmadas = True
    carimbar(a)
    sessao.flush()


def editar_hospedagem(
    sessao: Session, id: UUID, dados: HospedagemEdicao, autor: UsuarioAtual
) -> Ficha:
    return _editar_e_montar(sessao, id, dados, autor, trocar_hospedagem)



def trocar_hospedagem(
    sessao: Session, a: Ativo, dados: HospedagemEdicao, autor: UsuarioAtual
) -> None:
    """Troca onde o ativo já travado roda (hospedagem, Azure, data center, "Sem resposta")."""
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
    if a.hospedagem_confirmada:
        tirar_nao_sei_dos_respondidos(a, ["onde_roda"])
    # Salvar onde roda é confirmar ou corrigir a sugestão da varredura: ela deixa de ser sugestão.
    a.hospedagem_varredura_fonte = a.hospedagem_varredura_em = None
    carimbar(a)
    sessao.flush()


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
    exigir_edicao_da_ficha(autor, alvo_da_edicao(sessao, a))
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
    anotar_desativacao(sessao, a, autor, motivo=motivo, substituto=substituto)
    sessao.flush()
    return montar_ficha(sessao, a, autor)
