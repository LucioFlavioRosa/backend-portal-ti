# Etapa 9: mede as telas com 300 ativos sintéticos. APAGA o banco local e recria.
# Só roda em contêineres locais. O limite de taxa fica desligado: todos são a mesma pessoa.
param(
  [string[]]$Cpus = @('1'),
  [string]$Memoria = '2g',
  [string]$Estagios = '30s:200,90s:200,10s:0',
  [string]$Escrita = '0'
)
$raiz = Split-Path -Parent $PSScriptRoot
$segredo = 'medicao-local-com-mais-de-32-caracteres'
$banco = 'postgresql+psycopg2://postgres:postgres@portal-ti-banco:5432/painel_tecnologia'
$rede = 'portal-ti_default'

Push-Location $raiz
docker compose down -v 2>$null | Out-Null
docker compose up -d --wait 2>$null | Out-Null
Pop-Location
# Pelo arquivo: o pipe do PowerShell 5.1 estraga os acentos.
docker cp "$raiz\carga\base_sintetica.sql" portal-ti-banco:/tmp/base_sintetica.sql
docker exec portal-ti-banco psql -q -v ON_ERROR_STOP=1 -U postgres -d painel_tecnologia -f /tmp/base_sintetica.sql
if ($LASTEXITCODE -ne 0) { throw 'base sintetica falhou' }

docker build -q -t backend-portal-ti:local $raiz | Out-Null
$id = docker exec portal-ti-banco psql -U postgres -d painel_tecnologia -tAc "insert into usuario (entra_object_id, email, nome, acesso_irrestrito, papel_id) values ('medicao', 'medicao@exemplo.invalid', 'Medicao', true, (select id from papel where codigo = 'plataforma')) on conflict (entra_object_id) do update set nome = excluded.nome returning id" | Select-Object -First 1
$codigo = "from uuid import UUID; from app.seguranca import sessao_assinada as s; x = s.nova_sessao(UUID('$id')); print(s.NOME_DO_COOKIE + '=' + s.assinar(x, '$segredo')); print(x.csrf)"
$sessao = docker run --rm backend-portal-ti:local python -c $codigo
$cookie = $sessao[0]
$csrf = $sessao[1]

foreach ($cpu in $Cpus) {
  docker rm -f api-carga 2>$null | Out-Null
  docker run -d --name api-carga --network $rede --cpus $cpu --memory $Memoria `
    -e BANCO_URL=$banco -e AUTH_MOCK=false -e SESSAO_SECRETA=$segredo -e LIMITE_DE_TAXA_LIGADO=false `
    backend-portal-ti:local | Out-Null
  Start-Sleep -Seconds 15
  "=== $cpu vCPU, $Memoria, escrita $Escrita"
  docker run --rm --network $rede -e ALVO=http://api-carga:8000 -e COOKIE=$cookie -e CSRF=$csrf -e ESCRITA=$Escrita -v "$raiz\carga:/carga:ro" `
    grafana/k6:0.54.0 run --quiet --no-color --stage $Estagios /carga/telas.js 2>&1 |
    Select-String 'http_req_duration\.|http_req_failed|http_reqs|status 200|status 409|status 503|sem resposta|level=error' |
    ForEach-Object { $_.Line.Trim() }
  docker stats api-carga --no-stream --format 'memoria: {{.MemUsage}}'
  docker rm -f api-carga | Out-Null
}
