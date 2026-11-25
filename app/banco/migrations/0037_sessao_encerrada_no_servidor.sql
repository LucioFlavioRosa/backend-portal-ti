-- Sair encerra a sessão também no servidor (auditoria de segurança de 25/11/2026).
--
-- O cookie é assinado e vale até expirar: antes, sair só apagava o cookie do navegador, e
-- uma cópia dele continuava valendo até 8 horas. Agora o cookie leva quando foi emitido, e
-- todo cookie emitido antes de `sessoes_validas_desde` é recusado. Nulo: nenhuma saída.
alter table usuario add column sessoes_validas_desde timestamptz;

grant update (sessoes_validas_desde) on usuario to painel_app;
