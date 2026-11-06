# Mede /api/eu pelo caminho de produção, com o limite de CPU e memória pedido.
# O limite de taxa fica desligado: todos os usuários virtuais são a mesma pessoa, e o
# balde por usuário mediria o limite, não a capacidade.
param([string[]]$Cpus = @('0.25', '0.5', '1'), [string]$Estagios = '30s:200,90s:200,10s:0')
$raiz = Split-Path -Parent $PSScriptRoot
$segredo = 'medicao-local-com-mais-de-32-caracteres'
$banco = 'postgresql+psycopg2://postgres:postgres@portal-ti-banco:5432/painel_tecnologia'
$rede = 'portal-ti_default'

$id = docker exec portal-ti-banco psql -U postgres -d painel_tecnologia -tAc "insert into usuario (entra_object_id, email, nome, acesso_irrestrito, papel_id) values ('medicao', 'medicao@exemplo.invalid', 'Medição', true, (select id from papel where codigo = 'plataforma')) on conflict (entra_object_id) do update set nome = excluded.nome returning id" | Select-Object -First 1
$codigo = "from uuid import UUID; from app.seguranca import sessao_assinada as s; print(s.NOME_DO_COOKIE + '=' + s.assinar(s.nova_sessao(UUID('$id')), '$segredo'))"
$cookie = docker run --rm backend-portal-ti:local python -c $codigo

foreach ($cpu in $Cpus) {
  docker rm -f api-carga 2>$null | Out-Null
  docker run -d --name api-carga --network $rede --cpus $cpu --memory 512m `
    -e BANCO_URL=$banco -e AUTH_MOCK=false -e SESSAO_SECRETA=$segredo -e LIMITE_DE_TAXA_LIGADO=false `
    backend-portal-ti:local | Out-Null
  Start-Sleep -Seconds 15
  "=== $cpu vCPU"
  docker run --rm --network $rede -e ALVO=http://api-carga:8000 -e COOKIE=$cookie -v "$raiz\carga:/carga:ro" `
    grafana/k6:0.54.0 run --quiet --no-color --stage $Estagios /carga/uma_rota.js 2>&1 |
    Select-String 'http_req_duration\.|http_req_failed|http_reqs|status 200|status 503|sem resposta' |
    ForEach-Object { $_.Line.Trim() }
  docker stats api-carga --no-stream --format 'memoria: {{.MemUsage}}'
  docker rm -f api-carga | Out-Null
}
