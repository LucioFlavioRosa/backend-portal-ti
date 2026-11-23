# Roda a suíte em contêiner. Uma execução por vez: as duas usariam o mesmo banco de teste.
# Na rede do Azurite: o 127.0.0.1:10000 é ele, e o atalho do SDK dispensa escrever a chave.
param([Parameter(ValueFromRemainingArguments)][string[]]$Argumentos)
$raiz = Split-Path -Parent $PSScriptRoot
docker build -q -t backend-portal-ti:testes -f "$raiz\Dockerfile.testes" $raiz | Out-Null
docker run --rm --network container:portal-ti-azurite -v "${raiz}:/src" -w /src `
  -e BANCO_URL_TESTE="postgresql+psycopg2://postgres:postgres@portal-ti-banco:5432/painel_tecnologia" `
  -e EXIGIR_BANCO_NOS_TESTES=1 `
  -e "BLOB_URL_TESTE=UseDevelopmentStorage=true" `
  backend-portal-ti:testes python -m pytest -q -rs -p no:cacheprovider @Argumentos
exit $LASTEXITCODE
