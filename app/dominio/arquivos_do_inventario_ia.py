"""Os nove tipos de arquivo do Inventário de Agentes de IA, descritos como dados.

`ESPECIFICACAO` é um texto TOML com uma seção por tipo: as colunas que o identificam
(assinatura), a chave, o período, os avisos e a tabela `destino | coluna do arquivo | conversão`,
como em `docs/handoff/inventario-ia/03-arquivos-de-entrada.md`. A leitura é uma só, em
`leitura_do_inventario_ia.py`. Os destinos são as colunas das tabelas `ia_*` (migration 0040).
"""

from __future__ import annotations

import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from app.dominio.conversoes_do_inventario_ia import CONVERSOES, CONVERSOES_DA_JANELA


@dataclass(frozen=True)
class Coluna:
    """Uma coluna lida do arquivo (destino no banco, origem no export, conversão, mapeamento).

    Args:
        origens: as colunas do arquivo que a conversão recebe; mais de uma vira um dicionário,
            para a conversão `extras`.
    """

    destino: str
    origens: tuple[str, ...]
    conversao: str

    @property
    def rotulo(self) -> str:
        """Nomeia a coluna do arquivo para o motivo da rejeição (rótulo, nome, cabeçalho)."""
        return self.origens[0] if len(self.origens) == 1 else self.destino


@dataclass(frozen=True)
class Aviso:
    """Aviso de qualidade da importação (código, texto pronto, se pede confirmação).

    Args:
        conta: recebe as linhas aceitas e devolve quantas o aviso cobre; zero não avisa.
    """

    codigo: str
    mensagem: str
    conta: Callable[[list[dict]], int]
    pede_confirmacao: bool = False


@dataclass(frozen=True)
class Especificacao:
    """Como ler um tipo de arquivo do inventário (assinatura, colunas, chave, período).

    Args:
        assinatura: colunas que precisam estar todas no cabeçalho para o tipo ser reconhecido;
            no HTML do Base360, os ids dos blocos JSON.
        chave: destinos que formam a chave da tabela; vazio ou repetido rejeita a linha.
        obrigatorias: destinos que não podem ficar vazios, sem precisar ser únicos.
        periodo: destino de data cujo menor e maior valor dão o período do arquivo.
        linha_origem: grava o número do registro do arquivo em `linha_origem`.
        janela: a coluna de data de que sai a janela das conversões de usuários ativos.
        exigidas: colunas do arquivo que toda linha precisa ter; nulo exige todas as da tabela.
    """

    tipo: str
    assinatura: tuple[str, ...]
    colunas: tuple[Coluna, ...]
    chave: tuple[str, ...] = ()
    obrigatorias: tuple[str, ...] = ()
    periodo: str | None = None
    linha_origem: bool = False
    janela: str | None = None
    avisos: tuple[Aviso, ...] = ()
    exigidas: tuple[str, ...] | None = None

    def exige(self, origem: str) -> bool:
        """Diz se a linha sem a coluna do arquivo é rejeitada (obrigatória, exigida, ausente)."""
        return origem in self.exigidas if self.exigidas is not None else True

    def rotulo(self, destino: str) -> str:
        """Nomeia a coluna do arquivo de um destino (rótulo, cabeçalho, origem)."""
        return next(coluna.rotulo for coluna in self.colunas if coluna.destino == destino)


def tabela(texto: str) -> tuple[Coluna, ...]:
    """Lê a tabela de colunas `destino | coluna do arquivo | conversão` (mapa, de-para, colunas).

    Raises:
        ValueError: linha sem as três partes ou conversão que não existe.
    """
    colunas = []
    for destino, origem, conversao in _tres_partes(texto):
        if conversao not in CONVERSOES and conversao not in CONVERSOES_DA_JANELA:
            raise ValueError(f"conversão desconhecida: {conversao!r}")
        colunas.append(Coluna(destino, (origem,), conversao))
    return tuple(colunas)


def _tres_partes(texto: str) -> Iterator[list[str]]:
    """Separa cada linha `a | b | c` de uma tabela de texto nas três partes, sem espaços."""
    for linha in texto.strip().splitlines():
        partes = [parte.strip() for parte in linha.split("|")]
        if len(partes) != 3 or not all(partes):
            raise ValueError(f"linha da especificação sem as três partes: {linha!r}")
        yield partes


def _quantas(destino: str, valor: object) -> Callable[[list[dict]], int]:
    """Conta as linhas em que o destino tem o valor (aviso por quantidade de linhas)."""
    return lambda linhas: sum(1 for linha in linhas if linha[destino] == valor)


def _todas_sem(destino: str) -> Callable[[list[dict]], int]:
    """Todas as linhas, quando nenhuma tem o destino preenchido; senão zero."""
    return lambda linhas: 0 if any(linha[destino] for linha in linhas) else len(linhas)


#: Os avisos que as especificações citam pelo código.
AVISOS: dict[str, Aviso] = {
    aviso.codigo: aviso
    for aviso in (
        Aviso(
            "sensibilidade_vazia",
            "Nenhum agente traz rótulo de sensibilidade.",
            _todas_sem("sensibilidade"),
        ),
        Aviso(
            "data_dia_mes_trocados",
            "Linhas com a última atividade no formato AAAA-DD-MM foram convertidas.",
            _quantas("data_corrigida", True),
            pede_confirmacao=True,
        ),
        Aviso(
            "consumo_sem_usuario",
            "Linhas de consumo sem usuário atribuído.",
            _quantas("user_id", None),
        ),
    )
}

#: Uma seção por tipo. Os CSVs estão na ordem da detecção: o primeiro cuja assinatura está toda
#: no cabeçalho vence (por usuário e agente antes do por agente, que tem as mesmas colunas).
ESPECIFICACAO = r'''
[inventario_agentes]
assinatura = ["Title ID", "Bot Id", "Publisher Type", "Platform", "Creator UPN"]
chave = ["title_id"]
periodo = "criado_em"
linha_origem = true
avisos = ["sensibilidade_vazia"]
# As demais colunas podem faltar no export: a linha segue com o valor vazio.
exigidas = ["Title ID", "Name", "Status", "Date created", "Last Modified", "Publisher Type"]
# Colunas sem uso no inventário: preenchidas, o valor bruto vai para `colunas_extras`, em JSON.
extras = ["Can read OneDrive files", "OneDrive files", "OneDrive sites",
          "Can read Sharepoint sites and files", "Sharepoint files", "Sharepoint sites",
          "Graph connector details", "Suggested Prompts", "Tags"]
colunas = """
title_id                  | Title ID                                | texto
nome                      | Name                                    | texto
status                    | Status                                  | texto
canais                    | Channel                                 | lista
criado_em                 | Date created                            | momento_utc
modificado_em             | Last Modified                           | momento_utc
publisher                 | Publisher                               | texto
publisher_type            | Publisher Type                          | texto
versao                    | Version                                 | texto
owner_upn                 | Owner                                   | minusculo
descricao                 | Description                             | texto
plataforma                | Platform                                | texto
creator_id                | Creator Id                              | guid
creator_upn               | Creator UPN                             | minusculo
environment_id            | Environment Id                          | minusculo
bot_id                    | Bot Id                                  | guid
foundry_resource_id       | Foundry resource Id                     | texto
tem_custom_actions        | Custom actions                          | sim
custom_actions            | Custom action list                      | lista_json
entra_agent_id            | Entra agent ID                          | guid
sensibilidade             | Sensitivity                             | texto
le_sharepoint_onedrive    | Can read OneDrive and Sharepoint items  | sim
itens_sharepoint_onedrive | OneDrive and Sharepoint items           | lista
pode_graph_connector      | Can extend to Graph connector           | sim
gera_imagens              | Can generate images using user prompt   | sim
usa_code_interpreter      | Can use code interpreter                | sim
tem_arquivos              | Contains uploaded files                 | sim
arquivos_carregados       | Uploaded files                          | lista
instrucoes                | Instructions                            | texto
grupos_compartilhados     | Groups shared                           | inteiro
usuarios_compartilhados   | Users shared                            | inteiro
deployment                | Deployment                              | texto
run_time                  | Run Time                                | decimal_com_ponto
riscos                    | Risks                                   | inteiro
usuarios_ativos           | Active Users                            | inteiro
total_sessoes             | Total sessions                          | inteiro
taxa_excecao_pct          | Exception rate                          | decimal_com_ponto
ultimo_uso                | Last used                               | data_de_momento_utc
"""

[declarativos_usuarios_agentes]
assinatura = ["ID do Agente", "Nome do agente", "Tipo de criador", "Nome de usuário",
              "Respostas enviadas aos usuários"]
chave = ["agent_id", "upn"]
periodo = "ultima_atividade"
colunas = """
agent_id          | ID do Agente                     | texto
nome_agente       | Nome do agente                   | texto
tipo_criador      | Tipo de criador                  | texto
upn               | Nome de usuário                  | minusculo
respostas         | Respostas enviadas aos usuários  | contagem_com_milhar
ultima_atividade  | Data da última atividade (UTC)   | data_por_extenso
"""

[declarativos_agentes]
assinatura = ["ID do Agente", "Nome do agente", "Tipo de criador",
              "Usuários ativos (licenciados)", "Respostas enviadas aos usuários"]
chave = ["agent_id"]
periodo = "ultima_atividade"
colunas = """
agent_id                         | ID do Agente                       | texto
nome                             | Nome do agente                     | texto
tipo_criador                     | Tipo de criador                    | texto
usuarios_ativos_licenciados      | Usuários ativos (licenciados)      | contagem_com_milhar
usuarios_ativos_nao_licenciados  | Usuários ativos (não licenciados)  | contagem_com_milhar
respostas                        | Respostas enviadas aos usuários    | contagem_com_milhar
ultima_atividade                 | Data da última atividade (UTC)     | data_por_extenso
"""

[declarativos_usuarios]
assinatura = ["Nome de usuário", "Nome de exibição", "Número de agentes usados",
              "Respostas de agente recebidas"]
chave = ["upn"]
periodo = "ultima_atividade"
colunas = """
upn               | Nome de usuário                 | minusculo
nome_exibicao     | Nome de exibição                | texto
agentes_usados    | Número de agentes usados        | contagem_com_milhar
respostas         | Respostas de agente recebidas   | contagem_com_milhar
ultima_atividade  | Data da última atividade (UTC)  | data_por_extenso
"""

[usuarios_ativos]
assinatura = ["User Principal Name", "Total Agents Used", "Total Sessions", "Last Activity Date"]
chave = ["upn"]
periodo = "ultima_atividade"
janela = "Last Activity Date"
avisos = ["data_dia_mes_trocados"]
colunas = """
upn               | User Principal Name  | minusculo
agentes_usados    | Total Agents Used    | contagem
sessoes           | Total Sessions       | contagem
ultima_atividade  | Last Activity Date   | atividade
data_corrigida    | Last Activity Date   | atividade_corrigida
"""

[consumo_ambiente]
assinatura = ["BillingPlan Id", "Environment Id", "Capacity Type", "Prepaid Consumed Quantity",
              "Usage Date"]
periodo = "data_uso"
colunas = """
billing_plan_id        | BillingPlan Id                   | guid
billing_plan_nome      | BillingPlan Name                 | texto
environment_id         | Environment Id                   | minusculo
environment_nome       | Environment Name                 | texto
tipo_capacidade        | Capacity Type                    | texto
quantidade_contratada  | Entitled Quantity                | creditos
consumo_pre_pago       | Prepaid Consumed Quantity        | creditos
consumo_payg           | Pay as you go Consumed Quantity  | creditos
data_uso               | Usage Date                       | data_americana
"""

[consumo_agente]
assinatura = ["Agent Name", "Agent Id", "Product", "AI Feature/Billable Feature", "Billed credit",
              "Non-billed credit"]
obrigatorias = ["agent_id"]
linha_origem = true
colunas = """
agent_nome              | Agent Name                   | texto
agent_id                | Agent Id                     | minusculo
produto                 | Product                      | texto
recurso                 | AI Feature/Billable Feature  | texto
creditos_faturados      | Billed credit                | creditos
creditos_nao_faturados  | Non-billed credit            | creditos
canal                   | Channel                      | texto
fontes_conhecimento     | Knowledge Sources            | texto
ferramenta              | Tool Used                    | texto
modelo_llm              | LLM Model                    | texto
cenario                 | Scenario Name                | texto
environment_id          | Environment Id               | minusculo
environment_nome        | Environment Name             | texto
"""

[consumo_usuario]
assinatura = ["User Id", "User Email", "Agent Id", "Billable credit used", "Credits used",
              "M365 Copilot Licensed"]
obrigatorias = ["agent_id"]
linha_origem = true
avisos = ["consumo_sem_usuario"]
colunas = """
user_id               | User Id                | guid
user_email            | User Email             | minusculo
agent_id              | Agent Id               | minusculo
agent_nome            | Agent Name             | texto
creditos_faturaveis   | Billable credit used   | creditos
creditos_usados       | Credits used           | creditos
licenca_m365_copilot  | M365 Copilot Licensed  | sim
"""

# O HTML não tem cabeçalho: a assinatura são os ids dos dois blocos JSON, confirmados e recortados.
[classificacao_base360]
assinatura = ["mainData", "cutData"]
# Os registros em JSON trazem só os campos preenchidos; a chave é conferida à parte.
exigidas = []
chave = ["agent_id_canonico"]
colunas = """
agent_id_canonico     | Agent_ID_Canonico            | texto
title_id              | Title_ID                     | texto
agent_id_consumo      | Agent_ID_Consumo             | minusculo
nome                  | Nome                         | texto
grupo_criterio_c      | Grupo_Criterio_C             | texto
motivo_recorte        | Motivo_Recorte               | texto
camada_tecnologica    | Camada_Tecnologica           | texto
categoria             | Categoria_Matriz             | texto
categoria_secundaria  | Categoria_Secundaria         | texto
eixo_valor            | Eixo_Valor                   | texto
confianca_categoria   | Confianca_Categoria          | texto
confianca_eixo        | Confianca_Eixo               | texto
justificativa         | Justificativa_Classificacao  | texto
"""
'''


def _extras(colunas: list[str] | None) -> tuple[Coluna, ...]:
    """A coluna `colunas_extras`, que junta as colunas do arquivo listadas em `extras`."""
    return (Coluna("colunas_extras", tuple(colunas), "extras"),) if colunas else ()


def carregar_especificacoes(texto: str) -> dict[str, Especificacao]:
    """Lê as especificações dos tipos de arquivo a partir do TOML (seções, colunas, avisos).

    Returns:
        Tipo -> especificação, na ordem das seções do texto.
    Raises:
        ValueError: TOML inválido, coluna mal escrita ou conversão desconhecida.
        KeyError: seção sem `assinatura` ou sem `colunas`, ou aviso desconhecido.
    """
    especificacoes = {}
    for tipo, secao in tomllib.loads(texto).items():
        especificacoes[tipo] = Especificacao(
            tipo=tipo,
            assinatura=tuple(secao["assinatura"]),
            colunas=tabela(secao["colunas"]) + _extras(secao.get("extras")),
            chave=tuple(secao.get("chave", ())),
            obrigatorias=tuple(secao.get("obrigatorias", ())),
            periodo=secao.get("periodo"),
            linha_origem=secao.get("linha_origem", False),
            janela=secao.get("janela"),
            avisos=tuple(AVISOS[codigo] for codigo in secao.get("avisos", ())),
            exigidas=tuple(secao["exigidas"]) if "exigidas" in secao else None,
        )
    return especificacoes


#: Tipo de arquivo -> como lê-lo.
ESPECIFICACOES: dict[str, Especificacao] = carregar_especificacoes(ESPECIFICACAO)

#: O HTML do painel Base360; os demais tipos são CSV.
CLASSIFICACAO_BASE360 = ESPECIFICACOES["classificacao_base360"]

#: Os CSVs na ordem da detecção.
ESPECIFICACOES_CSV: tuple[Especificacao, ...] = tuple(
    especificacao
    for especificacao in ESPECIFICACOES.values()
    if especificacao is not CLASSIFICACAO_BASE360
)


#: Tipo de arquivo | como a página Arquivos o chama | o que traz e de onde se exporta (IA-P22).
_ROTULOS = """
inventario_agentes | Inventário de agentes | Agentes do tenant, criador e status (admin do M365).
declarativos_usuarios_agentes | Declarativos: pessoa e agente | Uso por pessoa e agente em 30 dias.
declarativos_agentes | Agentes declarativos | Usuários e respostas por agente em 30 dias.
declarativos_usuarios | Usuários de declarativos | Agentes e respostas por pessoa em 30 dias.
usuarios_ativos | Usuários ativos de agentes | Sessões e última atividade por pessoa (M365).
consumo_ambiente | Consumo por ambiente | Créditos por ambiente e dia em 180 dias (Copilot Studio).
consumo_agente | Consumo por agente | Créditos faturados e não faturados por agente em 180 dias.
consumo_usuario | Consumo por usuário | Créditos por pessoa e agente em 180 dias (Copilot Studio).
classificacao_base360 | Classificação do Base360 | Confirmados e recortados pelo critério C (HTML).
"""

#: Tipo de arquivo -> (nome, descrição) na página Arquivos.
ROTULOS: dict[str, tuple[str, str]] = {
    tipo: (nome, descricao) for tipo, nome, descricao in _tres_partes(_ROTULOS)
}
