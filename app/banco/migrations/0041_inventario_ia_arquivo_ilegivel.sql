-- Inventário de Agentes de IA, etapa IA-3.
--
-- 1. Motivo de recusa `arquivo_ilegivel` (IA-D18): um campo que abre aspas e não fecha até o fim
--    recusa o arquivo inteiro, com a linha e a coluna na mensagem.
-- 2. A aplicação não lê a coluna `instrucoes` (IA-D3): o direito de leitura passa a ser por
--    coluna, e as visões continuam mostrando só `tem_instrucoes`. A carga segue gravando a coluna.
-- Rodar de novo não muda nada.

alter table ia_importacao drop constraint if exists ia_importacao_motivo_rejeicao_check;
alter table ia_importacao add constraint ia_importacao_motivo_rejeicao_check check (
  motivo_rejeicao in (
    'tipo_nao_reconhecido', 'tipo_divergente', 'arquivo_vazio', 'muitas_linhas_rejeitadas',
    'bloco_json_ausente', 'arquivo_ilegivel'));

revoke select on ia_agente_inventario from painel_app;
grant select (importacao_id, title_id, nome, status, canais, criado_em, modificado_em, publisher,
  publisher_type, versao, owner_upn, descricao, plataforma, creator_id, creator_upn,
  environment_id, bot_id, foundry_resource_id, tem_custom_actions, custom_actions, entra_agent_id,
  sensibilidade, le_sharepoint_onedrive, itens_sharepoint_onedrive, pode_graph_connector,
  gera_imagens, usa_code_interpreter, tem_arquivos, arquivos_carregados, grupos_compartilhados,
  usuarios_compartilhados, deployment, run_time, riscos, usuarios_ativos, total_sessoes,
  taxa_excecao_pct, ultimo_uso, colunas_extras, linha_origem)
  on ia_agente_inventario to painel_app;
