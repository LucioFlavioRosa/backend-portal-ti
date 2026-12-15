"""Configuração da aplicação, lida do ambiente.

Variável nova sem padrão seguro exige mudança no Terraform no mesmo ciclo.
"""

from __future__ import annotations

import secrets
from decimal import Decimal
from functools import lru_cache

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

#: O requisito de pico. A premissa de uso está no spec, §12.
PICO_DE_PESSOAS = 200
REQUISICOES_POR_PESSOA_POR_SEGUNDO = 1 / 3

#: Onde valem os padrões de desenvolvimento. Qualquer outro `AMBIENTE` (hml, dev
#: implantado, um erro de digitação) é tratado como produção: a conferência de subida
#: roda e o cookie sai `Secure`. Errar o nome fecha, em vez de abrir.
AMBIENTES_LOCAIS = frozenset({"desenvolvimento", "local", "teste"})

#: Com o perfil pelo grupo, quem sai do grupo perde o perfil em até este tempo (segundos).
CACHE_MAXIMO_COM_O_PERFIL_PELO_GRUPO = 300.0

#: O antigo padrão do código, publicado no Git. Recusado fora do ambiente local.
SEGREDO_PUBLICADO = "desenvolvimento-nao-use-em-producao"


class Configuracao(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    ambiente: str = "desenvolvimento"
    banco_url: str = "postgresql+psycopg2://postgres:postgres@localhost:5434/painel_tecnologia"
    banco_echo: bool = False

    #: Usuário de desenvolvimento, provisionado pelo mesmo caminho do SSO. Desligado por
    #: padrão: quem quer o mock liga `AUTH_MOCK=true` (localhost, e2e, CI).
    auth_mock: bool = False
    auth_mock_nome: str = "Pessoa de Desenvolvimento"
    auth_mock_perfil: str = "superusuario"

    #: Desligado, login e callback respondem 503 em vez de tentar a descoberta OIDC.
    sso_ligado: bool = False
    entra_tenant_id: str | None = None
    entra_client_id: str | None = None
    #: A identidade do contêiner: é ela que prova ao tenant quem é o cliente do SSO.
    azure_client_id: str | None = None
    #: Precisa bater com o App Registration, ou o login falha com `AADSTS50011`.
    entra_redirect_uri: str = "http://localhost:8000/api/auth/callback"
    entra_autoridade: str = "https://login.microsoftonline.com"
    #: O grupo do Entra de quem usa o portal: a lista para escolher responsáveis e
    #: conceder acesso antes do primeiro login. Vazio, essas telas dizem que falta.
    entra_grupo_id: str | None = None
    #: Membros inventados no lugar da Graph, para o ambiente local. Produção recusa.
    diretorio_mock: bool = False
    #: E-mail da conta que vira superusuário ao entrar, só enquanto não houver nenhum
    #: superusuário e só se bater com o da tabela `superusuario_inicial`, que o
    #: administrador do banco grava. Também recupera o acesso se todos se perderem.
    superusuario_inicial_email: str | None = None

    #: `PERFIS-E-PERMISSOES.md` §8: o perfil vem dos grupos do Entra, a cada login e a cada
    #: releitura (`AUTORIZACAO_CACHE_SEGUNDOS`, no máximo 5 minutos), e a tela de Acessos só
    #: mostra. Desligado, tudo como antes. Ligado, `SUPERUSUARIO_INICIAL_EMAIL` deixa de valer.
    perfis_pelo_entra: bool = False
    #: Os grupos de cada perfil: identificadores, não segredos. Sem o do Comum, vale o
    #: `ENTRA_GRUPO_ID`.
    entra_grupo_superusuario_id: str | None = None
    entra_grupo_owner_id: str | None = None
    entra_grupo_comum_id: str | None = None
    #: Domínios de e-mail cujo externo segue o grupo. Vazio: todo externo é manual.
    dominios_de_parceiros: list[str] = []
    #: Domínios de e-mail da casa: identificadores, não segredos. Só é interno quem tem
    #: e-mail num deles e nenhuma marca de convidado no token. Obrigatório com o modo ligado.
    dominios_da_aegea: list[str] = []

    #: Para onde o navegador volta depois do login.
    url_do_front: str = "http://localhost:5173"

    #: Assina o cookie de sessão. Sem a variável, cada processo sorteia o seu: nada
    #: público assina cookie. Fora do ambiente local, a conferência de subida exige a
    #: variável, porque o sorteio derruba as sessões a cada reinício e entre réplicas.
    sessao_secreta: str = Field(default_factory=lambda: secrets.token_urlsafe(48))

    origens_permitidas: list[str] = ["http://localhost:5173"]

    #: Sem a connection string a aplicação sobe igual, só sem enviar telemetria.
    applicationinsights_connection_string: str | None = None
    #: `Authorization=AAD;ClientId=...`: o recurso só aceita Entra ID.
    applicationinsights_authentication_string: str | None = None

    #: Por IP é frouxo: todos podem sair pelo mesmo endereço. Quem limita é o balde
    #: por usuário.
    limite_por_ip_capacidade: float = 1000.0
    limite_por_ip_por_segundo: float = 100.0
    limite_por_usuario_capacidade: float = 120.0
    limite_por_usuario_por_segundo: float = 8.0

    #: Proxies confiáveis na frente da aplicação. Zero ignora o `X-Forwarded-For`, que
    #: é forjável.
    proxies_confiaveis: int = 0
    limite_de_taxa_ligado: bool = True

    #: "Tecnologias de base" conta na completude da ficha. `false`, o padrão, tira o campo
    #: dos aplicáveis: o modal de registro não pergunta tecnologias, então não conta, não
    #: aparece como faltando e o total cai em um.
    tecnologias_na_completude: bool = False

    #: Teto da janela de revogação feita fora da aplicação. A revogação pela tela vale
    #: no ato. `0` relê o banco a cada requisição.
    autorizacao_cache_segundos: float = 300.0

    #: Por quanto tempo a outra réplica pode mostrar uma tela sem a escrita mais recente.
    #: `0` remonta a cada pedido: em 1 vCPU, isso derruba o pico (spec §12).
    leituras_cache_segundos: float = 10.0
    #: Intervalo mínimo entre remontagens, mesmo com escrita: limita a CPU no pico.
    leituras_piso_segundos: float = 3.0

    #: Explícitos: com credenciais, o curinga liberaria qualquer verbo e cabeçalho. O
    #: navegador recusa no preflight o que faltar aqui, e toda escrita morre.
    metodos_permitidos: list[str] = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    cabecalhos_permitidos: list[str] = ["Content-Type", "Authorization", "X-CSRF-Token"]

    #: Rota de arquivo escapa por `_CAMINHOS_DE_UPLOAD`; este número não sobe por ela.
    tamanho_maximo_do_corpo: int = 1_048_576

    #: `None` liga em produção e desliga fora.
    hsts_ligado_bruto: bool | None = Field(default=None, alias="HSTS_LIGADO")
    #: Separado: num domínio compartilhado, obrigaria HTTPS em sistemas alheios.
    hsts_incluir_subdominios: bool = False
    hsts_max_age: int = 31_536_000

    docs_publicos: bool = True
    nome_do_servico: str = "painel-tecnologia-api"

    #: `https://...` é a conta no Azure, autenticada pela identidade; o resto é cadeia
    #: de conexão do Azurite. Vazio desliga o upload.
    blob_url: str = ""
    blob_contenedor: str = "arquivos"
    blob_tamanho_maximo: int = 500 * 1024 * 1024
    blob_tamanho_maximo_da_planilha: int = 25 * 1024 * 1024

    #: Inventário de Agentes de IA (IA-D12, IA-V8): teto de cada arquivo enviado, fração das
    #: linhas lidas que pode ser rejeitada sem recusar o arquivo e dias de atraso da data de
    #: referência em relação à do inventário para a fonte aparecer como desatualizada.
    inventario_ia_tamanho_maximo: int = 50 * 1024 * 1024
    inventario_ia_limite_rejeicao: Decimal = Decimal("0.05")
    inventario_ia_dias_desatualizado: int = 30
    inventario_ia_consumo_alto: Decimal = Decimal("5000")
    inventario_ia_dias_parado: int = 90

    @property
    def grupo_do_comum(self) -> str | None:
        """O grupo do perfil Comum: o próprio, ou o grupo do portal (`ENTRA_GRUPO_ID`)."""
        return self.entra_grupo_comum_id or self.entra_grupo_id

    @property
    def blob_ligado(self) -> bool:
        return bool(self.blob_url)

    @field_validator("ambiente")
    @classmethod
    def _ambiente_normalizado(cls, valor: str) -> str:
        return valor.strip().lower()

    @model_validator(mode="after")
    def _cache_curto_com_o_perfil_pelo_grupo(self) -> Configuracao:
        """Com o perfil pelo grupo, o cache de autorização vale no máximo 5 minutos (releitura)."""
        if self.perfis_pelo_entra:
            self.autorizacao_cache_segundos = min(
                self.autorizacao_cache_segundos, CACHE_MAXIMO_COM_O_PERFIL_PELO_GRUPO
            )
        return self

    @property
    def local(self) -> bool:
        return self.ambiente in AMBIENTES_LOCAIS

    @property
    def producao(self) -> bool:
        """Implantado: tudo que não é explicitamente local (`AMBIENTES_LOCAIS`)."""
        return not self.local

    @property
    def hsts_ligado(self) -> bool:
        if self.hsts_ligado_bruto is None:
            return self.producao
        return self.hsts_ligado_bruto


@lru_cache
def obter_configuracao() -> Configuracao:
    return Configuracao()
