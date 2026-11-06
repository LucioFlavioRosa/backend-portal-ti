# Roda a suíte em contêiner. Uma execução por vez: as duas usariam o mesmo banco de teste.
param([Parameter(ValueFromRemainingArguments)][string[]]$Argumentos)
$raiz = Split-Path -Parent $PSScriptRoot
docker build -q -t backend-portal-ti:testes -f "$raiz\Dockerfile.testes" $raiz | Out-Null
docker run --rm --network portal-ti_default -v "${raiz}:/src" -w /src `
  -e BANCO_URL_TESTE="postgresql+psycopg2://postgres:postgres@portal-ti-banco:5432/painel_tecnologia" `
  -e EXIGIR_BANCO_NOS_TESTES=1 `
  -e "BLOB_URL_TESTE=DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;BlobEndpoint=http://portal-ti-azurite:10000/devstoreaccount1;" `
  backend-portal-ti:testes python -m pytest -q -rs -p no:cacheprovider @Argumentos
exit $LASTEXITCODE
