"""O Inventário de Agentes de IA. Espelha a migration `0040` (tabelas `ia_*`).

Cada tabela é descrita por dados: os nomes das colunas agrupados pelo jeito de guardar
(`texto`, `data`, `contagem`...), e uma função só monta a `Table` a partir disso.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    Numeric,
    Table,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.sql.functions import FunctionElement
from sqlalchemy.types import TypeEngine

from app.banco import tabelas_acesso  # noqa: F401
from app.banco.sessao import Tabela


def _com_padrao(tipo: TypeEngine, padrao: str | FunctionElement) -> Callable[[str], Column]:
    """Coluna obrigatória que o banco preenche quando o arquivo não traz o valor."""
    return lambda nome: Column(nome, tipo, nullable=False, server_default=padrao)


#: Jeito de guardar -> fábrica da coluna, na mesma forma do DDL da `0040`.
JEITOS: dict[str, Callable[[str], Column]] = {
    "texto": lambda nome: Column(nome, Text),
    "estado": _com_padrao(Text, "recebido"),
    "inteiro": lambda nome: Column(nome, Integer),
    "inteiro_grande": lambda nome: Column(nome, BigInteger, nullable=False),
    "decimal": lambda nome: Column(nome, Numeric),
    "data": lambda nome: Column(nome, Date),
    "momento": lambda nome: Column(nome, DateTime(timezone=True)),
    "hora_local": lambda nome: Column(nome, DateTime(timezone=False)),
    "contagem": _com_padrao(Integer, "0"),
    "versao": _com_padrao(Integer, "1"),
    "creditos": _com_padrao(Numeric, "0"),
    "marca": _com_padrao(Boolean, "false"),
    "lista": _com_padrao(ARRAY(Text), "{}"),
    "json_lista": _com_padrao(JSONB, "[]"),
    "json_objeto": _com_padrao(JSONB, "{}"),
    "agora": _com_padrao(DateTime(timezone=True), func.now()),
    "uuid_gerado": _com_padrao(PG_UUID(as_uuid=True), func.gen_random_uuid()),
    "conta": lambda nome: Column(nome, PG_UUID(as_uuid=True), ForeignKey("usuario.id")),
}


def montar_tabela(
    nome: str, chave: str = "", *, da_importacao: bool = True, obrigatorias: str = "", **jeitos: str
) -> Table:
    """Monta uma tabela do inventário a partir da especificação (colunas, tipos, chave primária).

    Args:
        nome: nome da tabela no banco.
        chave: colunas da chave primária separadas por espaço; vazio põe um `id` sequencial.
        da_importacao: a tabela é de carga e leva `importacao_id`, que sai em cascata.
        obrigatorias: colunas `not null` além da chave, separadas por espaço.
        jeitos: para cada jeito de `JEITOS`, os nomes das colunas separados por espaço.
    Returns:
        A `Table` registrada no metadata do portal.
    """
    colunas: list[Column] = []
    if not chave:
        colunas.append(Column("id", BigInteger, Identity(always=True), primary_key=True))
    if da_importacao:
        referencia = ForeignKey("ia_importacao.id", ondelete="CASCADE")
        colunas.append(Column("importacao_id", PG_UUID(as_uuid=True), referencia, nullable=False))
    colunas += [
        JEITOS[jeito](coluna) for jeito, nomes in jeitos.items() for coluna in nomes.split()
    ]
    for coluna in colunas:
        if coluna.name in chave.split():
            coluna.primary_key = True
        if coluna.name in (*chave.split(), *obrigatorias.split()):
            coluna.nullable = False
    return Table(nome, Tabela.metadata, *colunas)


#: Um arquivo enviado pela página Arquivos (importação de agentes, export, carga).
IA_IMPORTACAO = montar_tabela(
    "ia_importacao",
    "id",
    da_importacao=False,
    uuid_gerado="id",
    obrigatorias="nome_arquivo blob_caminho sha256 data_referencia enviado_por",
    texto="tipo_arquivo nome_arquivo blob_caminho sha256 motivo_rejeicao mensagem",
    estado="status",
    inteiro_grande="tamanho_bytes",
    inteiro="linhas_lidas linhas_importadas linhas_rejeitadas",
    data="data_referencia periodo_inicio periodo_fim",
    marca="ativa",
    json_lista="avisos erros",
    conta="enviado_por",
    agora="enviado_em",
    momento="processado_em",
)

#: Um agente do export de inventário do tenant (title_id, bot_id, instruções que não saem).
IA_AGENTE_INVENTARIO = montar_tabela(
    "ia_agente_inventario",
    "importacao_id title_id",
    texto="title_id nome status publisher publisher_type versao owner_upn descricao plataforma "
    "creator_id creator_upn environment_id bot_id foundry_resource_id entra_agent_id "
    "sensibilidade instrucoes deployment",
    lista="canais itens_sharepoint_onedrive arquivos_carregados",
    momento="criado_em modificado_em",
    marca="tem_custom_actions le_sharepoint_onedrive pode_graph_connector gera_imagens "
    "usa_code_interpreter tem_arquivos",
    json_lista="custom_actions",
    json_objeto="colunas_extras",
    inteiro="grupos_compartilhados usuarios_compartilhados riscos usuarios_ativos total_sessoes "
    "linha_origem",
    decimal="run_time taxa_excecao_pct",
    data="ultimo_uso",
)

#: Uso de um agente declarativo em 30 dias (respostas, usuários licenciados).
IA_AGENTE_DECLARATIVO_USO = montar_tabela(
    "ia_agente_declarativo_uso",
    "importacao_id agent_id",
    texto="agent_id nome tipo_criador",
    contagem="usuarios_ativos_licenciados usuarios_ativos_nao_licenciados respostas",
    data="ultima_atividade",
)

#: Uso de agentes declarativos por pessoa em 30 dias (UPN, respostas recebidas).
IA_USUARIO_DECLARATIVO_USO = montar_tabela(
    "ia_usuario_declarativo_uso",
    "importacao_id upn",
    texto="upn nome_exibicao",
    contagem="agentes_usados respostas",
    data="ultima_atividade",
)

#: Uso de um agente declarativo por uma pessoa em 30 dias (par agente e UPN).
IA_USUARIO_AGENTE_DECLARATIVO_USO = montar_tabela(
    "ia_usuario_agente_declarativo_uso",
    "importacao_id agent_id upn",
    texto="agent_id nome_agente tipo_criador upn",
    contagem="respostas",
    data="ultima_atividade",
)

#: Pessoa ativa nos agentes (sessões, última atividade na hora local do export).
IA_USUARIO_ATIVO = montar_tabela(
    "ia_usuario_ativo",
    "importacao_id upn",
    texto="upn",
    contagem="agentes_usados sessoes",
    hora_local="ultima_atividade",
    marca="data_corrigida",
)

#: Créditos de um ambiente num dia (pré-pago, pay-as-you-go, capacidade contratada).
IA_CONSUMO_AMBIENTE_DIA = montar_tabela(
    "ia_consumo_ambiente_dia",
    obrigatorias="data_uso",
    texto="billing_plan_id billing_plan_nome environment_id environment_nome tipo_capacidade",
    creditos="quantidade_contratada consumo_pre_pago consumo_payg",
    data="data_uso",
)

#: Créditos de um agente ou fluxo por recurso, modelo e ambiente (faturados ou não).
IA_CONSUMO_AGENTE = montar_tabela(
    "ia_consumo_agente",
    obrigatorias="agent_id",
    inteiro="linha_origem",
    texto="agent_nome agent_id produto recurso canal fontes_conhecimento ferramenta modelo_llm "
    "cenario environment_id environment_nome",
    creditos="creditos_faturados creditos_nao_faturados",
)

#: Créditos de uma pessoa num agente (faturáveis, usados, licença do Copilot).
IA_CONSUMO_USUARIO = montar_tabela(
    "ia_consumo_usuario",
    obrigatorias="agent_id",
    inteiro="linha_origem",
    texto="user_id user_email agent_id agent_nome",
    creditos="creditos_faturaveis creditos_usados",
    marca="licenca_m365_copilot",
)

#: Classificação do painel Base360 (categoria, eixo de valor, recorte do critério C).
IA_CLASSIFICACAO_AGENTE = montar_tabela(
    "ia_classificacao_agente",
    "importacao_id agent_id_canonico",
    texto="agent_id_canonico title_id agent_id_consumo nome grupo_criterio_c motivo_recorte "
    "camada_tecnologica categoria categoria_secundaria eixo_valor confianca_categoria "
    "confianca_eixo justificativa",
)

#: Governança de um item no portal (responsável atribuído, marcação para desativação, versão).
IA_AGENTE_GOVERNANCA = montar_tabela(
    "ia_agente_governanca",
    "chave_item",
    da_importacao=False,
    texto="chave_item responsavel_email responsavel_observacao",
    conta="responsavel_definido_por marcado_por",
    momento="responsavel_definido_em marcado_em",
    marca="marcado_desativacao",
    versao="versao",
    agora="atualizado_em",
)

#: Histórico das ações de governança de um item (quem, quando, o quê); só cresce.
IA_AGENTE_EVENTO = montar_tabela(
    "ia_agente_evento",
    da_importacao=False,
    obrigatorias="chave_item tipo descricao autor",
    texto="chave_item tipo descricao",
    conta="autor",
    agora="criado_em",
)

#: Tipo de arquivo detectado -> tabela onde as linhas dele entram.
TABELA_DO_TIPO: dict[str, Table] = {
    "inventario_agentes": IA_AGENTE_INVENTARIO,
    "declarativos_agentes": IA_AGENTE_DECLARATIVO_USO,
    "declarativos_usuarios": IA_USUARIO_DECLARATIVO_USO,
    "declarativos_usuarios_agentes": IA_USUARIO_AGENTE_DECLARATIVO_USO,
    "usuarios_ativos": IA_USUARIO_ATIVO,
    "consumo_ambiente": IA_CONSUMO_AMBIENTE_DIA,
    "consumo_agente": IA_CONSUMO_AGENTE,
    "consumo_usuario": IA_CONSUMO_USUARIO,
    "classificacao_base360": IA_CLASSIFICACAO_AGENTE,
}
