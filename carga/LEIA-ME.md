# Medição de carga

`scripts/medir_telas.ps1` **apaga o banco local**, cria 300 ativos sintéticos
(`base_sintetica.sql`) e roda `telas.js` com 200 usuários virtuais, uma visita a
cada 3 s. Só usa contêineres locais. `-Escrita 0.05` faz 5% das visitas abrirem a
ficha e salvarem. `uma_rota.js` e `scripts/medir_capacidade.ps1` são a medição da
etapa 0, só de `/api/eu`.

Meta do spec §12: p95 abaixo de 800 ms e menos de 1% de erro.

## Etapa 9, uma réplica, 2 GiB

| vCPU | Escrita | p95 | Erro | Pedidos | Meta |
|---|---|---|---|---|---|
| 1 | 5% | 174 ms | 0% | 14.852 | cumpre |
| 1 | 20% | 320 ms | 0% | 14.628 | cumpre |
| 0,5 | 5% | 1,18 s | 0% | 8.196 | não cumpre |

A linha de 0,5 vCPU é anterior às correções da revisão (snapshot e fila de arquivos).
Medido em Docker local, com o banco na mesma máquina. Não substitui a medição no
Azure da etapa 11, com a latência real até o Postgres.

## O que a medição obrigou a mudar

1. **Cache das telas** (`casos_de_uso/cache_de_leituras.py`). Sem ele, a 1 vCPU e
   só com leitura: 4 pedidos por segundo, p95 de 48 s, 89% de erro.
2. **Fila de pedidos** (`seguranca/limite_de_concorrencia.py`). Sem ela, com
   escrita: p95 de até 47 s, com 40 respostas 503 a cada 10 s e a CPU em zero. A
   pilha das threads mostrou as 40 do FastAPI à espera de conexão, e as conexões
   presas em pedidos que só precisavam de uma thread para o commit. Arquivos têm
   fila própria, porque ocupam thread por minutos. Esse caso não foi medido com
   upload real: só por teste de unidade.

## Consultas

Sem cache, cada tela faz cerca de 30 consultas, das quais a base é um número fixo
que não cresce com os ativos (`test_consultas_nao_crescem_com_o_numero_de_ativos`).
Com cache, a tela guardada não vai ao banco.

As consultas mais pesadas da base leem a tabela inteira, então `Seq Scan` é o plano
certo. `EXPLAIN ANALYZE` com a base sintética:

| Consulta | Linhas | Plano | Tempo |
|---|---|---|---|
| `resposta` | 9.600 | Seq Scan | 1,1 ms |
| `dependencia`, por `criado_em, id` | 900 | Sort + Seq Scan | 0,7 ms |
| `ativo_tecnologia` com `tecnologia` | 878 | Sort + Hash Join | 0,7 ms |
| `ativo`, por `nome` | 300 | Sort + Seq Scan | 0,3 ms |

Um pedido por vez, a 1 vCPU e sem cache: ficha 51 ms (29 consultas), salvar 90 ms
(47 consultas), Início 169 ms, lista 176 ms.
