-- Documentação anexada no Blob em vez de link, e faixas de custo sem sobreposição
-- (decisões do dono do produto, 17/11/2026). Nenhuma resposta é apagada: o link que já foi
-- informado fica em `resposta.complemento` e a ficha continua mostrando.

update pergunta set
  aceita_evidencia = true,
  rotulo_do_complemento = null,
  dica = 'Se sim, anexe os documentos: manual, arquitetura, procedimentos.'
 where id = 'i10';

-- R$ 100 mil e R$ 500 mil cabiam em duas faixas.
update pergunta set opcoes =
  '["Até R$ 100 mil", "Acima de R$ 100 mil até R$ 500 mil", "Acima de R$ 500 mil até R$ 2 milhões", "Acima de R$ 2 milhões"]'::jsonb
 where id = 'o9';

-- A faixa antes do centro de custo (as duas estavam na mesma posição).
update pergunta set ordem = 17 where id = 'o10';

-- conversoes: inicio
-- Idempotente. O valor anterior fica em `ativo_auditoria` (gatilho da 0012).
update resposta set
  valor = to_jsonb(case valor #>> '{}'
    when 'De R$ 100 mil a R$ 500 mil' then 'Acima de R$ 100 mil até R$ 500 mil'
    when 'De R$ 500 mil a R$ 2 milhões' then 'Acima de R$ 500 mil até R$ 2 milhões'
  end),
  versao = versao + 1
 where pergunta_id = 'o9'
   and jsonb_typeof(valor) = 'string'
   and valor #>> '{}' in ('De R$ 100 mil a R$ 500 mil', 'De R$ 500 mil a R$ 2 milhões');

-- O número de usuários com espaço de milhar ("1 050"), que a 0023 deixou como texto.
update resposta set
  valor = to_jsonb(regexp_replace(substring(valor #>> '{}' from '^\s*([0-9][0-9 ]*)'), '\s', '', 'g')),
  versao = versao + 1
 where pergunta_id = 'o5'
   and not nao_sei
   and jsonb_typeof(valor) = 'string'
   and valor #>> '{}' ~ '^\s*[0-9]{1,3}( [0-9]{3})+\s*(usu[áa]rios?( ativos)?)?\s*$';
-- conversoes: fim
