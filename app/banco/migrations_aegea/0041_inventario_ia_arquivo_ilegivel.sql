-- Versão da Aegea de migrations/0041_inventario_ia_arquivo_ilegivel.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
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

