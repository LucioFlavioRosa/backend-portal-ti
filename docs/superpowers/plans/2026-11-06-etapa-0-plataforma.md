# Etapa 0: esqueleto da plataforma (back e front) — Plano de implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar a API só com acesso e saúde, rodando sem segredo e sem dado de negócio, e o front entrando por sessão real com CSRF.

**Architecture:** O back nasce da cópia adaptada da plataforma do `back-reputacional` (commit `1381092`), sem CRM. As camadas seguem `CLAUDE.md`: `api → casos_de_uso → dominio`. O front troca o usuário simulado por `/api/eu` e convive com o schema antigo até cada tela migrar.

**Tech Stack:** Python 3.13 (piso 3.12), FastAPI, SQLAlchemy 2, Pydantic 2, psycopg2, Postgres 17, Azurite, React 18, openapi-fetch, Vitest, Playwright, nginx, k6 (em contêiner).

**Spec:** `docs/superpowers/specs/2026-11-06-back-portal-ti-design.md`. Ler também `CLAUDE.md`, `CONTEXT.md` e, na pasta do handoff, `ARQUITETURA.md`, `API.md` e `PERFIS-E-PERMISSOES.md`.

**Caminhos usados neste plano (PowerShell):**

```powershell
$base = '<pasta do projeto>'
$back = "$base\backend-portal-ti"
$front = "$base\Portal_TI_Peers"
$hand = "$base\back-painel-tecnologia-handoff"
$rep = '<cópia local do back-reputacional>'
```

## Global Constraints

- Nenhum segredo: sem senha, chave, connection string com segredo ou `client_secret`. A única exceção é `SESSAO_SECRETA`, que a infra entrega.
- Nenhum dado de negócio em migration, deploy ou teste de banco; só papéis nesta etapa. Dados reais nunca entram no repositório.
- `configuracao.py` lê só as variáveis de `ARQUITETURA.md` §3.1, mais as que têm padrão seguro. Variável nova que a infra não entrega exige aviso no PR.
- Rotas usam `SessaoDoPedido`, tipos de retorno e `Annotated`; rotas com banco são `def`, não `async def`.
- Sem biblioteca nova sem perguntar. Onde a skill de FastAPI sugere SQLModel ou uv, vale o `CLAUDE.md`.
- Migration é SQL puro, concede os próprios direitos e não se edita depois de aplicada. Não criar `migracao_aplicada`.
- Comentário curto e direto: invariante ou decisão, uma frase; história vai no commit. Nomes em português, sem acento, com o vocabulário do `CONTEXT.md`.
- Mensagem de commit e de PR sempre em arquivo (`git commit -F`, `gh pr create --body-file`), porque aspas quebram `-m` no PowerShell 5.1. Gravar arquivo sem BOM.
- A suíte do back roda em contêiner, uma execução por vez, e falha se não houver banco. Conferir sempre o total de testes.
- Um PR por repositório. Commit e push só com o que este plano manda; a `main` do front não recebe nada direto.
- Requisito de carga: 200 pessoas em paralelo no pico.

## Review Focus

1. **200 pessoas atrás do mesmo IP de saída:** o limite por IP não pode barrar o pico; a Tarefa 7 fixa o teste `test_o_teto_por_ip_comporta_o_pico`.
2. **Pool de conexões esgotado no pico:** a pessoa recebe 503 com `Retry-After` e frase clara, nunca 500; a Tarefa 6 fixa `test_pool_esgotado_vira_503`.
3. **Login recusado pelo Entra ou pelo back:** o front mostra o motivo e não entra em laço de redirecionamento; a Tarefa 11 fixa o teste com `?erro=`.
4. **Primeiro login sem papel:** a pessoa vê "Seu acesso ainda não foi liberado", não uma tela quebrada; a Tarefa 11 fixa o teste do 403.
5. **`ENTRA_CLIENT_SECRET` vazio no ambiente:** a produção recusa subir mesmo com valor vazio; a Tarefa 3 fixa `test_segredo_vazio_tambem_recusa`.

---

## Parte A: back (`backend-portal-ti`, branch `etapa-0/esqueleto-da-plataforma`)

### Task 1: Base do repositório, especificação e proteção dos dados

**Files:**
- Delete: `teste.py`
- Create: `CLAUDE.md`, `CONTEXT.md`, `docs/handoff/**`, `.gitignore`, `.gitattributes`
- Test: `tests/test_repositorio_sem_dado_real.py`

**Interfaces:**
- Produces: `docs/handoff/` sem dados reais; `referencias/` com `perguntas.json`, `vocabularios.json` (sem `INFRA_CAT` e `BASE_SERVICES`), `mapa-de-capabilities.json` e `regras-do-prototipo.js`.

- [ ] **Step 1: Criar o branch e escrever o teste que falha**

```powershell
git -C $back switch -c etapa-0/esqueleto-da-plataforma
```

```python
"""O repositório é público: nenhum dado real da Aegea entra nele."""

import json
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
REFERENCIAS = RAIZ / "docs/handoff/referencias"
PROIBIDOS = (
    "docs/handoff/prototipo",
    "docs/handoff/referencias/organizacao-n2.json",
    "docs/handoff/referencias/qa-do-prototipo.js",
)


def test_os_arquivos_com_dado_real_ficam_fora():
    assert [p for p in PROIBIDOS if (RAIZ / p).exists()] == []
    assert list(REFERENCIAS.glob("carga-*.json")) == []


def test_as_referencias_necessarias_estao_presentes():
    for nome in (
        "perguntas.json",
        "vocabularios.json",
        "mapa-de-capabilities.json",
        "regras-do-prototipo.js",
    ):
        assert (REFERENCIAS / nome).is_file(), nome


def test_vocabularios_nao_descrevem_o_ambiente_real():
    vocabularios = json.loads((REFERENCIAS / "vocabularios.json").read_text(encoding="utf-8"))
    assert "INFRA_CAT" not in vocabularios
    assert "BASE_SERVICES" not in vocabularios
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `python -I -X utf8 -m pytest tests/test_repositorio_sem_dado_real.py -q` (em `$back`; se o Python local não tiver pytest, deixar para a Tarefa 2 e seguir).
Expected: FAIL em `test_as_referencias_necessarias_estao_presentes`.

- [ ] **Step 3: Copiar o pacote sem os dados reais**

```powershell
Remove-Item "$back\teste.py"
New-Item -ItemType Directory -Force "$back\docs\handoff\referencias" | Out-Null
Copy-Item "$hand\CLAUDE.md","$hand\CONTEXT.md" $back
Get-ChildItem $hand -File -Filter *.md | Where-Object Name -notin 'CLAUDE.md','CONTEXT.md' | Copy-Item -Destination "$back\docs\handoff"
foreach ($n in 'perguntas.json','mapa-de-capabilities.json','regras-do-prototipo.js') { Copy-Item "$hand\referencias\$n" "$back\docs\handoff\referencias" }
```

Gravar `vocabularios.json` sem as duas chaves, com este script em Python, sem BOM:

```python
import json, pathlib, sys
origem, destino = map(pathlib.Path, sys.argv[1:3])
dados = json.loads(origem.read_text(encoding="utf-8"))
dados.pop("INFRA_CAT"); dados.pop("BASE_SERVICES")
destino.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
```

`.gitignore`: `.env`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `.ruff_cache/`, `*.egg-info/`, `build/`, `dist/`. `.gitattributes`: copiar de `$rep`.

- [ ] **Step 4: Corrigir a especificação copiada**

Aplicar em `docs/handoff/`, sem reescrever o resto:

- `MODELO-DE-DADOS.md` §1: substituir a tabela pela da §5 do spec; §3 e §7 passam a dizer que torres, N2, áreas e pessoas começam vazios.
- `PLANO-DE-ENTREGA.md`: etapa 0 com migrations `0001` a `0005`; etapa 1 com `0006` a `0009`; etapa 3 `0010` e `0011`; etapa 4 `0012`; etapa 5 `0013`; etapa 6 `0014`; etapa 7 `0015`; etapa 8 `0016`; etapa 10 riscada, com "fora do plano, ver o spec"; etapa 9 ganha o teste de carga de 200 usuários.
- `CARGA-INICIAL.md`: primeira linha "**Adiado.** Nada deste arquivo se aplica agora; ver o spec §4."
- `PLANO-DE-TESTES.md`: aplicar a tabela da §6 do spec.
- `API.md`: acrescentar `GET /api/tech-for-tech/padroes`, `GET /api/dependencias` e `GET /api/tecnologias/{tid}`; corpo de erro `{"detalhe": "...", "campo": "...", "referencia": "..."}`; `/api/eu` com os campos da Tarefa 5; retirar "Exportação" para "fora de escopo agora".
- `PENDENCIAS.md`: novas linhas T8 (ligação de provedor cadastrado depois da resposta), P11 (prazo máximo de 24 meses da exceção), P12 (quebra do selo quando quem corrige não é o aprovador), T9 (limites de capacidade da infra); P5, P9 e os problemas da carga marcados como suspensos.
- `README.md`: nome real do repositório e lista de `referencias/` sem os arquivos excluídos.
- `CONTEXT.md` (skill `domain-modeling`, só vocabulário), acrescentar em "Quem responde":

```markdown
**Usuário**:
Quem entra no portal pelo SSO. Nem todo usuário responde por um ativo.
_Evite_: conta, login

**Pessoa**:
Quem responde por ativos. Pode nunca entrar no portal; quando entra, fica ligada ao usuário dela.
_Evite_: colaborador

**Papel**:
O conjunto de bandeiras de um usuário. Ele diz o que o usuário pode fazer.
_Evite_: perfil

**Bandeira**:
Uma permissão do papel, como aprovar reclassificação. As regras leem a bandeira, nunca o nome do papel.
_Evite_: role, flag

**Escopo**:
As torres em que um usuário pode escrever. A leitura não depende dele.
_Evite_: alcance
```

- [ ] **Step 5: Commit**

```powershell
git -C $back add -A
git -C $back commit -F <arquivo-com-a-mensagem>
```

Mensagem: `docs: traz a especificação sem dados reais`, seguida da linha `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Inclui o spec e este plano, ainda sem commit.

### Task 2: Empacotamento, ambiente local e como rodar os testes

**Files:**
- Create: `pyproject.toml`, `requirements.txt`, `requirements-dev.txt`, `Dockerfile`, `Dockerfile.testes`, `.dockerignore`, `docker-compose.yml`, `.env.example`, `scripts/testar.ps1`, `app/__init__.py`
- Test: `tests/test_dependencias_travadas.py` (copiado de `$rep`)

**Interfaces:**
- Produces: imagem `backend-portal-ti:testes`; `scripts/testar.ps1 [args do pytest]`; serviços `banco` (contêiner `portal-ti-banco`, porta local 5434, banco `painel_tecnologia`) e `azurite` (porta 10000).

- [ ] **Step 1: Escrever `pyproject.toml`**

Copiar de `$rep` e alterar: `name = "backend-portal-ti"`; `description = "API do Portal de TI / Mapa de Tecnologia da Aegea"`; retirar `openpyxl`, `defusedxml`, `python-calamine` e os comentários deles; em `package-data`, manter só `"app.banco" = ["migrations/*.sql"]`. Manter `ruff`, `pytest` e `filterwarnings`.

- [ ] **Step 2: Gerar os locks com hash no Linux**

`pip install` deste lock falha no Windows por causa do `uvloop`; por isso tudo roda em contêiner.

```powershell
docker run --rm -v "${back}:/src" -w /src python:3.13-slim sh -c "pip install -q pip-tools; pip-compile --generate-hashes --no-emit-index-url -o requirements.txt pyproject.toml; pip-compile --generate-hashes --no-emit-index-url --extra dev -o requirements-dev.txt pyproject.toml"
```

Expected: os dois arquivos existem e nenhum cita `openpyxl`.

- [ ] **Step 3: Dockerfile, compose e ambiente**

- `Dockerfile`: copiar de `$rep`, trocando só o título. Mantém `/aplicacao`, usuário sem root, porta 8000, `--workers 1`.
- `.dockerignore`: copiar de `$rep`.
- `Dockerfile.testes`:

```dockerfile
# Imagem só para rodar a suíte: o código entra por volume.
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libpq5 && rm -rf /var/lib/apt/lists/*
COPY requirements-dev.txt /tmp/requirements-dev.txt
RUN pip install --no-cache-dir --require-hashes -r /tmp/requirements-dev.txt
WORKDIR /src
```

- `docker-compose.yml`:

```yaml
# Postgres e Azurite de desenvolvimento. A API roda fora, com `uvicorn main:app --reload`.
# As migrations rodam só na primeira subida; para recriar: docker compose down -v
name: portal-ti
services:
  banco:
    image: postgres:17-alpine
    container_name: portal-ti-banco
    environment:
      POSTGRES_USER: postgres
      POSTGRES_PASSWORD: postgres
      POSTGRES_DB: painel_tecnologia
      POSTGRES_INITDB_ARGS: "--encoding=UTF8"
    ports:
      - "5434:5432"
    volumes:
      - dados-postgres:/var/lib/postgresql/data
      - ./app/banco/migrations:/docker-entrypoint-initdb.d:ro
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -d painel_tecnologia -h 127.0.0.1"]
      interval: 5s
      timeout: 5s
      retries: 12
      start_period: 20s
  azurite:
    image: mcr.microsoft.com/azure-storage/azurite:3.33.0
    container_name: portal-ti-azurite
    command: azurite-blob --blobHost 0.0.0.0 --skipApiVersionCheck
    ports:
      - "10000:10000"
volumes:
  dados-postgres:
```

- `.env.example`: copiar de `$rep` e trocar: `BANCO_URL=postgresql+psycopg2://postgres:postgres@localhost:5434/painel_tecnologia`; apagar `AUTH_MOCK_EMAIL`; `AUTH_MOCK_NOME=Pessoa de Desenvolvimento`, `AUTH_MOCK_PERFIL=plataforma`; apagar as linhas de `ENTRA_CLIENT_SECRET`; trocar "CLIENT_SECRET" no bloco de produção por "`ENTRA_CLIENT_SECRET` presente: a API recusa subir"; `NOME_DO_SERVICO=painel-tecnologia-api`; acrescentar `BLOB_URL=UseDevelopmentStorage=true` e `BLOB_CONTENEDOR=arquivos`.
- `scripts/testar.ps1`:

```powershell
# Roda a suíte em contêiner. Uma execução por vez: as duas usariam o mesmo banco de teste.
param([Parameter(ValueFromRemainingArguments)][string[]]$Argumentos)
$raiz = Split-Path -Parent $PSScriptRoot
docker build -q -t backend-portal-ti:testes -f "$raiz\Dockerfile.testes" $raiz | Out-Null
docker run --rm --network portal-ti_default -v "${raiz}:/src" -w /src `
  -e BANCO_URL_TESTE="postgresql+psycopg2://postgres:postgres@portal-ti-banco:5432/painel_tecnologia" `
  -e EXIGIR_BANCO_NOS_TESTES=1 `
  backend-portal-ti:testes python -m pytest -q -rs @Argumentos
exit $LASTEXITCODE
```

- [ ] **Step 4: Copiar e rodar os testes desta tarefa**

```powershell
New-Item -ItemType Directory -Force "$back\tests","$back\app\banco\migrations" | Out-Null
Copy-Item "$rep\tests\test_dependencias_travadas.py" "$back\tests"
docker compose -f "$back\docker-compose.yml" up -d
& "$back\scripts\testar.ps1" tests/test_dependencias_travadas.py tests/test_repositorio_sem_dado_real.py
```

`test_dependencias_travadas` lê `package.json` em `$rep`; se o arquivo não existir aqui, retirar essa parte do teste e citar no commit.
Expected: PASS em ambos.

- [ ] **Step 5: Commit** com `build: empacotamento, ambiente local e execução da suíte em contêiner`.

### Task 3: Domínio de identidade, configuração sem segredo e conferência de subida

**Files:**
- Create: `app/dominio/__init__.py`, `app/dominio/erros.py`, `app/dominio/identidade.py`, `app/configuracao.py`, `app/observabilidade.py`, `app/seguranca/*.py`
- Test: `tests/test_sem_segredo.py`, `tests/test_verificacao_de_producao.py`, `tests/test_politica_de_erro.py`, `tests/test_oidc.py`, `tests/test_sessao.py`, `tests/test_cache_de_autorizacao.py`, `tests/test_limite_de_taxa.py`, `tests/test_protecao_http.py`, `tests/test_observabilidade.py`, `tests/test_app_insights_com_identidade.py`

**Interfaces:**
- Produces: `Papel`, `Perfil`, `Escopo`, `UsuarioAtual` em `app/dominio/identidade.py`; `SessaoAusente` em `app/dominio/erros.py`; `Configuracao` e `obter_configuracao()`; `conferir(configuracao)`; `obter_logger(sufixo)`.

- [ ] **Step 1: Escrever os testes novos que falham**

`tests/test_sem_segredo.py`:

```python
"""A configuração não tem onde guardar senha, chave ou client secret."""

import pytest

from app.configuracao import Configuracao
from app.seguranca.verificacao_de_producao import ConfiguracaoInsegura, conferir


def _producao(**campos):
    base = dict(
        ambiente="producao",
        auth_mock=False,
        sso_ligado=True,
        entra_tenant_id="t",
        entra_client_id="c",
        azure_client_id="id-back",
        sessao_secreta="x" * 40,
        origens_permitidas=["https://portal.exemplo.invalid"],
        banco_url="postgresql+psycopg2://id-back@servidor.exemplo.invalid/b?sslmode=require",
        proxies_confiaveis=2,
        docs_publicos=False,
        applicationinsights_connection_string="InstrumentationKey=x",
    )
    return Configuracao(_env_file=None, **(base | campos))


def test_nenhum_campo_guarda_segredo():
    suspeitos = [
        nome
        for nome in Configuracao.model_fields
        if any(p in nome for p in ("senha", "password", "chave", "client_secret"))
    ]
    assert suspeitos == []


def test_producao_sobe_sem_segredo(monkeypatch):
    monkeypatch.delenv("ENTRA_CLIENT_SECRET", raising=False)
    conferir(_producao())


def test_segredo_presente_recusa_subir(monkeypatch):
    monkeypatch.setenv("ENTRA_CLIENT_SECRET", "valor")
    with pytest.raises(ConfiguracaoInsegura, match="ENTRA_CLIENT_SECRET"):
        conferir(_producao())


def test_segredo_vazio_tambem_recusa(monkeypatch):
    monkeypatch.setenv("ENTRA_CLIENT_SECRET", "")
    with pytest.raises(ConfiguracaoInsegura, match="ENTRA_CLIENT_SECRET"):
        conferir(_producao())


def test_producao_exige_a_identidade_do_conteiner(monkeypatch):
    monkeypatch.delenv("ENTRA_CLIENT_SECRET", raising=False)
    with pytest.raises(ConfiguracaoInsegura, match="AZURE_CLIENT_ID"):
        conferir(_producao(azure_client_id=None))
```

`tests/test_app_insights_com_identidade.py`:

```python
"""Com a autenticação Entra, o exportador recebe a credencial da identidade."""

import sys
import types

from app.configuracao import Configuracao
from app.observabilidade import _ligar_azure_monitor


def _capturar(monkeypatch):
    chamadas = {}
    falso = types.ModuleType("azure.monitor.opentelemetry")
    falso.configure_azure_monitor = lambda **kw: chamadas.update(kw)
    monkeypatch.setitem(sys.modules, "azure.monitor.opentelemetry", falso)
    return chamadas


def test_entra_passa_a_credencial(monkeypatch):
    chamadas = _capturar(monkeypatch)
    sentinela = object()
    monkeypatch.setattr("app.seguranca.identidade_azure.credencial", lambda: sentinela)
    _ligar_azure_monitor(
        Configuracao(
            _env_file=None,
            applicationinsights_connection_string="InstrumentationKey=x",
            applicationinsights_authentication_string="Authorization=AAD;ClientId=y",
        )
    )
    assert chamadas["credential"] is sentinela


def test_sem_entra_nao_passa_credencial(monkeypatch):
    chamadas = _capturar(monkeypatch)
    _ligar_azure_monitor(
        Configuracao(_env_file=None, applicationinsights_connection_string="InstrumentationKey=x")
    )
    assert "credential" not in chamadas
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `& "$back\scripts\testar.ps1" tests/test_sem_segredo.py tests/test_app_insights_com_identidade.py`
Expected: FAIL em coleta, `ModuleNotFoundError: app.configuracao`.

- [ ] **Step 3: Escrever `app/dominio/identidade.py`**

Substitui o de `$rep`. Portais, `ve_*`, `pode_*` e `acesso_sensivel` são do CRM e saem.

```python
"""Quem usa o sistema, o que pode fazer e em quais torres pode escrever.

A autorização mora no banco: o Entra ID diz quem é a pessoa; `papel` e
`usuario_escopo` dizem o que ela pode.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum
from uuid import UUID


class Perfil(StrEnum):
    """Códigos dos papéis semeados, para o `AUTH_MOCK`. Quem decide são as bandeiras."""

    LEITURA = "leitura"
    RESPONSAVEL = "responsavel"
    GESTOR_TORRE = "gestor_torre"
    LEVANTAMENTO = "levantamento"
    ARQUITETURA = "arquitetura"
    CATALOGO = "catalogo"
    PLATAFORMA = "plataforma"


#: As bandeiras de `papel`, na ordem de `PERFIS-E-PERMISSOES.md` §2.
BANDEIRAS = (
    "le_inventario",
    "registra_ativo",
    "edita_ficha_propria",
    "edita_ficha_da_torre",
    "edita_qualquer_ficha",
    "define_responsaveis",
    "classifica_fila",
    "decide_reclassificacao",
    "aprova_selo_de_qualquer_ficha",
    "cadastra_tecnologia",
    "define_radar",
    "aceita_excecao",
    "resolve_divergencia",
    "administra_acessos",
    "administra_dicionarios",
)


@dataclass(frozen=True, slots=True)
class Papel:
    """O que a pessoa pode fazer. Bandeira ausente é `False`: fecha por padrão."""

    codigo: str
    nome: str
    le_inventario: bool = False
    registra_ativo: bool = False
    edita_ficha_propria: bool = False
    edita_ficha_da_torre: bool = False
    edita_qualquer_ficha: bool = False
    define_responsaveis: bool = False
    classifica_fila: bool = False
    decide_reclassificacao: bool = False
    aprova_selo_de_qualquer_ficha: bool = False
    cadastra_tecnologia: bool = False
    define_radar: bool = False
    aceita_excecao: bool = False
    resolve_divergencia: bool = False
    administra_acessos: bool = False
    administra_dicionarios: bool = False


@dataclass(frozen=True, slots=True)
class Escopo:
    """Torres em que a pessoa escreve. Vazio e restrito não alcança nenhuma."""

    irrestrito: bool = False
    torres: frozenset[str] = frozenset()

    def alcanca(self, torre_id: str | None) -> bool:
        return self.irrestrito or (torre_id is not None and torre_id in self.torres)

    @classmethod
    def total(cls) -> Escopo:
        return cls(irrestrito=True)


def _hoje_utc() -> date:
    return datetime.now(UTC).date()


@dataclass(frozen=True, slots=True)
class UsuarioAtual:
    """Quem está fazendo a requisição."""

    id: UUID
    nome: str
    email: str
    #: Nulo é quem acabou de entrar pelo SSO e ainda não recebeu papel.
    papel: Papel | None
    escopo: Escopo = Escopo()
    externo: bool = False
    acesso_expira_em: date | None = None
    ativo: bool = True

    @property
    def sem_autorizacao(self) -> bool:
        return self.papel is None

    def acesso_vencido(self, hoje: date | None = None) -> bool:
        if self.acesso_expira_em is None:
            return False
        return (hoje or _hoje_utc()) > self.acesso_expira_em

    def pode(self, bandeira: str) -> bool:
        """Lê a bandeira do papel. Sem papel, nada."""
        return self.papel is not None and bool(getattr(self.papel, bandeira))
```

- [ ] **Step 4: `app/dominio/erros.py`**

Copiar de `$rep`, encurtar as docstrings para uma frase cada e acrescentar:

```python
class SessaoAusente(NaoAutorizado):
    """Não há sessão válida. Vira 401: o front manda a pessoa entrar."""

    def __init__(self) -> None:
        super().__init__("Sessão ausente ou expirada. Entre novamente.", sobre_o_pedido=True)
```

- [ ] **Step 5: `app/configuracao.py`**

Copiar de `$rep` e aplicar:

- Retirar `mercado_lancado`, `entra_client_secret`, `leitura_orcamento_de_memoria`, `teto_do_pareamento`.
- `banco_url` padrão `postgresql+psycopg2://postgres:postgres@localhost:5434/painel_tecnologia`.
- Apagar `auth_mock_email`; `auth_mock_nome = "Pessoa de Desenvolvimento"`, `auth_mock_perfil = "plataforma"`.
- `nome_do_servico = "painel-tecnologia-api"`; `blob_contenedor = "arquivos"`.
- Acrescentar `applicationinsights_authentication_string: str | None = None`.
- Reduzir os comentários longos a uma frase, sem histórico do CRM.

- [ ] **Step 6: `app/observabilidade.py`**

Copiar de `$rep`; `NAMESPACE = "painel_tecnologia"`; `service.namespace = "portal-ti"`; trocar a chamada de `_ligar_azure_monitor` por:

```python
    argumentos: dict[str, object] = {
        "connection_string": configuracao.applicationinsights_connection_string,
        "logger_name": NAMESPACE,
        "resource_attributes": {
            "service.name": configuracao.nome_do_servico,
            "service.namespace": "portal-ti",
            "deployment.environment": configuracao.ambiente,
        },
    }
    # O recurso só aceita Entra ID; sem a credencial a ingestão é recusada.
    if "Authorization=AAD" in (configuracao.applicationinsights_authentication_string or ""):
        from app.seguranca.identidade_azure import credencial

        argumentos["credential"] = credencial()
    configure_azure_monitor(**argumentos)
```

- [ ] **Step 7: `app/seguranca/`**

```powershell
New-Item -ItemType Directory -Force "$back\app\seguranca","$back\app\dominio" | Out-Null
Copy-Item "$rep\app\seguranca\*.py" "$back\app\seguranca"
New-Item -ItemType File "$back\app\dominio\__init__.py" -ErrorAction SilentlyContinue | Out-Null
```

Alterações:

- `oidc.py`: retirar o parâmetro `client_secret`; `_credencial_do_cliente` passa a devolver só `client_assertion_type` e `client_assertion=token_para_troca()`; trocar a seção "PKCE MESMO COM CLIENT SECRET" por "PKCE protege o `code` no redirecionamento."
- `verificacao_de_producao.py`: `import os`; apagar `_sso_por_identidade_gerenciada`; trocar `_sso_sem_como_provar_quem_e` por:

```python
def _sso_sem_identidade(c: Configuracao) -> Achado | None:
    """Sem a identidade do contêiner, a troca do `code` é recusada pelo tenant."""
    if c.auth_mock or c.azure_client_id:
        return None
    return Achado(
        "AZURE_CLIENT_ID",
        "SSO ligado sem identidade gerenciada: a aplicação não prova ao tenant quem é",
        "AZURE_CLIENT_ID da identidade do contêiner, com a credencial federada",
    )


def _segredo_de_cliente_presente(_: Configuracao) -> Achado | None:
    """Este portal não tem client secret. A variável, mesmo vazia, indica deploy errado."""
    if "ENTRA_CLIENT_SECRET" not in os.environ:
        return None
    return Achado(
        "ENTRA_CLIENT_SECRET",
        "presente no ambiente, e este portal usa só credencial federada",
        "remover a variável do ambiente",
    )
```

  Em `GRAVES`, usar as duas no lugar da antiga; tirar a antiga de `AVISOS`. Trocar "App Service" por "Container App" e "`relato`" por "as respostas" nos textos.
- `protecao_http.py`: `_CAMINHOS_DE_UPLOAD: tuple[re.Pattern[str], ...] = ()` com o comentário "A rota de evidência entra aqui na etapa 4."; apagar `CAMINHOS_COMPRIMIDOS` e `CompressaoSeletivaMiddleware`.
- `identidade_azure.py`, `sessao_assinada.py`, `cache_de_autorizacao.py`, `limite_de_taxa.py`: sem mudança nesta tarefa.

- [ ] **Step 8: Portar os testes**

Copiar de `$rep\tests`: `test_oidc`, `test_sessao`, `test_cache_de_autorizacao`, `test_limite_de_taxa`, `test_protecao_http`, `test_verificacao_de_producao`, `test_politica_de_erro`, `test_observabilidade`, `test_cors_cobre_as_rotas`.

Regras de adaptação, aplicadas em toda a parte A:

| Em `$rep` | Aqui |
|---|---|
| `plataforma_edicao` | `plataforma` |
| `plataforma_leitura`, `crm_leitura` | `leitura` |
| `crm_edicao` | `responsavel` |
| `frentes`, `"frente"` | `torres`, `"torre"` |
| `pode_criar` | `registra_ativo` |
| `pode_editar_tudo` | `edita_qualquer_ficha` |
| `/api/interacoes` como rota protegida | `/api/eu` |
| `painel_reputacional` | `painel_tecnologia` |
| `entra_client_secret="s"` | remover e monkeypatch de `token_para_troca` |

- Em `test_oidc`, usar `monkeypatch.setattr("app.seguranca.identidade_azure.token_para_troca", lambda: "assercao")` e afirmar que o corpo do `POST` tem `client_assertion` e não tem `client_secret`.
- Em `test_verificacao_de_producao`, retirar o que cobre segredo como alternativa; o resto continua. Testes que mudam de comportamento por causa de `ENTRA_CLIENT_SECRET` ficam em `test_sem_segredo.py`.
- Em `test_protecao_http`, testes do middleware de compressão saem junto com ele.
- `test_cors_cobre_as_rotas` e os que importam `main` só passam na Tarefa 5; deixar para rodar lá.
- Não retirar teste por estar difícil de passar: só sai teste de coisa que saiu do produto.

- [ ] **Step 9: Rodar**

Run: `& "$back\scripts\testar.ps1" tests/test_sem_segredo.py tests/test_app_insights_com_identidade.py tests/test_oidc.py tests/test_sessao.py tests/test_cache_de_autorizacao.py tests/test_politica_de_erro.py tests/test_verificacao_de_producao.py`
Expected: PASS.

- [ ] **Step 10: Commit** com `feat: identidade, configuração sem segredo e conferência de subida`.

### Task 4: Migrations de acesso e tabelas

**Files:**
- Create: `app/banco/migrations/0001_extensoes_e_acesso.sql` … `0005_papeis_do_portal.sql`, `app/banco/__init__.py`, `app/banco/tabelas_acesso.py`, `app/banco/autoria.py`, `app/banco/gravar.py`, `tests/test_e2e_postgres.py`
- Test: `tests/test_schema_bate_com_migration.py`, `tests/test_papel_restrito.py`, `tests/test_banco_nasce_sem_dados.py`

**Interfaces:**
- Consumes: `Configuracao` (Tarefa 3).
- Produces: `conceder_acesso(alvo uuid, quem_concede uuid, codigo_do_papel text, irrestrito boolean, eh_externo boolean, expira_em date, torres text[], versao_vista timestamptz default null)`; `torre_desconhecida(torres text[])`, que a `0007` redefine; `chave_do_cadeado_de_administradores()`; `exigir_administrador_restante()`; ORM `Papel`, `Usuario`, `UsuarioEscopo`, `AcessoLog`; `URL` e fixture `sessao` em `tests/test_e2e_postgres.py`.

- [ ] **Step 1: Teste que falha**

`tests/test_banco_nasce_sem_dados.py`:

```python
"""As migrations trazem só definições do sistema: nenhum dado de negócio."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tests.test_e2e_postgres import MIGRATIONS, SERVIDOR

#: Preenchidas por migration. Toda outra tabela nasce vazia.
COM_DEFINICOES = {"papel"}
BANCO_VAZIO = "painel_tecnologia_vazio"


@pytest.fixture(scope="module")
def banco_novo():
    """Um banco só deste teste: outros testes podem ter gravado no banco comum."""
    servidor = make_url(SERVIDOR)
    administrativo = create_engine(servidor.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with administrativo.connect() as conexao:
        conexao.execute(text(f'drop database if exists "{BANCO_VAZIO}" with (force)'))
        conexao.execute(text(f'create database "{BANCO_VAZIO}"'))
    engine = create_engine(servidor.set(database=BANCO_VAZIO), isolation_level="AUTOCOMMIT")
    with engine.connect() as conexao:
        for arquivo in sorted(MIGRATIONS.glob("*.sql")):
            conexao.exec_driver_sql(arquivo.read_text(encoding="utf-8"))
    yield engine
    engine.dispose()
    with administrativo.connect() as conexao:
        conexao.execute(text(f'drop database "{BANCO_VAZIO}" with (force)'))
    administrativo.dispose()


def test_so_as_definicoes_tem_linhas(banco_novo):
    with banco_novo.connect() as conexao:
        tabelas = list(
            conexao.scalars(
                text(
                    "select table_name from information_schema.tables "
                    "where table_schema = 'public' and table_type = 'BASE TABLE'"
                )
            )
        )
        com_linhas = {
            t for t in tabelas if conexao.scalar(text(f'select count(*) from "{t}"')) > 0
        }
    assert {"papel", "usuario", "usuario_escopo", "acesso_log", "usuario_auditoria"} <= set(tabelas)
    assert com_linhas == COM_DEFINICOES


def test_os_sete_papeis_do_portal(banco_novo):
    with banco_novo.connect() as conexao:
        codigos = set(conexao.scalars(text("select codigo from papel")))
    assert codigos == {
        "leitura", "responsavel", "gestor_torre", "levantamento",
        "arquitetura", "catalogo", "plataforma",
    }
```

A cada etapa que semeia definições, a tabela nova entra em `COM_DEFINICOES`: é o que obriga a decisão a passar por este teste.

- [ ] **Step 2: `0001_extensoes_e_acesso.sql`**

```sql
-- Quem entra, o que pode e em quais torres escreve. A autenticação é só SSO.
create extension if not exists pgcrypto;
create extension if not exists citext;
create extension if not exists pg_trgm;

-- Uma coluna por bandeira: papel novo é um insert, e o padrão é não poder nada.
create table papel (
  id                            smallserial primary key,
  codigo                        text        not null unique,
  nome                          text        not null,
  le_inventario                 boolean     not null default false,
  registra_ativo                boolean     not null default false,
  edita_ficha_propria           boolean     not null default false,
  edita_ficha_da_torre          boolean     not null default false,
  edita_qualquer_ficha          boolean     not null default false,
  define_responsaveis           boolean     not null default false,
  classifica_fila               boolean     not null default false,
  decide_reclassificacao        boolean     not null default false,
  aprova_selo_de_qualquer_ficha boolean     not null default false,
  cadastra_tecnologia           boolean     not null default false,
  define_radar                  boolean     not null default false,
  aceita_excecao                boolean     not null default false,
  resolve_divergencia           boolean     not null default false,
  administra_acessos            boolean     not null default false,
  administra_dicionarios        boolean     not null default false,
  ativo                         boolean     not null default true,
  criado_em                     timestamptz not null default now()
);

create table usuario (
  id                  uuid        primary key default gen_random_uuid(),
  -- O `oid` do Entra ID identifica a pessoa; o e-mail pode mudar.
  entra_object_id     text        not null unique,
  email               citext      not null unique,
  nome                text        not null,
  ativo               boolean     not null default true,
  provisionado_em     timestamptz not null default now(),
  ultimo_acesso_em    timestamptz,
  papel_id            smallint    references papel(id),
  acesso_irrestrito   boolean     not null default false,
  externo             boolean     not null default false,
  acesso_expira_em    date,
  papel_concedido_por uuid        references usuario(id),
  -- Também é a versão usada para detectar concessão concorrente.
  papel_concedido_em  timestamptz,
  constraint externo_tem_prazo check (not externo or acesso_expira_em is not null)
);
create index idx_usuario_papel on usuario (papel_id);

comment on column usuario.acesso_irrestrito is
  'Falso e sem linha em usuario_escopo não alcança nenhuma torre.';

-- Restringe a escrita. O valor vira chave de `torre` na conferência de `conceder_acesso`.
create table usuario_escopo (
  usuario_id   uuid        not null references usuario(id) on delete cascade,
  dimensao     text        not null check (dimensao = 'torre'),
  valor        text        not null,
  concedido_em timestamptz not null default now(),
  primary key (usuario_id, dimensao, valor)
);

-- Toda tentativa de login. Só cresce, e a aplicação não altera.
create table acesso_log (
  id            bigserial   primary key,
  usuario_id    uuid        references usuario(id),
  email_tentado text,
  ocorrido_em   timestamptz not null default now(),
  ip            inet,
  resultado     text        not null check (resultado in (
                  'sucesso', 'negado_sem_papel', 'negado_vencido',
                  'negado_no_provedor', 'negado_inativo'))
);
create index acesso_log_ocorrido_em_idx on acesso_log (ocorrido_em desc);
create index idx_acesso_log_resultado on acesso_log (resultado, ocorrido_em desc);
create index idx_acesso_log_usuario on acesso_log (usuario_id, ocorrido_em desc);
```

- [ ] **Step 3: `0002_auditoria_de_acesso.sql`**

Compor a partir de `$rep\app\banco\migrations\0005_auditoria.sql`, nesta ordem:

1. Linhas 39–104 (papel `painel_auditoria`, `grant create` temporário, `revoke create` de `public` e a conferência).
2. Linhas 300–418 (`usuario_auditoria`, `registrar_mudanca_de_acesso`, `registrar_mudanca_de_escopo`, gatilhos).
3. Linha 427 (`revoke create on schema public from painel_auditoria`).

Tirar tudo de `interacao` e encurtar os comentários para uma frase. Cabeçalho: `-- Trilha da autorização por gatilho: registra a mudança venha de onde vier.`

- [ ] **Step 4: `0003_papel_da_aplicacao.sql`**

```sql
-- A conta da aplicação é restrita para limitar o estrago de uma injeção de SQL.
-- `painel_app` não tem login: quem entra nele é a identidade do back.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'painel_app') then
    create role painel_app nologin;
  end if;
end $$;

do $$
begin
  execute format('grant connect on database %I to painel_app', current_database());
end $$;

grant usage on schema public to painel_app;

grant select on papel, usuario, usuario_escopo, acesso_log, usuario_auditoria to painel_app;

-- O login cria o usuário e atualiza a identidade. Autorização só por `conceder_acesso`.
grant insert on usuario to painel_app;
grant update (nome, email, ultimo_acesso_em, ativo) on usuario to painel_app;

grant insert on acesso_log to painel_app;
grant usage, select on sequence acesso_log_id_seq to painel_app;
```

- [ ] **Step 5: `0004_ultimo_administrador.sql`**

```sql
-- `conceder_acesso` é a única escrita de autorização e nunca deixa o portal sem
-- administrador. Não é fronteira de autorização: quem tem a credencial da aplicação
-- escolhe `quem_concede`; a fronteira é `administrar_acessos`.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'painel_concessao') then
    create role painel_concessao nologin;
  end if;
  -- Quem aplica precisa poder assumir o papel para transferir a posse.
  if not (select rolsuper from pg_roles where rolname = current_user) then
    if current_setting('server_version_num')::int >= 160000 then
      execute format('grant %s to %I with set true', 'painel_concessao', current_user);
    else
      execute format('grant %s to %I', 'painel_concessao', current_user);
    end if;
  end if;
end $$;

grant usage on schema public to painel_concessao;
-- O Postgres exige CREATE do novo dono na transferência; revogado no fim do arquivo.
grant create on schema public to painel_concessao;

grant select on usuario, papel to painel_concessao;
grant update (papel_id, acesso_irrestrito, externo, acesso_expira_em, ativo,
              papel_concedido_por, papel_concedido_em)
  on usuario to painel_concessao;
grant select, insert, delete on usuario_escopo to painel_concessao;

create function chave_do_cadeado_de_administradores()
returns bigint language sql immutable as $$ select 20261106000001::bigint; $$;

create function exigir_administrador_restante()
returns void language plpgsql as $$
begin
  if not exists (
    select 1 from usuario u join papel p on p.id = u.papel_id
     where u.ativo and p.ativo and p.administra_acessos
  ) then
    raise exception
      'Esta operação deixaria o portal sem ninguém que administre acessos. Conceda o papel a outra pessoa antes.';
  end if;
end;
$$;

-- Devolve a primeira torre que não existe. A tabela `torre` nasce na 0007, que
-- redefine esta função; até lá nenhuma torre existe.
create function torre_desconhecida(torres text[])
returns text language sql stable set search_path = public as $$
  select torres[1];
$$;
revoke all on function torre_desconhecida(text[]) from public;
grant execute on function torre_desconhecida(text[]) to painel_concessao;

create function conceder_acesso(
  alvo            uuid,
  quem_concede    uuid,
  codigo_do_papel text,
  irrestrito      boolean,
  eh_externo      boolean,
  expira_em       date,
  torres          text[],
  -- Nulo afirma "vi esta pessoa sem concessão"; não é curinga.
  versao_vista    timestamptz default null
)
returns void
language plpgsql
security definer
set search_path = public
as $$
declare
  id_do_papel          smallint;
  desconhecida         text;
  versao_atual         timestamptz;
  alvo_administra_hoje boolean := false;
  pode_tirar_admin     boolean := false;
begin
  if quem_concede is null then
    raise exception 'Concessão exige um autor.';
  end if;

  if alvo = quem_concede then
    raise exception 'Ninguém altera o próprio acesso.';
  end if;

  if not exists (
    select 1 from usuario u join papel p on p.id = u.papel_id
     where u.id = quem_concede and u.ativo and p.administra_acessos
  ) then
    raise exception 'Quem concede precisa administrar acessos.';
  end if;

  select coalesce((
    select p.administra_acessos
      from usuario u join papel p on p.id = u.papel_id
     where u.id = alvo and u.ativo and p.ativo
  ), false) into alvo_administra_hoje;

  -- `try`, e antes do `for update`: esperar o cadeado segurando linhas cria deadlock.
  if alvo_administra_hoje then
    if not pg_try_advisory_xact_lock(chave_do_cadeado_de_administradores()) then
      raise exception 'Outra alteração de acesso está em andamento. Tente de novo em instantes.';
    end if;
  end if;

  -- A trava faz a conferência de versão valer sob concorrência.
  select papel_concedido_em into versao_atual from usuario where id = alvo for update;
  if not found then
    raise exception 'Usuário não encontrado.';
  end if;

  if versao_atual is distinct from versao_vista then
    raise exception 'O acesso desta pessoa mudou enquanto o formulário estava aberto. Recarregue e refaça.';
  end if;

  if codigo_do_papel is null then
    -- Revogar limpa tudo: o alcance antigo não volta com um papel novo.
    id_do_papel := null;
    irrestrito  := false;
    eh_externo  := false;
    expira_em   := null;
    torres      := '{}';
  else
    select id into id_do_papel from papel where codigo = codigo_do_papel and ativo;
    if id_do_papel is null then
      raise exception 'Papel desconhecido ou inativo: %', codigo_do_papel;
    end if;

    if eh_externo and expira_em is null then
      raise exception 'Acesso externo exige prazo.';
    end if;

    if irrestrito and eh_externo then
      raise exception 'Acesso irrestrito não se combina com acesso externo.';
    end if;

    if not irrestrito and cardinality(coalesce(torres, '{}')) > 0 then
      desconhecida := torre_desconhecida(torres);
      if desconhecida is not null then
        raise exception 'Torre desconhecida: %', desconhecida;
      end if;
    end if;
  end if;

  pode_tirar_admin := alvo_administra_hoje and not coalesce(
    (select p.administra_acessos from papel p where p.id = id_do_papel), false
  );

  -- Local à transação: é o autor que os gatilhos de auditoria leem.
  perform set_config('painel.usuario_id', quem_concede::text, true);

  update usuario
     set papel_id            = id_do_papel,
         acesso_irrestrito   = irrestrito,
         externo             = eh_externo,
         acesso_expira_em    = expira_em,
         papel_concedido_por = quem_concede,
         -- `clock_timestamp`: duas concessões na mesma transação precisam mudar a versão.
         papel_concedido_em  = clock_timestamp()
   where id = alvo;

  delete from usuario_escopo where usuario_id = alvo;

  if id_do_papel is not null and not irrestrito then
    insert into usuario_escopo (usuario_id, dimensao, valor)
    select alvo, 'torre', unnest(coalesce(torres, '{}'));
  end if;

  if pode_tirar_admin then
    perform exigir_administrador_restante();
  end if;
end;
$$;

alter function conceder_acesso(uuid, uuid, text, boolean, boolean, date, text[], timestamptz)
  owner to painel_concessao;
revoke all on function conceder_acesso(uuid, uuid, text, boolean, boolean, date, text[], timestamptz)
  from public;
grant execute on function conceder_acesso(uuid, uuid, text, boolean, boolean, date, text[], timestamptz)
  to painel_app;
grant execute on function chave_do_cadeado_de_administradores() to painel_app, painel_concessao;
grant execute on function exigir_administrador_restante() to painel_app, painel_concessao;

revoke create on schema public from painel_concessao;
```

- [ ] **Step 6: `0005_papeis_do_portal.sql`**

```sql
-- Os sete papéis de partida. Quem levanta não certifica o próprio levantamento.
insert into papel (codigo, nome, le_inventario, registra_ativo, edita_ficha_propria,
                   edita_ficha_da_torre, edita_qualquer_ficha, define_responsaveis,
                   classifica_fila, decide_reclassificacao, aprova_selo_de_qualquer_ficha,
                   cadastra_tecnologia, define_radar, aceita_excecao, resolve_divergencia,
                   administra_acessos, administra_dicionarios) values
  ('leitura',      'Leitura',
   true,  false, false, false, false, false, false, false, false, false, false, false, false, false, false),
  ('responsavel',  'Responsável',
   true,  true,  true,  false, false, false, false, false, false, false, false, false, true,  false, false),
  ('gestor_torre', 'Gestor de torre',
   true,  true,  true,  true,  false, true,  false, false, false, false, false, false, true,  false, false),
  ('levantamento', 'Levantamento',
   true,  true,  true,  false, true,  true,  true,  false, false, false, false, false, true,  false, false),
  ('arquitetura',  'Arquitetura',
   true,  false, false, false, false, false, true,  true,  false, false, true,  true,  false, false, false),
  ('catalogo',     'Catálogo',
   true,  false, false, false, false, false, false, false, false, true,  false, false, false, false, false),
  ('plataforma',   'Plataforma',
   true,  true,  true,  true,  true,  true,  true,  true,  true,  true,  true,  true,  true,  true,  true);
```

- [ ] **Step 7: ORM e apoio**

```powershell
New-Item -ItemType File "$back\app\banco\__init__.py" -ErrorAction SilentlyContinue | Out-Null
Copy-Item "$rep\app\banco\autoria.py","$rep\app\banco\gravar.py" "$back\app\banco"
```

`app/banco/tabelas_acesso.py`: copiar de `$rep`; em `Papel`, trocar as bandeiras pelas 15 da Step 2, cada uma `Mapped[bool] = mapped_column(Boolean, default=False)`; em `Usuario`, retirar `acesso_sensivel`; em `UsuarioEscopo`, a docstring vira "Torres em que a pessoa escreve."

`tests/test_e2e_postgres.py` (reduzido):

```python
"""Prepara o banco de teste. Sem banco, os módulos pulam, ou falham se ele for exigido."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

SERVIDOR = os.environ.get(
    "BANCO_URL_TESTE",
    "postgresql+psycopg2://postgres:postgres@localhost:5434/painel_tecnologia",
)
BANCO_DE_TESTE = "painel_tecnologia_teste"
MIGRATIONS = Path(__file__).resolve().parents[1] / "app/banco/migrations"


def _preparar_banco_de_teste() -> str:
    url_servidor = make_url(SERVIDOR)
    administrativo = create_engine(
        url_servidor.set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    with administrativo.connect() as conexao:
        conexao.execute(text(f'drop database if exists "{BANCO_DE_TESTE}" with (force)'))
        conexao.execute(text(f'create database "{BANCO_DE_TESTE}"'))
    administrativo.dispose()

    url_teste = url_servidor.set(database=BANCO_DE_TESTE)
    engine = create_engine(url_teste, isolation_level="AUTOCOMMIT")
    with engine.connect() as conexao:
        for arquivo in sorted(MIGRATIONS.glob("*.sql")):
            conexao.exec_driver_sql(arquivo.read_text(encoding="utf-8"))
    engine.dispose()
    return url_teste.render_as_string(hide_password=False)


try:
    URL = _preparar_banco_de_teste()
    _engine = create_engine(URL, pool_pre_ping=True)
except Exception as erro:  # qualquer falha aqui significa "sem banco"
    # Um pulo silencioso esconderia justamente os testes de banco.
    if os.environ.get("EXIGIR_BANCO_NOS_TESTES"):
        raise
    pytest.skip(f"Postgres indisponível em {SERVIDOR}: {erro}", allow_module_level=True)


@pytest.fixture
def sessao():
    """Cada teste roda numa transação desfeita ao final."""
    conexao = _engine.connect()
    transacao = conexao.begin()
    sessao = Session(bind=conexao, expire_on_commit=False)
    try:
        yield sessao
    finally:
        sessao.close()
        transacao.rollback()
        conexao.close()
```

`exec_driver_sql` evita que `:` em SQL vire parâmetro e aplica o arquivo como o `migrar.py` da infra. Como o módulo pode ser importado por vários testes, a preparação acontece uma vez só, na primeira importação.

- [ ] **Step 8: Portar `test_schema_bate_com_migration` e `test_papel_restrito`**

- `test_schema_bate_com_migration`: copiar. Trocar as importações de tabelas por `app.banco.tabelas_acesso`. Nos três testes marcados (`test_toda_chave_estrangeira_do_ddl_esta_declarada_no_orm`, `test_o_leitor_de_chaves_encontra_o_que_deve`, `test_dois_indices_nao_disputam_o_mesmo_nome`), trocar exemplos do CRM por tabelas de acesso.
- `test_papel_restrito`: copiar. Manter os 7 testes sem CRM e, adaptando, `test_nao_adultera_a_trilha_de_auditoria`, `test_nao_escala_o_proprio_privilegio`, `test_nao_cria_nem_derruba_estrutura`, `test_papel_da_aplicacao_executa_a_funcao_de_concessao`, `test_funcao_nao_e_executavel_por_public`, `test_nenhuma_trilha_e_gravavel_pela_aplicacao`. `test_funcao_recusa_frente_inexistente` vira `test_funcao_recusa_torre_inexistente`. Os demais marcados são do CRM ou da camada sensível e saem. Acrescentar:

```python
def test_toda_tabela_e_legivel_pela_aplicacao(sessao):
    """Tabela sem `select` para `painel_app` só quebraria no ambiente implantado."""
    sem_direito = sessao.scalars(
        text(
            "select table_name from information_schema.tables "
            "where table_schema = 'public' and table_type = 'BASE TABLE' "
            "and not has_table_privilege('painel_app', quote_ident(table_name), 'SELECT')"
        )
    ).all()
    assert sem_direito == []


def test_painel_app_nao_escreve_em_papel_nem_em_escopo(sessao):
    for tabela in ("papel", "usuario_escopo"):
        for direito in ("INSERT", "UPDATE", "DELETE"):
            assert not sessao.scalar(
                text("select has_table_privilege('painel_app', :t, :d)"),
                {"t": tabela, "d": direito},
            )
```

- [ ] **Step 9: Rodar, com superusuário e com conta comum**

```powershell
& "$back\scripts\testar.ps1" tests/test_banco_nasce_sem_dados.py tests/test_schema_bate_com_migration.py tests/test_papel_restrito.py
docker run -d --name pg-comum -e POSTGRES_PASSWORD=postgres -v "$back\app\banco\migrations:/migrations:ro" postgres:17-alpine
```

Quando o banco responder, aplicar como conta comum, porque superusuário esconde falha de posse:

```powershell
docker exec pg-comum psql -U postgres -c "create role aplicador login createrole createdb password 'aplicador'" -c "create database alvo owner aplicador"
docker exec -e PGPASSWORD=aplicador pg-comum sh -c "for f in /migrations/*.sql; do psql -h 127.0.0.1 -U aplicador -d alvo -q -v ON_ERROR_STOP=1 -f `$f || exit 1; done"
docker exec -e PGPASSWORD=aplicador pg-comum psql -h 127.0.0.1 -U aplicador -d alvo -tAc "select string_agg(distinct proowner::regrole::text, ',' order by proowner::regrole::text) from pg_proc p join pg_namespace n on n.oid=p.pronamespace where n.nspname='public' and p.prosecdef"
docker rm -f pg-comum
```

Expected: testes PASS; aplicação sem erro; donos `painel_auditoria,painel_concessao`.

- [ ] **Step 10: Commit** com `feat: migrations de acesso, papéis do portal e papel restrito da aplicação`.

### Task 5: Casos de uso, rotas de acesso e aplicação

**Files:**
- Create: `app/casos_de_uso/__init__.py`, `provisionar_usuario.py`, `registrar_acesso.py`, `administrar_acessos.py`; `app/api/__init__.py`, `app/api/erros.py`, `app/api/dependencias.py`, `app/api/acesso.py`; `main.py`
- Test: `tests/test_acesso_http.py`, `tests/test_administrar_acessos.py`, `tests/test_recusa_de_login.py`, `tests/test_desativar_conta.py`, `tests/test_autorizacao.py`, `tests/test_cors_cobre_as_rotas.py`, `tests/test_erros_saem_em_portugues.py`, `tests/test_as_camadas_sao_respeitadas.py`, `tests/test_os_comandos_sao_pontos_de_entrada.py`, `tests/varredura_de_imports.py`

**Interfaces:**
- Consumes: `Papel`, `Escopo`, `UsuarioAtual`, `SessaoAusente`, `conceder_acesso`.
- Produces: `UsuarioLogado`, `exigir_bandeira(nome)`; `GET /api/eu` → `{id, nome, email, papel: {codigo, nome} | null, bandeiras: {<bandeira>: bool}, escopo: {irrestrito: bool, torres: [str]}, externo, acesso_expira_em, csrf, pessoa_id}`; `criar_app()`, `app`.

- [ ] **Step 1: Testes que falham**

`tests/test_erros_saem_em_portugues.py`:

```python
"""Todo erro sai com `detalhe`: é o único campo que o front lê."""

from fastapi.testclient import TestClient
from pydantic import BaseModel

from main import criar_app


class Corpo(BaseModel):
    nome: str


app = criar_app()


@app.post("/api/_teste_validacao", include_in_schema=False)
def _rota(corpo: Corpo) -> dict[str, str]:
    return {"nome": corpo.nome}


cliente = TestClient(app)


def test_rota_inexistente_tem_detalhe():
    resposta = cliente.get("/api/nao-existe")
    assert resposta.status_code == 404
    assert "detalhe" in resposta.json() and "detail" not in resposta.json()


def test_validacao_tem_detalhe_e_campo():
    resposta = cliente.post("/api/_teste_validacao", json={})
    assert resposta.status_code == 422
    corpo = resposta.json()
    assert corpo["campo"] == "nome"
    assert corpo["detalhe"]
    assert "detail" not in corpo


def test_sso_desligado_tem_detalhe():
    resposta = cliente.get("/api/auth/login", follow_redirects=False)
    assert resposta.status_code == 503
    assert "SSO" in resposta.json()["detalhe"]
```

Em `tests/test_acesso_http.py` (portado na Step 6), acrescentar:

```python
def test_sem_sessao_e_401(cliente):
    resposta = cliente.get("/api/eu")
    assert resposta.status_code == 401
    assert resposta.json()["detalhe"] == "Sessão ausente ou expirada. Entre novamente."


def test_eu_traz_bandeiras_escopo_e_csrf(cliente, usuario):
    cliente.cookies.set(sessao_assinada.NOME_DO_COOKIE, cookie_de(usuario.id))
    corpo = cliente.get("/api/eu").json()
    assert corpo["papel"]["codigo"] == "plataforma"
    assert corpo["bandeiras"]["administra_acessos"] is True
    assert corpo["escopo"] == {"irrestrito": True, "torres": []}
    assert corpo["csrf"]
    assert corpo["pessoa_id"] is None
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `& "$back\scripts\testar.ps1" tests/test_erros_saem_em_portugues.py`
Expected: FAIL em coleta, sem `main`.

- [ ] **Step 3: Casos de uso**

Copiar os três de `$rep` e alterar:

- `provisionar_usuario.py`: `_papel_de` monta `Papel` com `**{b: getattr(registro, b) for b in BANDEIRAS}`; `_escopo_de` usa `Escopo(irrestrito=False, torres=frozenset(v for d, v in linhas if d == "torre"))`; `_montar` sem `acesso_sensivel`; docstring com "`app/casos_de_uso/registrar_acesso.py`" no lugar de `aplicacao/`.
- `registrar_acesso.py`: sem mudança de código.
- `administrar_acessos.py`: em `Concessao` e `LinhaDeAcesso`, tirar `sensivel`, `frentes` e `unidades` e acrescentar `torres: tuple[str, ...] = ()`; a chamada vira:

```python
sessao.execute(
    text(
        "select conceder_acesso("
        ":alvo, :quem, :papel, :irrestrito, :externo, :expira, :torres, :versao)"
    ),
    {
        "alvo": alvo,
        "quem": solicitante.id,
        "papel": concessao.papel,
        "irrestrito": concessao.acesso_irrestrito,
        "externo": concessao.externo,
        "expira": concessao.expira_em,
        "torres": list(concessao.torres),
        "versao": concessao.versao_vista,
    },
)
```

  Em `listar`, `torres=tuple(sorted(escopos.get(pessoa.id, {}).get("torre", [])))`. Mensagens: "coordenação" vira "quem administra o portal". Comentário de `definir_situacao` sem citar `interacao`.

- [ ] **Step 4: `app/api/dependencias.py`**

Copiar de `$rep`, mantendo `oid_do_mock`, `METODOS_SEGUROS`, `CABECALHO_CSRF`, `_exigir_csrf`, `_usuario_provisionado`, `_da_sessao`, `obter_usuario_atual`, `_exigir_autorizacao_valida`, `UsuarioLogado`, `cache_de_autorizacao`, `_registro_por_usuario`, `_consumir_limite`. Apagar `exigir_escrita`, `exigir_diretorio`, `exigir_administracao_de_cadastros`, `exigir_portal_*` e os aliases deles. Em `_da_sessao`, os dois casos de sessão inválida viram `raise SessaoAusente()`. Acrescentar:

```python
def exigir_bandeira(bandeira: str) -> Callable[[UsuarioAtual], UsuarioAtual]:
    """Dependência que barra quem não tem a bandeira do papel."""

    def _exigir(usuario: UsuarioLogado) -> UsuarioAtual:
        if not usuario.pode(bandeira):
            raise NaoAutorizado(
                f"Seu perfil não tem a permissão {bandeira}. Fale com quem administra o portal."
            )
        return usuario

    return _exigir
```

As mensagens "coordenação do painel" viram "quem administra o portal".

Em `_usuario_provisionado`, derivar o e-mail do papel, porque `usuario.email` é único e cada papel do mock é uma linha:

```python
    perfil = configuracao.auth_mock_perfil
    usuario = provisionar(
        sessao,
        entra_object_id=oid_do_mock(perfil),
        email=f"{perfil}@exemplo.invalid",
        nome=configuracao.auth_mock_nome,
        papel_inicial=Perfil(perfil),
    )
```

Teste, em `tests/test_acesso_http.py`:

```python
@pytest.mark.parametrize("perfil", [p.value for p in Perfil])
def test_o_mock_entra_com_cada_papel(sessao, perfil):
    app.dependency_overrides[obter_sessao] = lambda: sessao
    app.dependency_overrides[obter_configuracao] = lambda: Configuracao(
        _env_file=None, auth_mock=True, auth_mock_perfil=perfil
    )
    try:
        corpo = TestClient(app).get("/api/eu").json()
    finally:
        app.dependency_overrides.clear()
    assert corpo["papel"]["codigo"] == perfil
```

- [ ] **Step 5: `app/api/erros.py`, `app/api/acesso.py` e `main.py`**

`erros.py`: copiar de `$rep`; em `_STATUS_POR_ERRO`, colocar `(SessaoAusente, 401)` **antes** de `NaoAutorizado`, porque ele herda dela; acrescentar ao fim de `registrar_tratadores`:

```python
    async def tratar_http(requisicao: Request, erro: Exception) -> JSONResponse:
        assert isinstance(erro, StarletteHTTPException)
        return JSONResponse(
            status_code=erro.status_code,
            content={"detalhe": _texto_http(erro), "referencia": _referencia()},
            headers=erro.headers,
        )

    app.add_exception_handler(StarletteHTTPException, tratar_http)

    async def tratar_validacao(requisicao: Request, erro: Exception) -> JSONResponse:
        assert isinstance(erro, RequestValidationError)
        primeiro = erro.errors()[0] if erro.errors() else {}
        caminho = [str(p) for p in primeiro.get("loc", ()) if p not in ("body", "query", "path")]
        return JSONResponse(
            status_code=422,
            content={
                "detalhe": "Confira os dados enviados.",
                "campo": ".".join(caminho) or None,
                "referencia": _referencia(),
            },
        )

    app.add_exception_handler(RequestValidationError, tratar_validacao)
```

```python
def _texto_http(erro: StarletteHTTPException) -> str:
    """Frase de quem levantou, ou uma padrão: o `Not Found` do framework não é para gente."""
    if erro.status_code == 404:
        return NaoEncontrado.PUBLICA
    return str(erro.detail)
```

Imports: `from fastapi.exceptions import RequestValidationError`, `from starlette.exceptions import HTTPException as StarletteHTTPException`.

`acesso.py`: copiar de `$rep` e alterar:

- `cliente_entra`: chave de 3 campos, sem `client_secret`; `_clientes: dict[tuple[str, str, str], ClienteEntraId]`.
- Remover `PapelSaida`; `EuSaida` passa a ser:

```python
class PapelSaida(BaseModel):
    codigo: str
    nome: str


class EscopoSaida(BaseModel):
    irrestrito: bool
    torres: list[str]


class EuSaida(BaseModel):
    id: str
    nome: str
    email: str
    papel: PapelSaida | None
    bandeiras: dict[str, bool]
    escopo: EscopoSaida
    externo: bool
    acesso_expira_em: str | None
    #: O front devolve em `X-CSRF-Token` a cada escrita. Vazio no `AUTH_MOCK`.
    csrf: str
    #: A pessoa ligada a este usuário. A tabela `pessoa` entra na etapa 1.
    pessoa_id: str | None = None
```

- Corpo de `eu` com `papel=PapelSaida(codigo=..., nome=...) if usuario.papel else None`, `bandeiras={b: usuario.pode(b) for b in BANDEIRAS}`, `escopo=EscopoSaida(irrestrito=usuario.escopo.irrestrito, torres=sorted(usuario.escopo.torres))`, `csrf=token`.
- `AcessoSaida`, `ConcessaoEntrada`: tirar `sensivel`, `frentes` e `unidades`; acrescentar `torres: list[str]`.
- `PapelDisponivel`: `codigo`, `nome`, `bandeiras: dict[str, bool]`.
- Comentários enxutos.

`main.py`:

```python
"""Ponto de entrada da API: uvicorn main:app --reload"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import acesso
from app.api.erros import registrar_tratadores

# O SQLAlchemy só resolve chaves entre módulos depois de todas as tabelas importadas.
from app.banco import tabelas_acesso  # noqa: F401
from app.configuracao import obter_configuracao
from app.observabilidade import configurar_observabilidade
from app.seguranca.limite_de_taxa import LimiteDeTaxaMiddleware, RegistroDeBaldes
from app.seguranca.protecao_http import CabecalhosDeSegurancaMiddleware, LimiteDeCorpoMiddleware
from app.seguranca.verificacao_de_producao import conferir


def criar_app() -> FastAPI:
    configuracao = obter_configuracao()
    conferir(configuracao)

    docs = configuracao.docs_publicos and not configuracao.producao
    app = FastAPI(
        title="Portal de TI · Mapa de Tecnologia",
        version="0.1.0",
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        # O front gera o cliente daqui (`pnpm gen:api`). Passa pelo proxy só de `/api`.
        openapi_url="/api/openapi.json" if docs else None,
    )

    # `add_middleware` empilha: o último registrado é o mais externo. De fora para dentro:
    # cabeçalhos, CORS, observabilidade, limite de taxa, limite de corpo, rotas.
    app.add_middleware(LimiteDeCorpoMiddleware, maximo=configuracao.tamanho_maximo_do_corpo)
    if configuracao.limite_de_taxa_ligado:
        app.add_middleware(
            LimiteDeTaxaMiddleware,
            registro=RegistroDeBaldes(
                capacidade=configuracao.limite_por_ip_capacidade,
                por_segundo=configuracao.limite_por_ip_por_segundo,
            ),
            proxies_confiaveis=configuracao.proxies_confiaveis,
        )
    configurar_observabilidade(app, configuracao)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=configuracao.origens_permitidas,
        allow_credentials=True,
        allow_methods=configuracao.metodos_permitidos,
        allow_headers=configuracao.cabecalhos_permitidos,
    )
    app.add_middleware(
        CabecalhosDeSegurancaMiddleware,
        hsts_ligado=configuracao.hsts_ligado,
        hsts_max_age=configuracao.hsts_max_age,
        hsts_incluir_subdominios=configuracao.hsts_incluir_subdominios,
    )

    registrar_tratadores(app)
    app.include_router(acesso.rotas)

    @app.get("/api/saude", tags=["plataforma"])
    def saude() -> dict[str, str]:
        return {"situacao": "ok", "ambiente": configuracao.ambiente}

    return app


app = criar_app()
```

Conferir que `configuracao.tamanho_maximo_do_corpo` continua existindo e que `.dockerignore` não exclui `app/banco/migrations`.

- [ ] **Step 6: Portar os testes**

- Copiar `test_acesso_http`, `test_administrar_acessos`, `test_recusa_de_login`, `test_desativar_conta`, `test_autorizacao`, `test_cors_cobre_as_rotas`, `test_token_no_lugar_da_senha`, `test_sessao_do_pedido`, `test_as_camadas_sao_respeitadas`, `test_os_comandos_sao_pontos_de_entrada`, `tests/varredura_de_imports.py`. Aplicar a tabela da Tarefa 3.
- Sem sessão esperava 403; agora, 401. Isso afeta `test_acesso_http` (linhas 113, 121, 131, 219, 249 e 275 de `$rep`) e os casos equivalentes de `test_recusa_de_login` e `test_desativar_conta`. CSRF ausente continua 403.
- `configuracao_real` sem `entra_client_secret`, com `azure_client_id="id-back"`.
- `test_autorizacao`: retirar os 8 testes marcados (`Recorte` e agenda sensível). Eles voltam, para torre, nas etapas 3 e 9.
- `test_administrar_acessos`: com a tabela `torre` só na etapa 1, os testes que concedem torre real mudam assim: `test_concede_papel_e_escopo` passa a conceder `acesso_irrestrito=True`; `test_a_concessao_substitui_em_vez_de_somar`, `test_escopo_concedido_e_removido_aparecem_na_trilha`, `test_revogar_apaga_escopo_e_prazo` e `test_escopo_antigo_nao_ressuscita` vão para a etapa 1 (citar no PR). Acrescentar:

```python
def test_nesta_etapa_toda_torre_e_desconhecida(sessao, administrador, alvo):
    with pytest.raises(RegraViolada, match="Torre desconhecida"):
        administrar_acessos.conceder(
            sessao,
            alvo=alvo.id,
            concessao=administrar_acessos.Concessao(
                papel="gestor_torre", torres=("qualquer",), versao_vista=None
            ),
            solicitante=administrador,
        )
```

- `test_as_camadas_sao_respeitadas`: adaptar `test_a_varredura_reconhece_as_SEIS_formas_de_importar` aos módulos daqui. `test_os_comandos_sao_pontos_de_entrada`: sem `app/comandos` nesta etapa, os testes que exigem o pacote ficam `pytest.mark.skip(reason="app/comandos nasce na etapa 3")` e o motivo aparece no `-rs`.

- [ ] **Step 7: Rodar a suíte inteira**

Run: `& "$back\scripts\testar.ps1"`
Expected: todos PASS; os únicos skips são os de `app/comandos`. Anotar o total para o PR.

- [ ] **Step 8: Commit** com `feat: rotas de acesso, sessão com 401 e erros sempre com detalhe`.

### Task 6: Banco sob carga e Blob

**Files:**
- Modify: `app/banco/sessao.py`, `app/api/erros.py`
- Create: `app/armazenamento/__init__.py`, `app/armazenamento/blob.py`
- Test: `tests/test_banco_sob_carga.py`, `tests/test_arquivo_no_blob.py`

**Interfaces:**
- Consumes: `registrar_tratadores`.
- Produces: `obter_engine()` com pool explícito; 503 quando o pool esgota; `blob.caminho_da_evidencia(*, ativo_id: UUID, pergunta_id: str, dia: date, arquivo_id: UUID, nome: str) -> str`; `guardar`, `ler`, `apagar`, `ligado`.

- [ ] **Step 1: Testes que falham**

```python
"""O pico não pode virar 500 nem esgotar as conexões do banco."""

from fastapi.testclient import TestClient
from sqlalchemy.exc import TimeoutError as TempoEsgotadoNoPool

from app.banco.sessao import MAXIMO_EXTRA, TAMANHO_DO_POOL, argumentos_do_engine
from main import criar_app


def test_o_pool_tem_teto_explicito():
    argumentos = argumentos_do_engine()
    assert argumentos["pool_size"] == TAMANHO_DO_POOL
    assert argumentos["max_overflow"] == MAXIMO_EXTRA
    assert argumentos["pool_timeout"] <= 10


def test_consultas_presas_sao_cortadas_pelo_banco():
    opcoes = argumentos_do_engine()["connect_args"]["options"]
    assert "statement_timeout=30000" in opcoes
    assert "idle_in_transaction_session_timeout=30000" in opcoes


def test_pool_esgotado_vira_503():
    app = criar_app()

    @app.get("/api/_teste_pool", include_in_schema=False)
    def _rota() -> None:
        raise TempoEsgotadoNoPool("pool cheio")

    resposta = TestClient(app, raise_server_exceptions=False).get("/api/_teste_pool")
    assert resposta.status_code == 503
    assert resposta.headers["retry-after"] == "5"
    assert "Muitos acessos" in resposta.json()["detalhe"]
```

`test_arquivo_no_blob`: copiar de `$rep`; manter os 13 sem CRM; adaptar `test_dois_arquivos_de_mesmo_nome_nao_se_sobrescrevem`, `test_o_nome_perde_acento_espaco_e_parentese` e `test_nome_que_vira_nada_ainda_produz_um_caminho` a `caminho_da_evidencia`; os de rota de upload voltam na etapa 4. Acrescentar:

```python
def test_a_evidencia_fica_na_arvore_do_ativo():
    ativo, arquivo = uuid4(), uuid4()
    assert blob.caminho_da_evidencia(
        ativo_id=ativo, pergunta_id="o3", dia=date(2026, 11, 6), arquivo_id=arquivo, nome="SOC 2 (2026).pdf"
    ) == f"ativos/{ativo}/evidencias/o3/2026-11-06-{arquivo}-SOC_2_2026.pdf"
```

O final do nome segue o que `_sem_acento_nem_surpresa` já faz; ajustar o esperado ao comportamento copiado sem mudar a função.

- [ ] **Step 2: Rodar e ver falhar**

Run: `& "$back\scripts\testar.ps1" tests/test_banco_sob_carga.py`
Expected: FAIL, `ImportError: MAXIMO_EXTRA`.

- [ ] **Step 3: Implementar**

`app/banco/sessao.py`: copiar de `$rep`, com comentários enxutos, e:

```python
#: Teto por réplica: `--workers 1`, no máximo 2 réplicas, logo até 20 conexões no B1ms.
TAMANHO_DO_POOL = 5
MAXIMO_EXTRA = 5


def argumentos_do_engine() -> dict[str, object]:
    return {
        "pool_size": TAMANHO_DO_POOL,
        "max_overflow": MAXIMO_EXTRA,
        # Falha rápido no pico: melhor um 503 claro do que a tela presa.
        "pool_timeout": 10,
        "pool_pre_ping": True,
        "pool_recycle": 1800,
        "connect_args": {
            "options": "-c statement_timeout=30000 -c idle_in_transaction_session_timeout=30000"
        },
    }
```

`create_engine(configuracao.banco_url, echo=configuracao.banco_echo, future=True, **argumentos_do_engine())`.

`app/api/erros.py`, em `registrar_tratadores`:

```python
    async def tratar_pool_esgotado(requisicao: Request, erro: Exception) -> JSONResponse:
        logger.error("Pool de conexões esgotado em %s", requisicao.url.path, extra={"evento": "pool_esgotado"})
        return JSONResponse(
            status_code=503,
            content={"detalhe": "Muitos acessos neste momento. Tente de novo em instantes.", "referencia": _referencia()},
            headers={"Retry-After": "5"},
        )

    app.add_exception_handler(TempoEsgotadoNoPool, tratar_pool_esgotado)
```

Import: `from sqlalchemy.exc import TimeoutError as TempoEsgotadoNoPool`. Esse import fica na camada `api`, que pode conhecer a infraestrutura.

`app/armazenamento/blob.py`: copiar de `$rep`. Apagar `caminho_do_arquivo`, `caminho_da_consulta`, `caminho_da_referencia`, `caminho_da_planilha`, `caminho_da_planilha_em_partes`, `caminho_dos_bonds_em_partes`, `guardar_parte`, `juntar_partes`, `_id_do_bloco`. Docstring do módulo: "Evidências e anexos da ficha, no Blob. O Azurite local fala a mesma API." Acrescentar:

```python
def caminho_da_evidencia(
    *, ativo_id: UUID, pergunta_id: str, dia: date, arquivo_id: UUID, nome: str
) -> str:
    """ativos/<ativo>/evidencias/<pergunta>/<aaaa-mm-dd>-<arquivo>-<nome>"""
    seguro = _sem_acento_nem_surpresa(nome)
    return f"ativos/{ativo_id}/evidencias/{pergunta_id}/{dia.isoformat()}-{arquivo_id}-{seguro}"
```

- [ ] **Step 4: Rodar**

Run: `& "$back\scripts\testar.ps1" tests/test_banco_sob_carga.py tests/test_arquivo_no_blob.py tests/test_token_no_lugar_da_senha.py tests/test_sessao_do_pedido.py`
Expected: PASS.

- [ ] **Step 5: Commit** com `feat: pool com teto, 503 no pico e Blob só com evidências`.

### Task 7: Limite por IP e primeira medição de carga

**Files:**
- Modify: `app/configuracao.py`
- Create: `carga/uma_rota.js`
- Test: `tests/test_limite_de_taxa.py`

**Interfaces:**
- Produces: `PICO_DE_PESSOAS = 200` e `REQUISICOES_POR_PESSOA_POR_SEGUNDO = 1 / 3` em `configuracao.py`.

- [ ] **Step 1: Teste que falha**

Em `tests/test_limite_de_taxa.py`:

```python
def test_o_teto_por_ip_comporta_o_pico():
    """Todos podem sair pelo mesmo IP; o balde por IP não pode barrar o pico."""
    padrao = Configuracao(_env_file=None)
    pico = PICO_DE_PESSOAS * REQUISICOES_POR_PESSOA_POR_SEGUNDO
    assert padrao.limite_por_ip_por_segundo >= pico
    assert padrao.limite_por_ip_capacidade >= pico * 10  # dez segundos de rajada
```

Run: `& "$back\scripts\testar.ps1" tests/test_limite_de_taxa.py`
Expected: FAIL, porque os nomes não existem e o padrão atual é 40 por segundo.

- [ ] **Step 2: Implementar**

```python
#: O requisito de pico. A premissa de uso está no spec, §12.
PICO_DE_PESSOAS = 200
REQUISICOES_POR_PESSOA_POR_SEGUNDO = 1 / 3
```

`limite_por_ip_capacidade: float = 1000.0` e `limite_por_ip_por_segundo: float = 100.0`. Atualizar os números no `.env.example`. O limite por usuário fica como está: é ele quem contém o abuso.

- [ ] **Step 3: Script de medição**

`carga/uma_rota.js`:

```javascript
// Mede a capacidade do contêiner com a meta do spec §12. Não é o teste da etapa 9.
import http from 'k6/http';
import { check, sleep } from 'k6';

export const options = {
  stages: [
    { duration: '1m', target: 200 },
    { duration: '3m', target: 200 },
    { duration: '30s', target: 0 },
  ],
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<800'],
  },
};

export default function () {
  const resposta = http.get(`${__ENV.ALVO}/api/eu`);
  check(resposta, { 'status 200': (r) => r.status === 200 });
  sleep(3);
}
```

- [ ] **Step 4: Medir com os limites da infra**

```powershell
docker build -t backend-portal-ti:local $back
docker run -d --name api-carga --network portal-ti_default --cpus 0.25 --memory 512m -p 8000:8000 `
  -e BANCO_URL="postgresql+psycopg2://postgres:postgres@portal-ti-banco:5432/painel_tecnologia" `
  -e AUTH_MOCK=true -e AUTH_MOCK_PERFIL=plataforma -e LIMITE_DE_TAXA_LIGADO=false `
  -e SESSAO_SECRETA=medicao-local-com-mais-de-32-caracteres backend-portal-ti:local
docker run --rm --network portal-ti_default -e ALVO=http://api-carga:8000 -v "$back\carga:/carga:ro" grafana/k6:0.54.0 run /carga/uma_rota.js
docker rm -f api-carga
```

`LIMITE_DE_TAXA_LIGADO=false` só aqui: com o mock, todos são o mesmo usuário, e o balde por usuário mediria o limite, não a capacidade.

Expected: anotar p95, taxa de erro e requisições por segundo para o PR. **Uma réplica não atingir a meta não bloqueia esta etapa**: é informação para a decisão de infra da etapa 11, e vai para a T9 de `PENDENCIAS.md` com o número medido.

- [ ] **Step 5: Commit** com `feat: limite por IP para o pico de 200 pessoas e medição de capacidade`.

### Task 8: CI, imagem, pipeline inativo e documentação

**Files:**
- Create: `.github/workflows/ci.yml`, `azure-pipelines.yml`, `README.md`, `docs/SEGURANCA.md`, `docs/DEPLOY.md`
- Test: o próprio CI

**Interfaces:**
- Consumes: tudo acima.

- [ ] **Step 1: `.github/workflows/ci.yml`**

Copiar de `$rep` e aplicar:

- Job `testes`: `postgres:17-alpine`; `POSTGRES_DB: painel_tecnologia`; `BANCO_URL_TESTE` com esse banco; acrescentar `EXIGIR_BANCO_NOS_TESTES: "1"`.
- Job `migrations`: `postgres: ["15", "16", "17"]`; tabelas-âncora `papel usuario usuario_escopo acesso_log usuario_auditoria`; `test "$tabelas" -ge 5`; mantém a conferência dos donos e de `CREATE`.
- Job `imagem`: `postgres:17-alpine`; tag `backend-portal-ti:ci`; conferência `tabelas -lt 5`; rotas: `for rota in /api/saude /api/eu; do`. Comentários com contagens de lá saem.

- [ ] **Step 2: `azure-pipelines.yml`**

Copiar de `$rep`; primeiras linhas `trigger: none` e `pr: none`, com o comentário `# Inativo até a etapa 11: no merge, este pipeline implantaria.`; trocar os nomes `painel-reputacional`, `painel_reputacional`, `painel-rep` pelos da infra (`painel-tecnologia`, `painel_tecnologia`, `painel-tec`).

- [ ] **Step 3: Documentos curtos**

- `README.md`: o que é; `docker compose up -d`; `uvicorn main:app --reload`; `scripts/testar.ps1`; troca de papel com `AUTH_MOCK_PERFIL`; ligação para `CLAUDE.md` e `docs/handoff/`; aviso de que o banco nasce sem dado de negócio.
- `docs/SEGURANCA.md`: partir do de `$rep` mantendo só SSO, sessão, CSRF, cabeçalhos, limite de taxa, papel restrito, trilha, conferência de subida. Tudo que citar CRM sai.
- `docs/DEPLOY.md`: ordem da infra (`terraform apply`, pedido do Entra, imagem, job `caj-migracoes`, primeiro administrador). Primeiro administrador, depois do primeiro login pelo SSO:

```sql
update usuario
   set papel_id = (select id from papel where codigo = 'plataforma'),
       acesso_irrestrito = true,
       papel_concedido_em = clock_timestamp()
 where email = '<e-mail da pessoa>';
```

- [ ] **Step 4: Verificar tudo**

```powershell
& "$back\scripts\testar.ps1"
docker run --rm -v "${back}:/src" -w /src backend-portal-ti:testes ruff check --no-cache .
docker compose -f "$back\docker-compose.yml" down -v
docker compose -f "$back\docker-compose.yml" up -d
docker build -t backend-portal-ti:ci $back
docker run -d --name api-ci --network portal-ti_default -p 8000:8000 -e BANCO_URL="postgresql+psycopg2://postgres:postgres@portal-ti-banco:5432/painel_tecnologia" -e SESSAO_SECRETA=verificacao-local-com-mais-de-32-caracteres backend-portal-ti:ci
curl.exe -s http://localhost:8000/api/saude
curl.exe -s http://localhost:8000/api/eu
docker rm -f api-ci
docker run --rm -e AMBIENTE=producao -e ENTRA_CLIENT_SECRET=x backend-portal-ti:ci python -c "import main"
```

Expected: suíte PASS, sem skip de banco; ruff limpo; `/api/saude` com `{"situacao":"ok","ambiente":"desenvolvimento"}`; `/api/eu` com `papel.codigo = plataforma`; o último comando termina com erro `ConfiguracaoInsegura` citando `ENTRA_CLIENT_SECRET`.

- [ ] **Step 5: Commit, push, PR e revisão**

```powershell
git -C $back add -A
git -C $back commit -F <arquivo>
git -C $back push -u origin etapa-0/esqueleto-da-plataforma
gh pr create --repo LucioFlavioRosa/backend-portal-ti --base main --title "Etapa 0: esqueleto da plataforma" --body-file <arquivo>
```

Corpo do PR: o que entrou; cenários cobertos (`test_sem_segredo`, `test_app_insights_com_identidade`, testes de plataforma, com o total); mudanças em `API.md`; pendências novas (T8, T9, P11, P12); resultado da medição; testes adiados para a etapa 1. Termina com `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

Rodar a revisão do Codex com `docs/handoff/PROMPT-REVISAO-CODEX.md`, etapa "0 — Esqueleto da plataforma", pelo companion no PowerShell, com `--sandbox danger-full-access` e `--prompt-file`. Conferir cada achado no código antes de relatar. Achado alto bloqueia. Conferir o `state` do PR antes de empurrar correção: se já estiver mesclado, a correção vai em PR novo.

---

## Parte B: front (`Portal_TI_Peers`, branch `etapa-0/sessao-real`)

Antes da Tarefa 9, combinar com o dono do repositório do front a criação de `integracao/back-novo`. Rodar `pnpm` por `npx -y pnpm@9 ...`, porque ele não está instalado aqui e o Node 25 não traz `corepack`. Conferir antes `lockfileVersion` em `pnpm-lock.yaml`: deve ser `'9.0'`.

```powershell
git clone https://github.com/<dono>/Portal_TI_Peers.git $front
git -C $front switch -c integracao/back-novo
git -C $front push -u origin integracao/back-novo
git -C $front switch -c etapa-0/sessao-real
```

### Task 9: Schema em duas partes, CSRF e erro

**Files:**
- Move: `frontend/src/api/schema.d.ts` → `frontend/src/api/schema-legado.d.ts`
- Create: `frontend/src/api/schema.d.ts` (gerado), `frontend/src/shared/lib/csrf.ts`, `frontend/src/shared/lib/redirecionar.ts`
- Modify: `frontend/src/api/client.ts`, `frontend/src/features/catalogo/components/CadastrarTecnologia.tsx`
- Test: `frontend/src/api/__tests__/client.test.ts`

**Interfaces:**
- Consumes: `GET /api/eu`, `/api/openapi.json` da Parte A.
- Produces: `definirCsrf(token: string)`, `lerCsrf(): string`; `irParaLogin()`; `api`, `mensagemDeErro(erro, padrao)`.

- [ ] **Step 1: Teste que falha**

```typescript
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api, mensagemDeErro } from '../client';
import { definirCsrf } from '@/shared/lib/csrf';
import { irParaLogin } from '@/shared/lib/redirecionar';

vi.mock('@/shared/lib/redirecionar', () => ({ irParaLogin: vi.fn() }));

function responder(status: number, corpo: unknown = {}) {
  const f = vi.fn(async (_: Request) =>
    new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } }),
  );
  vi.stubGlobal('fetch', f);
  return f;
}

describe('cliente da API', () => {
  beforeEach(() => {
    definirCsrf('');
    vi.mocked(irParaLogin).mockClear();
  });

  it('manda o token em escrita e nunca os cabeçalhos antigos', async () => {
    definirCsrf('abc');
    const f = responder(204);
    await api.POST('/api/auth/logout');
    const pedido = f.mock.calls[0][0];
    expect(pedido.headers.get('X-CSRF-Token')).toBe('abc');
    expect(pedido.headers.get('X-Papel')).toBeNull();
    expect(pedido.headers.get('X-Usuario')).toBeNull();
  });

  it('não manda o token em leitura', async () => {
    definirCsrf('abc');
    const f = responder(200);
    await api.GET('/api/saude');
    expect(f.mock.calls[0][0].headers.get('X-CSRF-Token')).toBeNull();
  });

  it('401 fora de /api/eu leva ao login', async () => {
    responder(401, { detalhe: 'Sessão ausente' });
    await api.GET('/api/saude');
    expect(irParaLogin).toHaveBeenCalledOnce();
  });

  it('401 em /api/eu fica com quem chamou, para evitar laço', async () => {
    responder(401, { detalhe: 'Sessão ausente' });
    await api.GET('/api/eu');
    expect(irParaLogin).not.toHaveBeenCalled();
  });

  it('lê `detalhe` e usa o padrão quando não há', () => {
    expect(mensagemDeErro({ detalhe: 'Confira a data.' })).toBe('Confira a data.');
    expect(mensagemDeErro({}, 'Padrão')).toBe('Padrão');
  });
});
```

Run: `npx -y pnpm@9 vitest run src/api/__tests__/client.test.ts` em `$front\frontend`, depois de `npx -y pnpm@9 install`.
Expected: FAIL, sem `csrf`.

- [ ] **Step 2: Separar o schema e gerar o novo**

Com o back da Parte A rodando em `localhost:8000` (`uvicorn` ou a imagem com `AUTH_MOCK=true`):

```powershell
git -C $front mv frontend/src/api/schema.d.ts frontend/src/api/schema-legado.d.ts
npx -y pnpm@9 gen:api
```

Expected: o `schema.d.ts` novo tem `/api/eu`, `/api/saude`, `/api/auth/*`, `/api/acessos*`.

- [ ] **Step 3: Implementar**

`frontend/src/shared/lib/csrf.ts`:

```typescript
/** O token vem no corpo de `/api/eu` e volta em toda escrita. Fica só em memória. */
let token = '';

export function definirCsrf(novo: string): void {
  token = novo;
}

export function lerCsrf(): string {
  return token;
}
```

`frontend/src/shared/lib/redirecionar.ts`:

```typescript
/** Manda para o SSO e volta para a tela em que a pessoa estava. */
export function irParaLogin(): void {
  const destino = window.location.pathname + window.location.search;
  window.location.assign(`/api/auth/login?redirect=${encodeURIComponent(destino)}`);
}
```

`frontend/src/api/client.ts`:

```typescript
import createClient from 'openapi-fetch';
import { lerCsrf } from '@/shared/lib/csrf';
import { irParaLogin } from '@/shared/lib/redirecionar';
import type { paths } from './schema';
import type { paths as CaminhosLegados } from './schema-legado';

// Telas ainda não migradas usam o schema antigo. Cada etapa tira rotas dele.
type Caminhos = paths & Omit<CaminhosLegados, keyof paths>;

export const api = createClient<Caminhos>({ baseUrl: '' });

const METODOS_SEGUROS = new Set(['GET', 'HEAD', 'OPTIONS']);

api.use({
  onRequest({ request }) {
    const token = lerCsrf();
    if (token && !METODOS_SEGUROS.has(request.method)) request.headers.set('X-CSRF-Token', token);
    return request;
  },
  onResponse({ request, response }) {
    // Em `/api/eu`, quem decide é o `SessaoProvider`; aqui viraria laço na tela de erro.
    if (response.status === 401 && !new URL(request.url).pathname.endsWith('/api/eu')) irParaLogin();
    return response;
  },
});

/** Texto de erro do back (`detalhe`, em português) ou um padrão. */
export function mensagemDeErro(erro: unknown, padrao = 'Não foi possível concluir.'): string {
  const d = (erro as { detalhe?: unknown } | undefined)?.detalhe;
  return typeof d === 'string' && d ? d : padrao;
}
```

`CadastrarTecnologia.tsx`, linha 15: `return eu.data?.bandeiras.cadastra_tecnologia === true;`; corrigir o comentário da linha 9 para "`GET /api/eu`: se o usuário cadastra tecnologia.".

- [ ] **Step 4: Rodar**

Run: `npx -y pnpm@9 vitest run src/api/__tests__/client.test.ts`
Expected: PASS. Ainda pode haver erro de tipos em `sessao.tsx`, resolvido na Tarefa 10.

- [ ] **Step 5: Commit** com `feat: cliente com CSRF, erro em detalhe e schema legado separado`.

### Task 10: Sessão real

**Files:**
- Modify: `frontend/src/shared/lib/sessao.tsx`, `frontend/src/app/SessaoControle.tsx`, `frontend/src/features/registro/components/RegistroAtivo.tsx`
- Test: `frontend/src/shared/lib/__tests__/sessao.test.tsx` (substitui `sessao.test.ts`)

**Interfaces:**
- Consumes: `api`, `definirCsrf`, `irParaLogin`.
- Produces: `SessaoProvider`; `useSessao(): { sessao: Sessao; sair: () => Promise<void> }`; `Sessao = { nome: string; email: string; papel: string; rotuloDoPapel: string; bandeiras: Record<string, boolean>; torres: string[]; irrestrito: boolean }`; `AcessoRecusado` (Tarefa 11).

Telas e copy seguem a skill `frontend-design`: componentes `EmptyState` e `buttonClasses` já existentes, verbos diretos e nenhuma identidade visual nova.

- [ ] **Step 1: Teste que falha**

```tsx
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { lerCsrf, definirCsrf } from '../csrf';
import { irParaLogin } from '../redirecionar';
import { SessaoProvider, useSessao } from '../sessao';

vi.mock('../redirecionar', () => ({ irParaLogin: vi.fn() }));

const EU = {
  id: '1', nome: 'Pessoa de Teste', email: 'p@exemplo.invalid',
  papel: { codigo: 'leitura', nome: 'Leitura' },
  bandeiras: { le_inventario: true }, escopo: { irrestrito: false, torres: ['t1'] },
  externo: false, acesso_expira_em: null, csrf: 'tok', pessoa_id: null,
};

function responderEu(status: number, corpo: unknown) {
  vi.stubGlobal('fetch', vi.fn(async () =>
    new Response(JSON.stringify(corpo), { status, headers: { 'Content-Type': 'application/json' } })));
}

function Nome() {
  const { sessao } = useSessao();
  return <p>{sessao.nome} · {sessao.rotuloDoPapel}</p>;
}

function montar(rota = '/') {
  window.history.pushState({}, '', rota);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[rota]}>
        <SessaoProvider><Nome /></SessaoProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('SessaoProvider', () => {
  afterEach(() => { cleanup(); definirCsrf(''); vi.mocked(irParaLogin).mockClear(); });

  it('com sessão, mostra a tela e guarda o token', async () => {
    responderEu(200, EU);
    montar();
    expect(await screen.findByText('Pessoa de Teste · Leitura')).toBeTruthy();
    expect(lerCsrf()).toBe('tok');
  });

  it('sem sessão, vai para o login', async () => {
    responderEu(401, { detalhe: 'Sessão ausente' });
    montar();
    await vi.waitFor(() => expect(irParaLogin).toHaveBeenCalledOnce());
  });
});
```

Run: `npx -y pnpm@9 vitest run src/shared/lib/__tests__/sessao.test.tsx`
Expected: FAIL, `useSessao` sem `sessao.rotuloDoPapel`.

- [ ] **Step 2: Implementar `sessao.tsx`**

```tsx
import { useQuery } from '@tanstack/react-query';
import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '@/api/client';
import { AcessoRecusado } from './AcessoRecusado';
import { definirCsrf } from './csrf';
import { irParaLogin } from './redirecionar';

export interface Sessao {
  nome: string;
  email: string;
  papel: string;
  rotuloDoPapel: string;
  bandeiras: Record<string, boolean>;
  torres: string[];
  irrestrito: boolean;
}

interface Ctx {
  sessao: Sessao;
  sair: () => Promise<void>;
}

const SessaoContext = createContext<Ctx | null>(null);

export function SessaoProvider({ children }: { children: ReactNode }) {
  const [parametros] = useSearchParams();
  // Depois de uma recusa ou de sair, redirecionar entraria em laço ou devolveria a sessão.
  const parado = parametros.has('erro') || parametros.has('saiu');

  const eu = useQuery({
    queryKey: ['eu'],
    enabled: !parado,
    retry: false,
    queryFn: async () => {
      const { data, error, response } = await api.GET('/api/eu');
      return { data, error, status: response.status };
    },
  });

  const resposta = eu.data;
  useEffect(() => {
    if (resposta?.data) definirCsrf(resposta.data.csrf);
    if (resposta?.status === 401) irParaLogin();
  }, [resposta]);

  const sair = useCallback(async () => {
    await api.POST('/api/auth/logout');
    definirCsrf('');
    window.location.assign('/?saiu=1');
  }, []);

  const valor = useMemo<Ctx | null>(() => {
    const d = resposta?.data;
    if (!d) return null;
    return {
      sair,
      sessao: {
        nome: d.nome,
        email: d.email,
        papel: d.papel?.codigo ?? '',
        rotuloDoPapel: d.papel?.nome ?? '',
        bandeiras: d.bandeiras,
        torres: d.escopo.torres,
        irrestrito: d.escopo.irrestrito,
      },
    };
  }, [resposta, sair]);

  if (parado) {
    return <AcessoRecusado mensagem={parametros.get('erro') ?? 'Você saiu do portal.'} />;
  }
  if (resposta?.status === 403 || eu.isError) {
    const detalhe = (resposta?.error as { detalhe?: string } | undefined)?.detalhe;
    return <AcessoRecusado mensagem={detalhe ?? 'Não foi possível abrir o portal. Tente de novo.'} />;
  }
  if (!valor) return null;
  return <SessaoContext.Provider value={valor}>{children}</SessaoContext.Provider>;
}

export function useSessao(): Ctx {
  const c = useContext(SessaoContext);
  if (!c) throw new Error('useSessao precisa estar dentro de <SessaoProvider>.');
  return c;
}
```

`main.tsx` já monta `SessaoProvider` dentro de `BrowserRouter`; não muda.

`SessaoControle.tsx`:

```tsx
import { useSessao } from '@/shared/lib/sessao';
import { buttonClasses } from '@/shared/ui';

/** Quem está no portal e a saída. Trocar de papel em desenvolvimento é `AUTH_MOCK_PERFIL`. */
export function SessaoControle() {
  const { sessao, sair } = useSessao();
  return (
    <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-2">
      <span className="text-ink">{sessao.nome}</span>
      <span className="text-muted">{sessao.rotuloDoPapel}</span>
      <button type="button" className={buttonClasses({ variant: 'outline', size: 'sm' })} onClick={() => void sair()}>
        Sair
      </button>
    </div>
  );
}
```

`RegistroAtivo.tsx`, linha 174: troca `sessao.papel !== 'gestor_torre'` por `!sessao.bandeiras.edita_ficha_da_torre`, porque as regras leem bandeiras, nunca o nome do papel.

Apagar `frontend/src/shared/lib/__tests__/sessao.test.ts`, que testava os cabeçalhos antigos.

- [ ] **Step 3: Commit parcial só depois da Tarefa 11**, porque `AcessoRecusado` é criado lá.

### Task 11: Tela de acesso recusado

**Files:**
- Create: `frontend/src/shared/lib/AcessoRecusado.tsx`
- Test: `frontend/src/shared/lib/__tests__/sessao.test.tsx`

**Interfaces:**
- Consumes: `irParaLogin`, `EmptyState`, `buttonClasses`.
- Produces: `AcessoRecusado({ mensagem }: { mensagem: string })`.

- [ ] **Step 1: Acrescentar os testes**

```tsx
it('com ?erro= mostra o motivo, não chama a API e não redireciona', async () => {
  const f = vi.fn();
  vi.stubGlobal('fetch', f);
  montar('/?erro=Seu%20acesso%20ainda%20n%C3%A3o%20foi%20liberado.');
  expect(await screen.findByText('Seu acesso ainda não foi liberado.')).toBeTruthy();
  expect(f).not.toHaveBeenCalled();
  expect(irParaLogin).not.toHaveBeenCalled();
});

it('sem papel (403) mostra a frase do back e fica na tela', async () => {
  responderEu(403, { detalhe: 'Seu acesso ainda não foi liberado. Peça a quem administra o portal.' });
  montar();
  expect(await screen.findByText(/ainda não foi liberado/)).toBeTruthy();
  expect(irParaLogin).not.toHaveBeenCalled();
});

it('depois de sair, oferece entrar e não entra sozinho', async () => {
  vi.stubGlobal('fetch', vi.fn());
  montar('/?saiu=1');
  expect(await screen.findByRole('button', { name: 'Entrar' })).toBeTruthy();
  expect(irParaLogin).not.toHaveBeenCalled();
});
```

Run: `npx -y pnpm@9 vitest run src/shared/lib/__tests__/sessao.test.tsx`
Expected: FAIL, sem `AcessoRecusado`.

- [ ] **Step 2: Implementar**

```tsx
import { buttonClasses, EmptyState } from '@/shared/ui';
import { irParaLogin } from './redirecionar';

/** Tela de quem não entrou. A frase vem do back e diz o que fazer. */
export function AcessoRecusado({ mensagem }: { mensagem: string }) {
  return (
    <main className="flex min-h-screen items-center justify-center p-4">
      <h1 className="sr-only">Acesso ao Portal de TI</h1>
      <EmptyState
        title={mensagem}
        icon="warning-circle"
        action={
          <button
            type="button"
            className={buttonClasses({ variant: 'outline', size: 'sm' })}
            onClick={irParaLogin}
          >
            Entrar
          </button>
        }
      />
    </main>
  );
}
```

`irParaLogin` volta para a rota atual; em `/?erro=...`, o `redirect` traria o erro de volta. Por isso, na função, quando houver `erro` ou `saiu` no endereço, o destino vira `/`:

```typescript
export function irParaLogin(): void {
  const atual = new URLSearchParams(window.location.search);
  const parado = atual.has('erro') || atual.has('saiu');
  const destino = parado ? '/' : window.location.pathname + window.location.search;
  window.location.assign(`/api/auth/login?redirect=${encodeURIComponent(destino)}`);
}
```

- [ ] **Step 3: Verificar o front inteiro**

```powershell
npx -y pnpm@9 exec tsc -b
npx -y pnpm@9 lint
npx -y pnpm@9 test
```

Expected: tipos e lint limpos; testes PASS. **Conferir o total** contra o anterior, descontando os 2 testes retirados: a suíte pode deixar arquivos sem rodar e reportar verde; usar `--maxWorkers=2` se a máquina estiver sob carga. Erro de tipo em tela legada causado por `/api/eu` se corrige na própria linha, sem mudar a tela.

- [ ] **Step 4: Commit** com `feat: sessão real pelo SSO, com tela de acesso recusado`.

### Task 12: Imagem de produção e e2e da sessão

**Files:**
- Move: `frontend/Dockerfile` → `frontend/Dockerfile.dev`
- Create: `frontend/Dockerfile`, `frontend/nginx.conf`, `frontend/e2e/sessao.spec.ts`
- Modify: `frontend/playwright.config.ts`

**Interfaces:**
- Consumes: variável `API_UPSTREAM` da infra, porta 80.

- [ ] **Step 1: Implementar**

`frontend/nginx.conf`:

```nginx
server {
    listen 80;
    root /usr/share/nginx/html;
    index index.html;

    add_header X-Content-Type-Options nosniff always;
    add_header X-Frame-Options DENY always;
    add_header Referrer-Policy no-referrer always;

    location /api/ {
        proxy_pass ${API_UPSTREAM};
        proxy_http_version 1.1;

        # Não reescreva o Host: o ingress interno roteia por ele.
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header X-Forwarded-Host  $host;

        # O back aceita até 25 MB nas evidências.
        client_max_body_size 26m;
        proxy_request_buffering off;

        proxy_connect_timeout 10s;
        proxy_read_timeout    60s;
    }

    # Arquivos com hash no nome podem ficar em cache; o index, nunca.
    location /assets/ {
        expires 1y;
        add_header Cache-Control "public, immutable";
        try_files $uri =404;
    }

    location / {
        add_header Cache-Control "no-cache";
        try_files $uri /index.html;
    }
}
```

`frontend/Dockerfile`:

```dockerfile
# Imagem de produção. Desenvolvimento usa Dockerfile.dev.
FROM node:22-alpine AS construcao
RUN corepack enable && corepack prepare pnpm@9 --activate
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/templates/default.conf.template
# Só esta variável é trocada: `$host` e afins são do nginx.
ENV NGINX_ENVSUBST_FILTER="^API_UPSTREAM$"
COPY --from=construcao /app/dist /usr/share/nginx/html
EXPOSE 80
```

Antes de construir, confirmar que `.dockerignore` não exclui `nginx.conf`. `playwright.config.ts`: comentário novo "Sobem `docker compose up -d`, o back com `AUTH_MOCK=true` e `pnpm dev`." e `testIgnore: ['**/acessibilidade.spec.ts', '**/busca.spec.ts', '**/capabilities.spec.ts', '**/ficha-escrita.spec.ts', '**/glossario.spec.ts', '**/impacto.spec.ts', '**/inicio.spec.ts', '**/negocio.spec.ts', '**/registro-catalogo.spec.ts']` com o comentário `// Cada etapa religa os specs da tela que migrou.`

`frontend/e2e/sessao.spec.ts`:

```typescript
import { expect, test } from '@playwright/test';

test('com AUTH_MOCK a pessoa entra e vê o próprio nome', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Sair' })).toBeVisible();
  await expect(page.getByText('Plataforma')).toBeVisible();
});

test('recusa de login mostra o motivo e oferece entrar', async ({ page }) => {
  await page.goto('/?erro=' + encodeURIComponent('Seu acesso ainda não foi liberado.'));
  await expect(page.getByText('Seu acesso ainda não foi liberado.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Entrar' })).toBeVisible();
});
```

- [ ] **Step 2: Verificar a imagem de ponta a ponta**

```powershell
docker build -t portal-ti-front:local "$front\frontend"
docker run -d --name api-ponta --network portal-ti_default -e BANCO_URL="postgresql+psycopg2://postgres:postgres@portal-ti-banco:5432/painel_tecnologia" -e SESSAO_SECRETA=verificacao-local-com-mais-de-32-caracteres backend-portal-ti:ci
docker run -d --name front-ponta --network portal-ti_default -p 8090:80 -e API_UPSTREAM=http://api-ponta:8000 portal-ti-front:local
curl.exe -s http://localhost:8090/api/saude
curl.exe -s -o NUL -w "%{http_code}" http://localhost:8090/capabilities
docker rm -f front-ponta api-ponta
```

Expected: `/api/saude` responde pelo nginx; a rota da SPA dá 200.

- [ ] **Step 3: e2e e conferência visual**

O e2e abre o navegador. **Pedir autorização antes de rodar em modo headless**, e combinar a conferência visual da tela de acesso no navegador do usuário.

Run: `npx -y pnpm@9 e2e e2e/sessao.spec.ts` (back em 8000 com `AUTH_MOCK=true`, `pnpm dev` em 5173).
Expected: 2 PASS.

- [ ] **Step 4: Commit, PR e revisão**

```powershell
git -C $front add -A
git -C $front commit -F <arquivo>
git -C $front push -u origin etapa-0/sessao-real
gh pr create --repo <dono>/Portal_TI_Peers --base integracao/back-novo --title "Etapa 0: sessão real e imagem de produção" --body-file <arquivo>
```

Corpo do PR: o que entrou; PR do back correspondente; telas que ficam sem dados até a etapa delas; specs desligados; total de testes. Termina com `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

Revisão do Codex no mesmo formato da Tarefa 8, cobrindo sessão, CSRF, laço de login, nginx e a coerência com `API.md`.

---

## Pronto da etapa 0

- Testes de plataforma, `test_sem_segredo` e `test_app_insights_com_identidade` verdes, sem skip de banco.
- A imagem do back sobe e responde `/api/saude`; `AUTH_MOCK` funciona com cada um dos 7 papéis.
- CI verde na matriz 15, 16 e 17, com e sem superusuário.
- A imagem do front responde pela porta 80 e repassa `/api`; a sessão real funciona com o back novo.
- Primeira medição de capacidade registrada no PR.
- Nenhum achado alto aberto na revisão do Codex, nos dois PRs.
