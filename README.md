# Portal de TI · Mapa de Tecnologia (API)

API do inventário de ativos de tecnologia da Aegea, em FastAPI. Roda em Azure Container Apps, sem nenhum segredo de serviço: Postgres, Blob e App Insights autenticam por Entra ID.

- Regras do repositório: [`CLAUDE.md`](CLAUDE.md)
- Vocabulário: [`CONTEXT.md`](CONTEXT.md)
- Especificação: [`docs/handoff/`](docs/handoff/README.md) e [`docs/superpowers/specs/`](docs/superpowers/specs/)
- Segurança: [`docs/SEGURANCA.md`](docs/SEGURANCA.md)
- Implantação: [`docs/DEPLOY.md`](docs/DEPLOY.md)

O banco nasce sem dado de negócio: as migrations trazem só as definições do sistema, e este repositório público não guarda dados reais.

## Desenvolvimento local

```powershell
Copy-Item .env.example .env
docker compose up -d          # Postgres 17 na porta 5434 e Azurite
uvicorn main:app --reload     # http://localhost:8000/api/docs
```

No Windows, a instalação do lock falha por causa do `uvloop`. Rode a API em contêiner:

```powershell
docker build -t backend-portal-ti:local .
docker run --rm --network portal-ti_default -p 8000:8000 `
  -e BANCO_URL="postgresql+psycopg2://postgres:postgres@portal-ti-banco:5432/painel_tecnologia" `
  -e AMBIENTE=local -e AUTH_MOCK=true -e AUTH_MOCK_PERFIL=plataforma backend-portal-ti:local
```

O mock vem desligado por padrão e só sobe com `AMBIENTE` local declarado (`desenvolvimento`,
`local` ou `teste`): sem a variável, a API recusa subir com o mock ligado. Para trocar de papel, mude `AUTH_MOCK_PERFIL` e reinicie. Os códigos estão em `.env.example`.

As migrations rodam só na primeira subida do banco. Para recriá-lo: `docker compose down -v`.

## Testes

```powershell
docker compose up -d
.\scripts\testar.ps1                     # a suíte, em contêiner; uma execução por vez
.\scripts\testar.ps1 tests/test_oidc.py  # um arquivo
.\scripts\migrations_em_conta_comum.ps1 17   # como no Postgres gerenciado
.\scripts\medir_capacidade.ps1           # 200 usuários virtuais, por limite de CPU
```

A suíte falha se não houver banco, em vez de pular os testes.
