-- Versão da Aegea de migrations/0046_versoes_da_documentacao_antiga.sql: sem `grant`, `revoke` nem posse de função
-- (a identidade do back é dona da base, ver 0003).
-- A documentação antiga da i10 vira versões (decisão do dono do produto de 13/12/2026,
-- PENDENCIAS P103): o link guardado no complemento (até a 0024 a i10 aceitava link) e cada
-- evidência anexada à i10. Os números seguem a ordem de data, por ativo; a mais recente é a
-- atual. Nada se apaga: o complemento continua na resposta e a evidência continua na ficha.
--
-- Data do link: `respondida_em`, a única que a resposta guarda. O ativo que já tem alguma
-- versão fica de fora, para a migration não duplicar se rodar de novo.

insert into documentacao_versao (ativo_id, numero, tipo, url, evidencia_id, enviada_por, enviada_em)
select
  antiga.ativo_id,
  row_number() over (
    partition by antiga.ativo_id
    order by antiga.enviada_em, antiga.tipo desc, antiga.evidencia_id
  ),
  antiga.tipo,
  antiga.url,
  antiga.evidencia_id,
  antiga.enviada_por,
  antiga.enviada_em
from (
  select
    r.ativo_id,
    'link' as tipo,
    btrim(r.complemento) as url,
    null::uuid as evidencia_id,
    r.respondida_por as enviada_por,
    r.respondida_em as enviada_em
  from resposta r
  where r.pergunta_id = 'i10'
    and btrim(r.complemento) ~* '^https?://[^\s]+$'
    and char_length(btrim(r.complemento)) <= 2048
  union all
  select e.ativo_id, 'arquivo', null, e.id, e.enviada_por, e.enviada_em
  from evidencia e
  where e.pergunta_id = 'i10'
) antiga
where not exists (
  select 1 from documentacao_versao v where v.ativo_id = antiga.ativo_id
);
