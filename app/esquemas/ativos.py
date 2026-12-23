"""Entrada e saída do registro e da ficha."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
)

from app.dominio.uso import SituacaoDoUso
from app.esquemas.catalogo import ExcecaoSemLigacao, SuporteDoAtivo, TecnologiaDaFicha
from app.esquemas.classificacao import PedidoDeReclassificacaoSaida
from app.esquemas.detalhes_da_varredura import DetalhesNaFicha
from app.esquemas.identificadores import IdentificadorSaida, SugestaoDeIdentificadorSaida
from app.esquemas.organizacao import PessoaNova
from app.esquemas.qualidade import DivergenciaSaida, SeloSaida
from app.esquemas.uso import LoginSaida, Uso90DiasSaida, UsoSaida
from app.esquemas.varredura import AConfirmarSaida, VarreduraSaida


class IdentificacaoEntrada(BaseModel):
    nome: str
    descricao: str = ""
    instancia_propria: bool = False


class DuplicadoParecido(BaseModel):
    id: UUID
    nome: str
    torre: str | None


class CitadoForaDoInventario(BaseModel):
    """Descreve um sistema fora do inventário já citado (aviso, não registrado, externo)."""

    #: A grafia mais citada do sistema, como na tela "Ligações sem cadastro".
    nome: str
    #: Quantos ativos distintos já o citam.
    n_ativos: int


class AvisosDaIdentificacao(BaseModel):
    duplicado_parecido: list[DuplicadoParecido]
    parece_tecnologia: list[str]
    #: CA-427: sistemas fora do inventário com o nome igual ou parecido; o igual primeiro.
    citado_sem_cadastro: list[CitadoForaDoInventario]


class AtivoExistente(BaseModel):
    """Diz qual ativo já tem o nome pedido (duplicado, nome repetido, ficha existente)."""

    id: UUID
    nome: str


class LimitesDoArquivo(BaseModel):
    """Diz o tamanho máximo do arquivo enviado (limite, teto do upload, evidência, planilha)."""

    tamanho_maximo_da_evidencia: int = Field(
        description="Em bytes: o arquivo da documentação e as outras evidências."
    )
    tamanho_maximo_da_planilha: int = Field(
        description="Em bytes: a evidência que é planilha (.xlsx, .xls, .csv)."
    )


class IdentificacaoSaida(BaseModel):
    ok: bool
    bloqueio: str | None = None
    avisos: AvisosDaIdentificacao


class FunilEntrada(BaseModel):
    respostas_do_registro: dict[str, str | None]
    antes: dict[str, str | None] | None = None
    ultima: str | None = None


class DescartadasSaida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pergunta: str
    valor: str
    naturezas: list[str]


class FunilSaida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    possiveis: list[str]
    total: int
    natureza: str | None
    porque: str | None
    falta: str | None
    confirmar: str | None
    #: Todas as respostas "não sei", na ordem da tela.
    desconhecidas: list[str]
    descartadas_pela_ultima: DescartadasSaida | None
    pede_produto_digital: bool


class ProfundidadeEntrada(BaseModel):
    triagem: list[str]
    #: O contexto do registro, para a prévia contar o que este ativo vai ter (§5 do refinamento).
    respostas_do_registro: dict[str, str | None] | None = None
    modelo_gestao: str | None = None
    hospedagens: list[str] = Field(default_factory=list, max_length=10)
    ferramenta_id: UUID | None = None
    produto: dict[str, str] = {}


class PerguntasPrevistas(BaseModel):
    camada_1: int
    intermediaria: int
    profunda: int


class ProfundidadeSaida(BaseModel):
    profundidade: str
    perguntas_previstas: PerguntasPrevistas
    tempo_estimado: str | None
    meses_do_selo: int
    #: Campos da Camada 1 que contam e perguntas obrigatórias, no contexto mandado.
    campos_da_camada_1: int
    perguntas_obrigatorias: int


#: P82 (provisório): o registro e a resposta ignoram campo desconhecido; a paisagem recusa.
CAMPO_DESCONHECIDO_NO_REGISTRO_E_NA_RESPOSTA: Literal["ignore", "forbid"] = "ignore"


def _sem_espaco_ou_nulo(valor: str | None) -> str | None:
    return (valor or "").strip() or None


#: Que dados passam por uma ligação: texto livre, aparado; vazio grava nulo.
DadosDaLigacao = Annotated[
    str | None, Field(max_length=1000), AfterValidator(_sem_espaco_ou_nulo)
]


def _opcional(descricao: str) -> Any:  # noqa: ANN401
    """Campo opcional, nulo quando ausente, com a descrição que o OpenAPI mostra ao front."""
    return Field(default=None, description=descricao)


#: Qual tipo vale quando o das respostas diverge do informado (escolha do tipo, divergência).
NaturezaQueVale = Literal["respostas", "informado"]


class NaturezaRotulada(BaseModel):
    """Um tipo (natureza) com o código e o nome que a tela mostra."""

    codigo: str
    rotulo: str


class NaturezaAEscolher(BaseModel):
    """O tipo das respostas e o informado, quando diferem (pergunta "qual vale?", escolha)."""

    pelas_respostas: NaturezaRotulada = Field(description="O tipo que a régua de respostas dá.")
    informado: NaturezaRotulada = Field(
        description="O tipo declarado (registro novo) ou o que a ficha tem (edição)."
    )


class RespostaDoRegistro(BaseModel):
    """Uma resposta das camadas 2 a 5 dada no registro (pergunta da ficha, não sei, complemento)."""

    pergunta_id: str = Field(description="O id da pergunta do catálogo (`GET /api/perguntas`).")
    valor: str | None = _opcional("Uma das opções da pergunta, ou o texto, o mês ou o número.")
    nao_sei: bool = Field(default=False, description="A pessoa respondeu que não sabe.")
    complemento: str | None = _opcional("O complemento, só nas perguntas que têm um.")


class LigacaoDoRegistro(BaseModel):
    """Uma integração de dados do ativo que está sendo registrado (ligação, fluxo, interface)."""

    sentido: str | None = _opcional("`recebe` ou `envia`, do ponto de vista do ativo registrado.")
    destino_id: UUID | None = _opcional("O outro ativo, quando ele está no inventário.")
    destino_externo: str | None = _opcional(
        "O nome do outro sistema, quando ele não está no inventário."
    )
    meio: str | None = _opcional("Como integra (API, arquivo, banco…).")
    frequencia: str | None = _opcional("Com que frequência os dados passam.")
    fluxo: str | None = _opcional(
        "`negocio`, `identidade`, `logs` ou `arquivos`. Omitido, a edição mantém o gravado e a "
        "ligação nova fica `negocio`."
    )
    mantido_por: str | None = _opcional("Quem mantém a integração.")
    situacao: str = Field(default="ativa", description="`ativa` ou `planejada`.")
    observacao: str | None = _opcional("O que mais valer anotar sobre a integração.")
    dados: DadosDaLigacao = Field(default=None, description="Que dados passam pela integração.")


class RegistroDeAtivo(BaseModel):
    """O que o assistente manda. A natureza não vem daqui: o servidor recalcula."""

    model_config = ConfigDict(extra=CAMPO_DESCONHECIDO_NO_REGISTRO_E_NA_RESPOSTA)

    nome: str
    descricao: str
    instancia_propria: bool = False
    respostas_do_registro: dict[str, str | None]
    #: Obrigatório, menos no componente técnico, que é sempre da TI (o caso de uso confere).
    modelo_gestao: str | None = None
    produto: dict[str, str] = {}
    triagem: list[str]
    #: Só `em-uso` (daily de 19/11/2026); opcional, para não quebrar quem ainda manda o campo.
    #: Aceita nulo para que ele caia na mensagem do caso de uso, não na genérica do schema.
    situacao: str | None = "em-uso"
    #: A plataforma em que roda: automação, dados e low-code.
    ferramenta_id: UUID | None = None
    #: Só no componente: cada sistema escolhido depende dele.
    sistemas_que_usam: list[UUID] = Field(default_factory=list, max_length=50)
    torre_id: str | None = None
    #: Opcional: as funções de negócio (caixas do Mapa de Capabilities).
    #: Escolhidas aqui, nascem confirmadas.
    funcoes: list[str] = Field(default_factory=list, max_length=200)
    #: Opcional: onde ele roda. Respondido aqui, nasce confirmado; vazio fica a proposta.
    hospedagens: list[str] = Field(default_factory=list, max_length=10)
    # Blocos do registro em fluxo único: ausentes, o resultado é o do registro sem eles (CA-203).
    n2_id: str | None = _opcional("O N2 da torre escolhida.")
    criticidade: str | None = _opcional("A criticidade, do dicionário `criticidades`.")
    tolerancia: str | None = _opcional("A tolerância à parada, do dicionário `tolerancias`.")
    cmdb_codigo: str | None = _opcional("O código do ativo na CMDB.")
    acesso_suporte_url: str | None = _opcional(
        "O link para pedir acesso ou suporte: http(s), sem usuário nem senha."
    )
    responsavel_negocio_id: UUID | None = _opcional(
        "O responsável de negócio, entre as pessoas cadastradas."
    )
    responsavel_negocio_informado: PessoaNova | None = _opcional(
        "O responsável de negócio digitado: nome e e-mail opcional; entra no cadastro de pessoas."
    )
    respostas_da_ficha: list[RespostaDoRegistro] = Field(
        default_factory=list, description="As respostas das camadas 2 a 5, uma por pergunta."
    )
    ligacoes: list[LigacaoDoRegistro] = Field(
        default_factory=list, description="As integrações de dados do ativo registrado."
    )
    sem_dados: bool = Field(
        default=False, description="Não troca dados com outros sistemas; exclui `ligacoes`."
    )
    # O que o modal pergunta além da classificação. O registro novo exige família,
    # fornecedor, torre, líder (se a torre tem), N2 (se a torre tem), owner, BP ou "não se
    # aplica", responsável de negócio ou "não se aplica", canal de acesso e onde roda.
    familia: str | None = _opcional("A família do produto (ex.: SAP S/4 HANA).")
    natureza_declarada: str | None = _opcional("O tipo que quem registra declara, do dicionário.")
    lider_da_torre_id: UUID | None = _opcional("O líder da torre, entre os cadastrados nela.")
    owner_id: UUID | None = _opcional("O owner (do registro), entre as pessoas cadastradas.")
    owner_informado: PessoaNova | None = _opcional("O owner por nome e e-mail.")
    responsavel_tecnico_id: UUID | None = _opcional(
        "O responsável técnico; ausente, é quem registra. Outra pessoa tira de quem registra "
        "a edição da ficha."
    )
    responsavel_tecnico_informado: PessoaNova | None = _opcional(
        "O responsável técnico digitado: nome e e-mail opcional; entra no cadastro de pessoas."
    )
    bp_n2_id: str | None = _opcional(
        "O BP de negócio: um item da torre dos BPs, em ativo de qualquer torre."
    )
    bp_nao_se_aplica: bool = Field(default=False, description="O BP de negócio não se aplica.")
    responsavel_negocio_nao_se_aplica: bool = Field(
        default=False, description="O responsável de negócio não se aplica."
    )
    acesso_canal: str | None = _opcional("Como pedir acesso ou suporte: `servicenow` ou `outros`.")
    acesso_outro_canal: str | None = _opcional("O canal, quando não é o ServiceNow.")
    tecnologias_texto: str | None = _opcional("As tecnologias de base, em texto livre.")
    documentacao_link: str | None = _opcional(
        'O link da documentação, só com a i10 = "Sim": grava a versão 1. O arquivo sobe '
        "depois, por `POST /api/ativos/{id}/documentacao/arquivo`."
    )
    natureza_que_vale: NaturezaQueVale | None = _opcional(
        "Com o tipo das respostas diferente de `natureza_declarada`: `respostas` grava a "
        "classificação das respostas; `informado`, o tipo declarado. Sem divergência, é ignorado."
    )
    campos_nao_sei: list[str] = Field(
        default_factory=list,
        max_length=20,
        description=(
            'Os campos em que a pessoa respondeu "Não sei", sem valor junto: `familia`, '
            "`natureza_declarada`, `fornecedor`, `torre`, `lider_da_torre`, `n2`, "
            "`responsavel_tecnico`, `bp`, `responsavel_negocio`, `criticidade`, `tolerancia`, "
            "`funcoes`, `empresa_terceira`, `acesso_canal` e `onde_roda`. A gestão em "
            '"Não sei" vai em `modelo_gestao = "ns"` e manda o ativo à fila.'
        ),
    )


class FaltaSaida(BaseModel):
    """Um dado obrigatório que falta no registro (falta, pendência do envio, Revisão)."""

    campo: str = Field(description="O campo da API, que a tela liga ao passo e ao rótulo.")
    detalhe: str = Field(description="A frase para a pessoa, que diz o que fazer.")


class FaltasDoRegistro(BaseModel):
    """Lista o que falta para enviar o registro (pré-checagem, Revisão, faltas, obrigatórios)."""

    faltas: list[FaltaSaida] = Field(
        description=(
            "Todas as faltas, na ordem do modal; vazia quando nada falta. No registro novo elas "
            "travam o envio; na edição, só a que a edição cria trava."
        )
    )
    avisos: list[FaltaSaida] = Field(
        default_factory=list,
        description=(
            "Pendências que não travam o envio. Hoje, `owner`: o Owner sem e-mail nem conta "
            "ligada, que só o superusuário edita."
        ),
    )
    natureza_a_escolher: NaturezaAEscolher | None = Field(
        default=None,
        description=(
            "O tipo das respostas diverge do informado: o envio pede `natureza_que_vale`. Nulo sem "
            "divergência."
        ),
    )


class DivergenciasDoRegistroEntrada(BaseModel):
    """O que o registro já respondeu e as divergências conferem antes do envio (prévia, revisão).

    Os campos têm o nome e o formato dos de `RegistroDeAtivo`: a tela manda o recorte do mesmo
    corpo que vai enviar.
    """

    triagem: list[str | None] = Field(
        max_length=4, description="As 4 respostas da triagem; nula é a ainda sem resposta."
    )
    criticidade: str | None = _opcional("A criticidade, do dicionário `criticidades`.")
    tolerancia: str | None = _opcional("A tolerância à parada, do dicionário `tolerancias`.")
    modelo_gestao: str | None = _opcional("O modelo de gestão, como vai no registro.")
    hospedagens: list[str] = Field(default_factory=list, max_length=10)
    respostas_da_ficha: list[RespostaDoRegistro] = Field(
        default_factory=list, description="Só a o2 (quem sustenta) conta aqui."
    )
    ligacoes: list[LigacaoDoRegistro] = Field(
        default_factory=list, description="Contam os sistemas distintos que trocam dados."
    )
    sem_dados: bool = Field(default=False, description="Não troca dados; exclui `ligacoes`.")


class ClassificacaoEntrada(BaseModel):
    """O que concluir e reclassificar recebem (natureza escolhida, tipo, régua, triagem).

    Pela natureza: `natureza`, e `principal_id` quando ela roda dentro de outro sistema; a régua,
    a triagem e o produto gravados ficam. Pela régua: `respostas_do_registro`, `produto` e
    `triagem`, e quem classifica é o servidor. As duas juntas são recusadas.
    """

    natureza: str | None = Field(
        default=None,
        description=(
            "A natureza escolhida, do dicionário `naturezas`. Com ela, a régua, a triagem e o "
            "produto não vão no corpo."
        ),
    )
    principal_id: UUID | None = Field(
        default=None,
        description=(
            "O sistema principal do módulo ou da extensão. Omitido, fica o que o ativo já tem."
        ),
    )
    respostas_do_registro: dict[str, str | None] | None = None
    modelo_gestao: str | None = Field(
        default=None, description="O modelo de gestão. Omitido com `natureza`, fica o gravado."
    )
    produto: dict[str, str] = Field(default_factory=dict)
    triagem: list[str] | None = None
    #: Só ao concluir um componente: cada sistema escolhido passa a depender dele.
    sistemas_que_usam: list[UUID] = Field(default_factory=list, max_length=50)


class PedidoEntrada(ClassificacaoEntrada):
    """A reclassificação, que vale na hora (reclassificar, mudar classificação).

    `justificativa` é opcional: escrita, vai para o histórico do ativo.
    """

    justificativa: str = ""


class PaisagemEdicao(BaseModel):
    """O que não está aqui fica em `model_extra`: quem recusa, com a frase, é o caso de uso."""

    model_config = ConfigDict(extra="allow")

    versao: int
    descricao: str | None = None
    situacao: str | None = None
    cmdb_codigo: str | None = None
    acesso_suporte_url: str | None = None
    criticidade: str | None = None
    tolerancia: str | None = None
    torre_id: str | None = None
    n2_id: str | None = None
    responsavel_tecnico_id: UUID | None = None
    responsavel_negocio_id: UUID | None = None
    #: Em vez do id: nome (e e-mail, se veio de uma conta). O servidor acha ou cadastra.
    responsavel_tecnico_informado: PessoaNova | None = None
    responsavel_negocio_informado: PessoaNova | None = None
    # O que o modal de registro pergunta além da classificação.
    familia: str | None = None
    natureza_declarada: str | None = None
    lider_da_torre_id: UUID | None = None
    owner_id: UUID | None = None
    owner_informado: PessoaNova | None = None
    bp_n2_id: str | None = None
    bp_nao_se_aplica: bool = False
    responsavel_negocio_nao_se_aplica: bool = False
    acesso_canal: str | None = None
    acesso_outro_canal: str | None = None
    tecnologias_texto: str | None = None


class FuncoesEdicao(BaseModel):
    versao: int
    funcoes: list[str]
    funcoes_confirmadas: bool


class HospedagemEdicao(BaseModel):
    versao: int
    hospedagens: Annotated[list[str], Field(min_length=1)]
    hospedagem_confirmada: bool


class RegistroEdicao(PaisagemEdicao):
    """O registro de um ativo que já existe, no corpo do modal em modo edição (PUT, pré-checagem).

    Os campos de `PaisagemEdicao` valem como lá. O nome e os derivados da classificação ficam de
    fora: caem em `model_extra` e o caso de uso os recusa com a frase deles. Só os campos
    enviados contam; um campo marcado em `campos_nao_sei` perde o valor que tinha.
    """

    respostas_do_registro: dict[str, str | None] | None = _opcional(
        "A régua inteira (`campo`, `dentro`, `pai`, `quemDentro`, `uso`, `quem`), sem o "
        "fornecedor: substitui a gravada e a classificação é recalculada."
    )
    produto: dict[str, str] | None = _opcional('Se é gerido como produto digital: `{"produto"}`.')
    modelo_gestao: str | None = _opcional('O modelo de gestão; `ns` ("Não sei") deixa na fila.')
    triagem: list[str] | None = _opcional("As 4 respostas da triagem.")
    natureza_que_vale: NaturezaQueVale | None = _opcional(
        "Com o tipo das respostas diferente do informado (o do campo `natureza_declarada`, "
        "quando ele difere do atual, ou o da ficha): `respostas` grava a classificação das "
        "respostas; `informado` grava o informado. Sem divergência, é ignorado."
    )
    fornecedor: str | None = Field(default=None, max_length=200)
    funcoes: list[str] = Field(default_factory=list, max_length=200)
    hospedagens: list[str] = Field(default_factory=list, max_length=10)
    respostas_da_ficha: list[RespostaDoRegistro] = Field(default_factory=list)
    ligacoes: list[LigacaoDoRegistro] = Field(default_factory=list)
    sem_dados: bool = False
    campos_nao_sei: list[str] = Field(default_factory=list, max_length=20)


class VersaoEntrada(BaseModel):
    versao: int


class DesativacaoEntrada(VersaoEntrada):
    """Os dois opcionais (refinamento de campos, PR 8): vão para o histórico."""

    motivo: str | None = Field(default=None, max_length=1000)
    substituido_por: UUID | None = None


class AtivoResumo(BaseModel):
    id: UUID
    nome: str
    natureza: str | None
    torre_id: str | None
    situacao: str
    camada_arquitetura: str | None


class ClassificacaoSaida(BaseModel):
    natureza: str | None
    natureza_confirmada: bool
    pai_id: UUID | None
    parte_de_id: UUID | None
    subtipo_extensao: str | None
    produto_digital: bool
    modelo_gestao: str | None
    gestao_confirmada: bool
    profundidade: str | None
    origem: str | None
    respostas_do_registro: dict
    pai_nome: str | None = None


class TriagemSaida(BaseModel):
    respostas: list[str]
    origens: list[str]
    profundidade: str
    respondida_em: datetime


class PaisagemSaida(BaseModel):
    descricao: str
    situacao: str
    torre_id: str | None
    n2_id: str | None
    responsavel_tecnico_id: UUID | None
    responsavel_negocio_id: UUID | None
    responsavel_tecnico_nome: str | None = None
    responsavel_negocio_nome: str | None = None
    #: Os campos de pessoa cujo nome parece juntar mais de uma pessoa (`responsavel_tecnico`,
    #: `responsavel_negocio`, `owner`): a ficha avisa, sem bloquear (C.3).
    parece_varias_pessoas: list[str] = []
    ferramenta_da_automacao: str | None = None
    #: É uma resposta (`a3`), com a versão dela: grava em `PUT .../respostas/a3`.
    ferramenta_da_automacao_versao: int = 0
    opcoes_da_ferramenta: list[str] = []
    cmdb_codigo: str | None
    acesso_suporte_url: str | None = None
    criticidade: str | None
    criticidade_origem: str | None
    tolerancia: str | None
    tolerancia_origem: str | None
    hospedagens: list[str]
    hospedagem_confirmada: bool
    #: Onde roda sugerido pela varredura, ainda não confirmado (V2).
    hospedagem_varredura: VarreduraSaida | None = None
    funcoes: list[str]
    funcoes_confirmadas: bool
    #: Quando foi descontinuado; nulo em ativo em uso.
    descontinuado_em: datetime | None = None
    familia: str | None = None
    #: O tipo que quem registrou disse; a natureza calculada é a da classificação.
    natureza_declarada: str | None = None
    lider_da_torre_id: UUID | None = None
    lider_da_torre_nome: str | None = None
    owner_id: UUID | None = None
    owner_nome: str | None = None
    #: O BP de negócio: um item da torre dos BPs (opcional em toda torre).
    bp_n2_id: str | None = None
    bp_nome: str | None = None
    bp_nao_se_aplica: bool = False
    responsavel_negocio_nao_se_aplica: bool = False
    #: `servicenow` ou `outros`; nulo quando ainda não foi dito.
    acesso_canal: str | None = None
    acesso_outro_canal: str | None = None
    #: Tecnologias de base em texto livre, fora do Catálogo.
    tecnologias_texto: str | None = None


class CampoDaCamada1(BaseModel):
    chave: str
    nome: str
    situacao: str
    quem_responde: str


class EvidenciaSaida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    pergunta_id: str
    nome: str
    tamanho: int
    tipo_mime: str
    enviada_em: datetime


class VersaoDaDocumentacao(BaseModel):
    """Descreve uma versão da documentação na ficha (link, arquivo, manual, versão anterior)."""

    numero: int = Field(description="1, 2, 3... por ativo; a de número mais alto é a atual.")
    tipo: Literal["link", "arquivo"]
    url: str | None = Field(default=None, description="Só no `link`.")
    evidencia_id: UUID | None = Field(
        default=None,
        description="Só no `arquivo`: baixa por `GET /api/ativos/{id}/evidencias/{evidencia_id}`.",
    )
    nome: str | None = Field(default=None, description="Só no `arquivo`: o nome do arquivo.")
    enviada_por: str | None = Field(description="O nome de quem enviou; nulo se não se sabe.")
    enviada_em: datetime


class DocumentacaoDoAtivo(BaseModel):
    """Mostra a documentação do ativo, atual e anteriores (i10, manual, versões, histórico).

    As anteriores vêm da mais nova à mais velha.
    """

    atual: VersaoDaDocumentacao | None = Field(description="Nula enquanto não há versão.")
    anteriores: list[VersaoDaDocumentacao]


class DocumentacaoLinkEntrada(BaseModel):
    """Pede uma versão nova da documentação por link (atualizar documentação, URL, wiki)."""

    url: str = Field(description="http(s), até 2048 caracteres, sem usuário nem senha.")
    versao_atual: int = Field(
        ge=0, description="O número da versão atual que a tela mostra; 0 sem nenhuma."
    )


class RespostaEdicao(BaseModel):
    """`versao` é a da resposta; 0 quando ela ainda não existe."""

    model_config = ConfigDict(extra=CAMPO_DESCONHECIDO_NO_REGISTRO_E_NA_RESPOSTA)

    valor: str | None = None
    nao_sei: bool = False
    versao: int
    #: Só nas perguntas Sim/Não que têm complemento (ex.: "Qual?"), e só com "Sim".
    complemento: str | None = None


class PerguntaDaFicha(BaseModel):
    id: str
    texto: str
    nivel: str
    tipo_resposta: str
    tipo_dependencia: str | None
    opcoes: list[str] | None
    dica: str | None
    exemplo: str | None
    obrigatoria: bool
    opcional: bool
    motivo_da_dispensa: str | None
    resposta: str | None = None
    origem: str | None = None
    derivada_de: str | None = None
    nao_sei: bool = False
    versao: int = 0
    evidencias: list[EvidenciaSaida] = []
    complemento: str | None = None
    rotulo_do_complemento: str | None = None
    aceita_evidencia: bool = False
    #: Só na i10: as versões da documentação, mostradas com qualquer resposta.
    documentacao: DocumentacaoDoAtivo | None = None
    #: Só os papéis de `restrita_a` a recebem; ela não conta na completude.
    restrita: bool = False
    #: A resposta mostrada é a do sistema principal ou da plataforma. Só para leitura, salvo
    #: com `herda_se_vazia`.
    herdada_de_id: UUID | None = None
    herdada_de_nome: str | None = None
    #: Módulo e extensão: a resposta própria vale; em branco, mostra a do pai (24/11/2026).
    herda_se_vazia: bool = False
    #: Com `origem = varredura`: a fonte, a data e a evidência da sugestão a confirmar.
    varredura: VarreduraSaida | None = None


class CamadaDaFichaSaida(BaseModel):
    numero: int
    secao: str
    titulo: str
    quem_responde: str
    por_que: str
    perguntas: list[PerguntaDaFicha]


class Pendencia(BaseModel):
    tipo: str
    chave: str
    texto: str
    #: O campo da API que a tela abre para resolver a pendência (o de `POST /registro/faltas`).
    campo: str | None = None


class LigacaoSaida(BaseModel):
    id: UUID
    tipo: str
    origem_id: UUID
    origem_nome: str
    destino_id: UUID | None
    destino_nome: str | None
    destino_externo: str | None
    sentido_externo: str | None
    grau: str | None
    fluxo: str | None
    meio: str | None
    frequencia: str | None
    mantido_por: str | None
    situacao: str
    observacao: str | None
    #: Que dados passam pela ligação.
    dados: str | None = None
    fonte: str
    declarada_no_ativo: UUID
    declarada_nome: str
    #: Só a ligação declarada nesta ficha se edita aqui; a outra se edita na ficha que a declarou.
    editavel: bool = False
    #: Da varredura, tracejada: fora das contas até uma pessoa confirmar.
    a_confirmar: bool = False
    varredura: VarreduraSaida | None = None
    #: Já confirmada, veio da varredura: a fonte, a data da coleta e a evidência (as contagens).
    veio_da_varredura: VarreduraSaida | None = None


class FuncaoAfetadaSaida(BaseModel):
    funcao_id: str
    nome: str
    grau: str


class DependenciasSaida(BaseModel):
    recebe: list[LigacaoSaida]
    envia: list[LigacaoSaida]
    depende_de: list[LigacaoSaida]
    derruba: list[LigacaoSaida]
    externos: list[LigacaoSaida]
    funcoes_afetadas: list[FuncaoAfetadaSaida]
    sem_dados: bool
    sem_infra: bool
    sem_impacto: bool


class LigacaoEntrada(BaseModel):
    tipo: str
    origem_id: UUID
    destino_id: UUID | None = None
    destino_externo: str | None = None
    sentido_externo: str | None = None
    grau: str | None = None
    fluxo: str | None = None
    meio: str | None = None
    frequencia: str | None = None
    mantido_por: str | None = None
    situacao: str = "ativa"
    observacao: str | None = None
    dados: DadosDaLigacao = None


class FuncaoAfetadaEntrada(BaseModel):
    funcao_id: str
    grau: str = "para"


class DependenciasEdicao(BaseModel):
    """O que esta ficha declara: com `substituir` tudo, o que não vier deixa de existir.

    Com `substituir` dados, só as ligações de dados e `sem_dados` são trocadas; o resto fica.
    """

    versao: int
    substituir: Literal["tudo", "dados"] = Field(
        default="tudo",
        description=(
            "tudo: substitui as ligações, as funções afetadas e as marcas declaradas nesta ficha. "
            "dados: substitui só as ligações de dados e sem_dados; recusa infraestrutura, "
            "o que para junto, funcoes_afetadas, sem_infra e sem_impacto."
        ),
    )
    ligacoes: list[LigacaoEntrada] = []
    funcoes_afetadas: list[FuncaoAfetadaEntrada] = []
    sem_dados: bool = False
    sem_infra: bool = False
    sem_impacto: bool = False


class AfetadoSaida(BaseModel):
    id: UUID
    nome: str
    nivel: int
    criticidade: str | None
    tolerancia: str | None
    via: list[LigacaoSaida]


class FuncaoNaSimulacao(BaseModel):
    id: str
    nome: str
    bloco: str
    estado: str
    por: list[UUID]
    total: int
    declarada: bool


class CoberturaSaida(BaseModel):
    fichas: int
    informam_infra: int
    informam_para: int


class MaisConectadoSaida(BaseModel):
    """Um sistema na lista "Sistemas com mais conexões" das Interdependências."""

    id: UUID
    nome: str
    #: Dependências nas duas pontas, confirmadas e "a confirmar".
    conexoes: int
    #: Quantas delas ainda são sugestão da varredura a confirmar.
    a_confirmar: int
    criticidade: str | None


class ItemLigacao(BaseModel):
    """Uma ligação do ativo na Propagação, só leitura: fora das contas do Impacto."""

    #: O outro lado; nulo se está fora do inventário.
    id: UUID | None
    #: Nome do outro lado: o do ativo ou o texto digitado, se estiver fora do inventário.
    nome: str
    #: `entra` quando o ativo depende ou recebe do outro lado; `sai` quando ele envia.
    sentido: Literal["entra", "sai"]
    #: `dados`, `infra`, `para` ou `dentro` (roda dentro do pai).
    tipo: str
    grau: str | None
    dados: bool
    fluxo: str | None
    #: Que dados passam pela ligação.
    descricao_dados: str | None
    a_confirmar: bool
    fora_do_inventario: bool


class ImpactoSaida(BaseModel):
    id: UUID
    nome: str
    criticidade: str | None
    tolerancia: str | None
    param: list[AfetadoSaida]
    degradam: list[AfetadoSaida]
    possiveis: list[AfetadoSaida]
    funcoes: list[FuncaoNaSimulacao]
    cobertura: CoberturaSaida
    #: De quem o ativo depende ou recebe dados, como no mapa da ficha. Só leitura.
    depende_de: list[ItemLigacao]
    #: Ligações com quem está fora do inventário, nos dois sentidos. Só leitura.
    externos: list[ItemLigacao]


class PermissoesDaFicha(BaseModel):
    """A tela esconde o que não pode; quem decide de verdade continua sendo a escrita."""

    editar_ficha: bool
    definir_responsaveis: bool
    aceitar_excecao: bool
    resolver_divergencia: bool
    pedir_reclassificacao: bool
    concluir_classificacao: bool


class AtivoLigado(BaseModel):
    """A plataforma ou uma parte do ativo, no cartão de leitura."""

    id: UUID
    nome: str
    natureza: str | None


class Ficha(BaseModel):
    id: UUID
    codigo: str
    nome: str
    tipo: str
    versao: int
    na_fila: bool
    motivo_da_fila: str | None
    camada_arquitetura: str | None
    classificacao: ClassificacaoSaida
    triagem: TriagemSaida | None
    paisagem: PaisagemSaida
    camada_1: list[CampoDaCamada1]
    camadas: list[CamadaDaFichaSaida]
    pendencias: list[Pendencia]
    #: Os campos em que a pessoa respondeu "Não sei" (a lista fechada de `RegistroDeAtivo`).
    campos_nao_sei: list[str] = Field(default_factory=list)
    completude: float
    divergencias: list[DivergenciaSaida]
    selo: SeloSaida
    tecnologias: list[TecnologiaDaFicha]
    excecoes_sem_ligacao: list[ExcecaoSemLigacao]
    suporte: SuporteDoAtivo
    dependencias: DependenciasSaida
    reclassificacao_pendente: PedidoDeReclassificacaoSaida | None
    permissoes: PermissoesDaFicha
    #: Em bytes. A tela confere antes de enviar; os limites são configuração do ambiente.
    tamanho_maximo_da_evidencia: int
    tamanho_maximo_da_planilha: int
    #: Para o cartão de leitura (refinamento de campos, §7, item 6): a plataforma em que roda
    #: (pela ferramenta) e os módulos, extensões e partes que rodam dentro dele, em uso.
    plataforma: AtivoLigado | None = None
    partes: list[AtivoLigado] = Field(default_factory=list)
    #: Só para quem tem `mantem_identificadores` (varreduras, V1). Para os outros a chave não
    #: existe na resposta, nem como lista vazia: quem não tem a bandeira não sabe que ela existe.
    identificadores: list[IdentificadorSaida] | None = None
    #: O que veio das varreduras e espera confirmação (V2).
    a_confirmar: AConfirmarSaida = Field(default_factory=AConfirmarSaida)
    #: Sugestões de identificador por nome parecido (varreduras brutas, 1B). Como
    #: `identificadores`: só para quem edita; para os outros a chave não existe.
    sugestoes_de_identificador: list[SugestaoDeIdentificadorSaida] | None = None
    #: Uso medido (V3), com a data e a origem; nulo enquanto ninguém mediu.
    uso: UsoSaida | None = None
    #: Login pelo Entra ID (varreduras brutas); nulo sem coleta que casou com o ativo.
    login: LoginSaida | None = None
    #: Usado nos últimos 90 dias pelas fontes da varredura (1B).
    uso_90d: Uso90DiasSaida = Field(
        default_factory=lambda: Uso90DiasSaida(situacao=SituacaoDoUso.SEM_INFORMACAO)
    )
    #: Detalhes da varredura (D1): mostra ou esconde o botão. Nulo sem nenhum detalhe.
    detalhes_da_varredura: DetalhesNaFicha | None = None

    @model_serializer(mode="wrap")
    def _sem_identificadores_para_quem_nao_ve(self, handler: SerializerFunctionWrapHandler):
        dados = handler(self)
        if isinstance(dados, dict):
            for chave in ("identificadores", "sugestoes_de_identificador"):
                if getattr(self, chave) is None:
                    dados.pop(chave, None)
        return dados


class ItemDoHistorico(BaseModel):
    tipo: str
    texto: str
    campo: str | None = None
    valor_anterior: str | None = None
    valor_novo: str | None = None
    #: O nome da torre, do N2, do líder ou da pessoa quando o campo é um id; nulo nos demais.
    valor_anterior_nome: str | None = None
    valor_novo_nome: str | None = None
    por: str | None = None
    ocorrido_em: datetime
