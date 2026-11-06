-- Resposta limpa fica com valor vazio: a versão nunca volta, e a gravação de quem ficou com a
-- tela velha cai em 409. Por isso, sem `delete` em `resposta`. Evidência segue o MODELO §9.
revoke delete on resposta from painel_app;
grant update, delete on evidencia to painel_app;