# 10. Pendências e riscos

As pendências são decisões que este pacote não toma. Cada uma traz a proposta usada no restante da documentação, para que a implementação não pare; quando a resposta for outra, o ajuste está indicado. Quem decide é a pessoa responsável pelo produto no Portal de TI, salvo indicação.

## Pendências

| # | Decisão | Proposta adotada no pacote | O que muda se a resposta for outra |
|---|---|---|---|
| P1 | **De onde vem o inventário de robôs.** Os exports atuais não trazem um inventário de fluxos ou de RPA; só os 25 fluxos do Power Automate que consumiram créditos de IA. É preciso confirmar com quem gerou os arquivos se existe outro export (por exemplo, a lista de fluxos do centro de administração do Power Platform) | A página Arquivos mostra a linha "Inventário de fluxos e robôs" como não disponível. Fluxos aparecem como itens fora do inventário | Um décimo tipo de arquivo: assinatura, tabela de carga e um quarto bloco na união de `vw_item` |
| P2 | **Quem mantém a classificação e o critério C.** Categoria, eixo e recorte vêm do HTML do painel Base360, gerado fora do portal | Importar o HTML quando ele for gerado. Sem ele, o recorte usa a regra simplificada (2.251 confirmados em vez de 2.257) e os gráficos de categoria ficam vazios | Se a classificação passar a ser feita no portal: tela de edição e tabela própria, fora deste escopo |
| P3 | **Retenção das importações e dos originais** | Cinco importações concluídas por tipo no banco; originais no blob por doze meses | Tarefa de limpeza com outros prazos |
| P4 | **Exibir as instruções dos agentes.** O texto é útil para auditoria, mas pode conter regras internas | Não exibir; a ficha mostra só se existem. O texto fica no banco | Endpoint próprio, restrito ao perfil Governança, com registro de quem leu |
| P5 | **E-mails e nomes de ambiente por perfil.** Donos, usuários e ambientes pessoais identificam pessoas | Perfil Leitura vê e-mail do responsável na ficha e empresa na lista; o consumo por pessoa não aparece em tela nenhuma (o relatório por usuário só indica o provável responsável de itens sem cadastro) | Mascarar e-mail e nome de ambiente para Leitura; ou expor consumo por usuário a Governança |
| P6 | **Procedimento e idioma dos exports.** Quem exporta, de qual tela e em qual idioma. Os relatórios de agentes declarativos vieram em português; os demais, em inglês | Assinaturas de cabeçalho em configuração, com as variantes conhecidas | Incluir a variante em inglês dos declarativos (ou em português dos demais) quando aparecer |
| P7 | **Perfis de acesso.** Como Leitura, Governança e Administração se mapeiam nos papéis do portal | Três níveis, descritos em `01-contexto-e-escopo.md` | Menos níveis: juntar Governança e Administração |
| P8 | **Pedido de revisão ao dono.** Enviar e-mail ou só registrar | Só registrar, a não ser que o portal já tenha serviço de notificação | Modelo de mensagem e envio pelo serviço do portal |
| P9 | **Processamento em segundo plano.** Depende do que o portal tem (fila, worker, tarefa agendada) | Tarefa em segundo plano com consulta periódica do estado | Se não houver nada: processar na própria requisição, com limite de tempo, mantendo os mesmos estados |
| P10 | **Limites das regras.** 5.000 créditos para consumo alto; 90 dias para parado; 30 dias para arquivo desatualizado; 5% de linhas rejeitadas | Valores em configuração, com esses padrões | Tela de administração dos limites, fora deste escopo |
| P11 | **Qual relatório é o número oficial de consumo.** Os três não fecham: 178.289 créditos por ambiente, 211.368 faturados por agente, 217.652 faturáveis por usuário | Indicadores e ranking pelo relatório por agente; gráfico diário pelo relatório por ambiente; relatório por usuário só para atribuir responsável a itens sem cadastro | Trocar a fonte do indicador e ajustar os textos |
| P12 | **Frequência de atualização.** Semanal, mensal ou sob demanda | Sob demanda, com o selo "Desatualizado" depois de 30 dias | Lembrete automático ou, no futuro, coleta direta pelas APIs da Microsoft |
| P13 | **Protótipo no repositório.** O HTML de referência contém nomes e descrições reais de agentes, sem e-mails | Decidir antes de versionar a pasta | Manter o protótipo fora do repositório e consultá-lo localmente |
| P14 | **Diferenças em relação ao Base360.** Um item a menos no universo (3.089 contra 3.090) e etapas finais do funil diferentes (869 e 66 contra 876 e 64) | Valem as regras de `05-regras-de-negocio.md`, que são reproduzíveis a partir dos arquivos | Se o Base360 for a referência oficial: importar também os campos de evidência de uso do HTML e usá-los no funil |

## Riscos

| # | Risco | Efeito | Mitigação |
|---|---|---|---|
| R1 | A Microsoft muda o formato de um export (coluna nova, nome trocado, idioma) | O arquivo deixa de ser reconhecido | Assinaturas em configuração; colunas extras guardadas sem quebrar; rejeição com mensagem que diz qual coluna faltou; fixtures com o cabeçalho real para detectar a mudança nos testes |
| R2 | A correção de data dos usuários ativos é uma inferência | Uma data pode ser lida errada se o arquivo cobrir mais de um ano ou trouxer só o formato curto | Janela calculada pelas linhas completas; aviso com a contagem; confirmação antes de importar; linha fora da janela é rejeitada, não adivinhada |
| R3 | Dados pessoais e instruções de agentes ficam no banco e no blob | Exposição indevida | Perfis de acesso; instruções fora da API; logs sem conteúdo; retenção definida; contêiner de blob privado |
| R4 | Implementação paralela ao que o portal já tem | Código duplicado e visual destoante | Fase 0 com plano de reúso aprovado antes de escrever código; critério CA-26 |
| R5 | Identificadores mudam entre exports | Responsável atribuído e histórico deixam de aparecer no item | `title_id` é estável nos exports analisados; a governança órfã fica no banco e pode ser religada manualmente |
| R6 | Pares `bot_id` + ambiente duplicados no inventário passam a ter consumo | Créditos contados em dobro na lista | Indicadores de total somam as tabelas de consumo, não a lista; teste que compara as duas somas |
| R7 | O HTML de classificação cresce | Leitura lenta ou uso alto de memória | Ler só os dois blocos JSON, sem interpretar o HTML; limite de tamanho por arquivo |
| R8 | A lista cresce muito além de 3 mil itens | Consultas lentas em `vw_item` | Materializar a visão ao fim de cada importação; índices nas colunas de filtro |
| R9 | Importações em ordem trocada (um arquivo antigo depois de um novo) | Telas com dados defasados | Aviso `data_referencia_anterior` com confirmação; reativação da importação correta pelo histórico |
| R10 | Arquivos de datas diferentes ativos ao mesmo tempo | Cruzamentos incoerentes (uso de um mês, inventário de outro) | Selo "Desatualizado" por tipo; a visão geral mostra a data de referência de cada fonte |

## O que conferir com quem gerou os exports

1. Existe um export de fluxos e robôs, além dos relatórios de consumo? (P1)
2. De qual tela e com quais filtros cada arquivo é exportado, e em qual idioma? (P6)
3. Quem gera o HTML do Base360 e com que frequência? (P2)
4. Por que os três relatórios de consumo têm totais diferentes, e qual deles a área financeira usa? (P11)
