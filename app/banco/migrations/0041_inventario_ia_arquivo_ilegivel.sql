-- Inventário de Agentes de IA: motivo de recusa `arquivo_ilegivel` (IA-P18, decidida em 08/12/2026).
--
-- A leitura não tem teto de tamanho por célula além do teto do arquivo; um campo que abre
-- aspas e não fecha até o fim recusa o arquivo inteiro, com a linha e a coluna na mensagem.
-- Rodar de novo não muda nada.

alter table ia_importacao drop constraint if exists ia_importacao_motivo_rejeicao_check;
alter table ia_importacao add constraint ia_importacao_motivo_rejeicao_check check (
  motivo_rejeicao in (
    'tipo_nao_reconhecido', 'tipo_divergente', 'arquivo_vazio', 'muitas_linhas_rejeitadas',
    'bloco_json_ausente', 'arquivo_ilegivel'));
