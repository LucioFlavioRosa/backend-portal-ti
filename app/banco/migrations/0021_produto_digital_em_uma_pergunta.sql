-- Refinamento de campos, PR 4: produto digital vira uma pergunta só ("produto").
-- As três respostas antigas (po, backlog, metrica) ficam onde estão, para o histórico:
-- só se acrescenta a nova. As três "sim" valem "sim"; as três respondidas, com algum
-- "não", valem "não". Quem não respondeu as três continua sem resposta.
-- Idempotente: não mexe em quem já tem a resposta nova.

update ativo
set respostas_do_registro = jsonb_set(
  respostas_do_registro,
  '{produto,produto}',
  to_jsonb(
    case
      when respostas_do_registro #>> '{produto,po}' = 'sim'
       and respostas_do_registro #>> '{produto,backlog}' = 'sim'
       and respostas_do_registro #>> '{produto,metrica}' = 'sim'
      then 'sim'
      else 'nao'
    end
  )
)
where jsonb_typeof(respostas_do_registro -> 'produto') = 'object'
  and not (respostas_do_registro -> 'produto') ? 'produto'
  and respostas_do_registro #>> '{produto,po}' in ('sim', 'nao')
  and respostas_do_registro #>> '{produto,backlog}' in ('sim', 'nao')
  and respostas_do_registro #>> '{produto,metrica}' in ('sim', 'nao');
