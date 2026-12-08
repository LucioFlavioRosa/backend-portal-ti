# 6. Upload e importação

A página **Arquivos** é a entrada de dados do inventário. Quem tem o perfil Administração envia os exports; o portal guarda o original no blob storage, lê o conteúdo e grava nas tabelas do Postgres. Se o portal já tem componente de upload, cliente de blob e fila ou tarefa em segundo plano, use-os.

## Página Arquivos

**Topo: situação por tipo de arquivo.** Uma linha para cada um dos nove tipos, com o que ele traz, a importação ativa (nome do arquivo, data de referência, período, linhas, quem enviou e quando), a situação e as ações.

| Situação | Quando |
|---|---|
| Carregado | Há importação ativa sem avisos |
| Carregado com aviso | Há importação ativa com avisos (por exemplo, datas convertidas) |
| Não enviado | Nunca houve importação concluída desse tipo |
| Desatualizado | A data de referência é mais de 30 dias anterior à do inventário ativo (limite configurável) |

Abaixo da lista, uma linha informativa para **Inventário de fluxos e robôs**, marcada como "ainda não disponível" (ver pendência P1).

**Envio.** Área para arrastar ou selecionar **vários arquivos de uma vez** (`.csv` e `.html`). Para cada arquivo, a tela mostra o tipo provável (lido do cabeçalho no próprio navegador), o tamanho e a data de referência sugerida, que a pessoa pode alterar antes de enviar. Arquivo cujo cabeçalho não bate com nenhum tipo aparece com erro e não é enviado. Cada arquivo segue em uma requisição própria, e o servidor refaz a detecção: é ele quem decide o tipo.

**Acompanhamento.** Depois do envio, cada arquivo vira um cartão com o estado atual, atualizado por consulta periódica até um estado final. Estados finais mostram o resultado: linhas importadas, linhas rejeitadas, avisos e, em caso de erro, o motivo.

**Confirmação.** Quando a validação encontra algo que pede decisão, o cartão mostra o problema em linguagem direta e dois botões: **Importar assim mesmo** e **Cancelar**. Exemplo real: "130 de 456 linhas trazem a última atividade como AAAA-DD-MM. Elas serão convertidas para a data correta."

**Histórico.** Tabela das importações anteriores, com filtro por tipo: arquivo, data de referência, estado, linhas, enviado por, enviado em. Ações: baixar o original, ver avisos e erros, **reativar** uma importação concluída.

## Caminho de um arquivo

```
1. recebido               upload aceito; original gravado no blob; registro criado
2. validando              tipo detectado, cabeçalho conferido, linhas lidas em memória
3a. rejeitado             arquivo não aproveitável (fim)
3b. aguardando_confirmacao  há avisos que pedem decisão → confirmar ou cancelar
4. processando            linhas gravadas nas tabelas com a importação ainda inativa
5. concluido              importação ativada; a anterior do mesmo tipo é desativada (fim)
   falhou                 erro inesperado em qualquer passo; nada é ativado (fim)
   cancelado              a pessoa cancelou na confirmação (fim)
```

Regras:

1. **Blob primeiro.** O original é gravado no blob antes de qualquer leitura, para que toda importação tenha o arquivo de origem, inclusive as rejeitadas. Como o tipo ainda não é conhecido nesse momento, o caminho não depende dele. Caminho sugerido: `inventario-ia/{aaaa}/{mm}/{importacao_id}/{nome_saneado}`, em que o nome saneado é o nome original reduzido a letras, dígitos, ponto, hífen e sublinhado. O nome original fica na coluna `nome_arquivo`. Use o contêiner e a convenção de nomes do portal, se houver.
2. **Segundo plano.** O upload responde logo, com o identificador de cada importação. Validação e carga rodam em tarefa em segundo plano. O maior arquivo real tem 19 MB; aceitar até 50 MB por arquivo.
3. **Tipo pelo cabeçalho.** Ver `03-arquivos-de-entrada.md`. Se a pessoa informar o tipo e ele divergir do detectado, rejeitar.
4. **Data de referência.** Sugestão: a data no nome do arquivo (`AAAA-MM-DD`), senão a data do envio. A pessoa pode alterar antes de enviar.
5. **Avisos que pedem confirmação**: linhas rejeitadas (acima de zero e até 5%), datas convertidas, hash igual ao de uma importação já concluída, data de referência anterior à da importação ativa do mesmo tipo.
6. **Avisos que não pedem confirmação**: sensibilidade vazia, consumo sem usuário atribuído. A importação segue e os avisos ficam registrados.
7. **Rejeição**: tipo não reconhecido, tipo informado diferente do detectado, nenhuma linha válida, mais de 5% de linhas rejeitadas, bloco JSON ausente no HTML. A importação guarda o código em `motivo_rejeicao` e um texto pronto para exibir em `mensagem`. Quando o tipo não é reconhecido, `tipo_arquivo` fica nulo.
8. **Troca atômica.** As linhas entram com a importação inativa. A ativação desativa a anterior do mesmo tipo e ativa a nova em uma transação. Se a carga falhar, as linhas parciais são apagadas e a importação ativa não muda.
9. **Reativar** uma importação concluída faz a mesma troca atômica.
10. **Erros guardados**: até 100 linhas rejeitadas por importação, com número da linha e motivo, sem o conteúdo da linha.
11. **Concorrência**: no máximo uma importação em validação ou processamento por tipo de arquivo; a segunda espera ou é recusada com mensagem clara.

## Depois da importação

- As visões leem só importações ativas; não há passo de "publicar".
- Os dados de governança continuam ligados aos itens pela `chave_item`.
- Se `vw_item` for materializada, atualizá-la ao fim de cada ativação.

## Segurança

- Só o perfil Administração envia, confirma, cancela, reativa e baixa originais.
- Validar extensão e conteúdo: CSV em texto UTF-8; o HTML é lido como texto e nunca é renderizado nem executado.
- Não confiar no nome do arquivo para montar caminhos; usar o identificador da importação.
- Registrar em log: identificador da importação, tipo, contagens, duração e estado. Não registrar linhas, e-mails ou nomes.

## Retenção

Proposta inicial (pendência P3): manter as cinco últimas importações concluídas de cada tipo no banco e os originais no blob por doze meses. Importações rejeitadas, canceladas e com falha podem ter as linhas apagadas de imediato; o registro e o original ficam para auditoria.
