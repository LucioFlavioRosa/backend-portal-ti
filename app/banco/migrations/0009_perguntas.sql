-- As perguntas das camadas 2 a 5: estrutura do modelo, muda por migration, não pela tela.
-- Os textos são os do protótipo v55; `a1`, `m1` e `i3`, removidas no v54, não entram.

create table pergunta (
  id text primary key,
  camada smallint not null check (camada between 2 and 5),
  secao text not null,
  texto text not null,
  nivel text not null references profundidade(codigo) check (nivel in ('intermediaria', 'profunda')),
  opcional_na_basica boolean not null default false,
  tipo_resposta text not null check (tipo_resposta in ('texto', 'opcoes', 'mes', 'dependencias')),
  tipo_dependencia text,
  opcoes jsonb,
  dica text,
  exemplo text,
  so_para_naturezas text[],
  ordem smallint not null
);

create table pergunta_dispensa (
  pergunta_id text not null references pergunta(id),
  por text not null check (por in ('natureza', 'gestao')),
  codigo text not null,
  motivo text not null,
  primary key (pergunta_id, por, codigo)
);

create table pergunta_variante (
  pergunta_id text not null references pergunta(id),
  por text not null check (por in ('natureza', 'gestao')),
  codigo text not null,
  texto text,
  dica text,
  primary key (pergunta_id, por, codigo)
);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('d1', 2, 'dep', 'Com quais sistemas ele troca informações (recebe de ou envia para)?', 'intermediaria', true, 'dependencias', 'dados', null, null, null, null, 1);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('d2', 2, 'dep', 'De quais serviços de infraestrutura ele depende para funcionar?', 'intermediaria', true, 'dependencias', 'infra', null, null, null, null, 2);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('d3', 2, 'dep', 'Se ele parar, quais sistemas e funções do negócio param junto?', 'intermediaria', true, 'dependencias', 'impacto', null, null, null, null, 3);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('d4', 2, 'dep', 'Como as informações chegam e saem em cada integração (meio, frequência e quem cuida)?', 'profunda', false, 'dependencias', 'fluxos', null, null, null, null, 4);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('d5', 2, 'dep', 'Ele alimenta algum relatório ou indicador oficial? Qual?', 'profunda', false, 'texto', null, null, null, 'Ex.: indicador regulatório de perdas', null, 5);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('a2', 2, 'dep', 'O que faz ele começar a rodar?', 'intermediaria', false, 'opcoes', null, '["Agenda fixa", "Evento (e-mail, arquivo, registro novo)", "Manual, sob demanda"]'::jsonb, null, null, array['automacao']::text[], 6);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('t1', 2, 'dep', 'Que unidades e processos físicos ele controla ou monitora?', 'intermediaria', false, 'texto', null, null, null, 'Ex.: ETA Guariroba e 32 elevatórias de esgoto', array['automacao_to']::text[], 7);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('t2', 2, 'dep', 'A rede dos equipamentos de campo é separada da rede do escritório?', 'intermediaria', false, 'opcoes', null, '["Sim, segregada com firewall", "Parcialmente", "Não"]'::jsonb, 'Separar as redes impede que um problema no escritório (como um vírus) chegue aos equipamentos da operação.', null, array['automacao_to']::text[], 8);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('b1', 2, 'dep', 'Quem usa o resultado?', 'intermediaria', false, 'texto', null, null, null, 'Ex.: diretoria de operações; relatório regulatório mensal', array['dados']::text[], 9);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('b2', 2, 'dep', 'Com que frequência é atualizado?', 'profunda', false, 'opcoes', null, '["Tempo real", "Diário", "Semanal ou mensal", "Sob demanda"]'::jsonb, null, null, array['dados']::text[], 10);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('o1', 3, 'donos', 'Quem substitui o responsável técnico e consegue operar ou corrigir quando ele não está?', 'intermediaria', false, 'texto', null, null, null, 'Nome ou “ninguém”', null, 11);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('o2', 3, 'donos', 'Quem dá suporte no dia a dia?', 'intermediaria', false, 'opcoes', null, '["Equipe interna da Aegea", "AMS (sustentação terceirizada)", "Fornecedor do produto", "Misto: interna + terceiros", "Área de negócio + TI", "A própria área de negócio"]'::jsonb, null, null, null, 12);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('o3', 3, 'donos', 'Quando vence o contrato ou a licença?', 'intermediaria', false, 'mes', null, null, null, null, null, 13);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('o4', 3, 'donos', 'Fornecedor, tipo de contrato e contato para abrir chamados', 'profunda', false, 'texto', null, null, null, 'Ex.: SaaS por assinatura; suporte 24×7 pelo portal', null, 14);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('o5', 3, 'donos', 'Quantas pessoas usam e quantas licenças foram contratadas?', 'profunda', false, 'texto', null, null, null, 'Ex.: 1.200 licenças, 1.050 usuários ativos', null, 15);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('o6', 3, 'donos', 'Custo anual aproximado e centro de custo', 'profunda', false, 'texto', null, null, null, 'Ex.: R$ 480 mil/ano · CC 4100-TI', null, 16);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('o7', 3, 'donos', 'Em qual fila do ServiceNow os chamados dele são atendidos?', 'profunda', false, 'texto', null, null, null, 'Ex.: N2-Aplicações', null, 17);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('c1', 3, 'donos', 'Onde fica o código-fonte?', 'intermediaria', false, 'opcoes', null, '["Repositório da Aegea (Azure DevOps / GitHub)", "Repositório do fornecedor ou da fábrica", "Não sabemos"]'::jsonb, null, null, array['desenvolvida', 'ext_aegea']::text[], 18);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('c2', 3, 'donos', 'Quem faz a manutenção e as melhorias?', 'intermediaria', false, 'opcoes', null, '["Time interno da Aegea", "Fábrica de software contratada", "Quem desenvolveu, sem contrato", "Ninguém hoje"]'::jsonb, null, null, array['desenvolvida', 'automacao', 'ext_aegea']::text[], 19);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('c3', 3, 'donos', 'Como uma versão nova é publicada?', 'profunda', false, 'opcoes', null, '["Esteira automatizada (CI/CD)", "Publicação manual", "Não sabemos"]'::jsonb, 'Esteira automatizada (CI/CD) = a publicação é feita por um processo automático e testado, sem passos manuais.', null, array['desenvolvida', 'ext_aegea']::text[], 20);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('m2', 3, 'donos', 'Está licenciado e em uso hoje?', 'intermediaria', false, 'opcoes', null, '["Licenciado e em uso", "Licenciado, sem uso", "Em implantação"]'::jsonb, null, null, array['modulo']::text[], 21);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('e1', 3, 'donos', 'Se uma atualização do sistema principal quebrar esta extensão, quem corrige?', 'intermediaria', false, 'opcoes', null, '["O fornecedor do add-on", "O time interno da Aegea", "A fábrica contratada", "Ninguém definido"]'::jsonb, null, null, array['extensao']::text[], 22);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('e3', 3, 'donos', 'Com quais versões do sistema principal o fornecedor do complemento garante que ele funciona?', 'profunda', false, 'texto', null, null, null, 'Ex.: S/4HANA 2022 e 2023', array['ext_terceiro']::text[], 23);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('p1', 3, 'donos', 'Quem é o Product Owner (a pessoa que decide as prioridades do produto)?', 'intermediaria', false, 'texto', null, null, null, 'Nome', array['produto']::text[], 24);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('p2', 3, 'donos', 'Qual métrica mostra se o produto está dando resultado?', 'profunda', false, 'texto', null, null, null, 'Ex.: % das faturas pagas pelo app', array['produto']::text[], 25);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('o8', 3, 'donos', 'Disponibilidade garantida em contrato pelo fornecedor (SLA)', 'profunda', false, 'opcoes', null, '["99,9% ou mais", "99,5%", "99% ou menos", "Sem SLA contratado", "Não se aplica (interno)"]'::jsonb, 'Percentual do tempo em que o fornecedor se compromete a manter o sistema no ar. Ex.: 99,5% permite cerca de 3,6 horas fora do ar por mês.', null, null, 26);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('i11', 4, 'impacto', 'Se houver uma falha, quanta informação pode ser perdida? (RPO)', 'intermediaria', false, 'opcoes', null, '["Nenhum (replicação contínua)", "Até 1 h", "Até 24 h", "Mais de 24 h", "Responsabilidade do fornecedor (SaaS)"]'::jsonb, 'Pense na última cópia de segurança: o que foi lançado depois dela se perde.', null, null, 27);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('i2', 4, 'impacto', 'Que efeito a parada dele causa na operação e nos clientes?', 'intermediaria', false, 'texto', null, null, null, 'Ex.: equipes de campo não recebem ordens de serviço', null, 28);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('i10', 4, 'impacto', 'Onde está a documentação?', 'intermediaria', false, 'texto', null, null, null, 'Link ou “não existe”', null, 29);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('i4', 4, 'impacto', 'Se o servidor principal falhar, outro assume? (redundância)', 'profunda', false, 'opcoes', null, '["Sim, automática", "Sim, manual", "Não tem", "Responsabilidade do fornecedor (SaaS)"]'::jsonb, null, null, null, 30);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('i5', 4, 'impacto', 'Existe cópia de segurança (backup)? A restauração já foi testada?', 'profunda', false, 'opcoes', null, '["Restauração testada nos últimos 12 meses", "Existe, restauração nunca testada", "Não existe", "Responsabilidade do fornecedor (SaaS)"]'::jsonb, null, null, null, 31);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('i6', 4, 'impacto', 'Ele é monitorado? Por qual ferramenta, e quem recebe o alerta?', 'profunda', false, 'texto', null, null, null, 'Ex.: Zabbix → plantão N2', null, 32);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('i7', 4, 'impacto', 'Horário combinado para manutenções (janela de manutenção)', 'profunda', false, 'texto', null, null, null, 'Ex.: domingo 00h–04h', null, 33);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('i8', 4, 'impacto', 'Existe um jeito manual de continuar o trabalho se ele parar? (contingência)', 'profunda', false, 'opcoes', null, '["Sim, testada", "Sim, nunca testada", "Não existe"]'::jsonb, null, null, null, 34);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('i12', 4, 'impacto', 'Quando foi o último teste de recuperação de desastre?', 'profunda', false, 'mes', null, null, 'Teste em que o sistema é restaurado em outro ambiente para provar que ele volta a funcionar.', null, null, 35);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('e2', 4, 'impacto', 'Ela é testada a cada atualização do sistema principal?', 'intermediaria', false, 'opcoes', null, '["Sim, em todo ciclo de atualização", "Às vezes", "Não"]'::jsonb, null, null, array['extensao']::text[], 36);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('a5', 4, 'impacto', 'Se ele falhar, quem percebe e em quanto tempo?', 'intermediaria', false, 'texto', null, null, null, 'Ex.: a tesouraria, no fechamento do dia seguinte', array['automacao']::text[], 37);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('i9', 4, 'impacto', 'Problemas ou riscos já conhecidos', 'profunda', false, 'texto', null, null, null, 'Ex.: versão sem suporte do fabricante', null, 38);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('s1', 5, 'dados', 'Ele guarda ou usa dados pessoais?', 'intermediaria', false, 'opcoes', null, '["Sim, dado pessoal", "Sim, inclusive dado sensível", "Não"]'::jsonb, 'Dado pessoal: nome, CPF, endereço, telefone, histórico de consumo. Dado sensível: saúde, biometria, religião, origem racial.', null, null, 39);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('s2', 5, 'dados', 'Em que país os dados ficam guardados?', 'intermediaria', false, 'opcoes', null, '["Brasil", "Exterior", "Brasil e exterior"]'::jsonb, null, null, null, 40);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('s3', 5, 'dados', 'De onde ele pode ser acessado?', 'intermediaria', false, 'opcoes', null, '["Pela internet", "Internet e rede interna", "Só pela rede interna", "Rede interna ou VPN/ZTNA"]'::jsonb, 'VPN/ZTNA = acesso remoto seguro à rede da Aegea, de fora do escritório.', null, null, 41);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('s4', 5, 'dados', 'Como as pessoas entram no sistema (login)?', 'intermediaria', false, 'opcoes', null, '["SSO pelo Microsoft Entra ID", "Active Directory (LDAP / Kerberos)", "SSO + contas locais", "Senha própria do sistema"]'::jsonb, 'SSO = o mesmo login da rede da Aegea (Microsoft). Senha própria = usuário e senha que só valem neste sistema.', null, null, 42);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('a4', 5, 'dados', 'Com qual usuário o robô entra nos sistemas?', 'intermediaria', false, 'opcoes', null, '["Conta de serviço guardada no cofre de senhas", "Conta de serviço fora do cofre", "Conta de uma pessoa", "Não sabemos"]'::jsonb, 'É o principal risco de robôs: com a conta de uma pessoa, o robô para quando ela sai — ou mantém o acesso dela.', null, array['automacao']::text[], 43);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('s5', 5, 'dados', 'Quais perfis de acesso existem?', 'profunda', false, 'texto', null, null, null, 'Ex.: leitura, operador, administrador', null, 44);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('s6', 5, 'dados', 'Quem autoriza os acessos e de quanto em quanto tempo eles são revisados?', 'profunda', false, 'texto', null, null, null, 'Ex.: gestor da área, revisão semestral', null, 45);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('s7', 5, 'dados', 'Existem usuários compartilhados, contas de serviço ou chaves de acesso? Onde ficam guardados e quando são trocados?', 'profunda', false, 'texto', null, null, null, 'Ex.: 2 contas de serviço no cofre de senhas, troca anual', null, 46);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('s8', 5, 'dados', 'Por quanto tempo os dados são guardados?', 'profunda', false, 'opcoes', null, '["Até 1 ano", "1 a 5 anos", "Mais de 5 anos", "Sem política definida"]'::jsonb, null, null, null, 47);

insert into pergunta (id, camada, secao, texto, nivel, opcional_na_basica, tipo_resposta, tipo_dependencia, opcoes, dica, exemplo, so_para_naturezas, ordem) values
  ('s9', 5, 'dados', 'Existe informação que só está neste sistema?', 'profunda', false, 'texto', null, null, null, 'Ex.: histórico de leituras desde 2012', null, 48);

insert into pergunta_dispensa (pergunta_id, por, codigo, motivo) values
  ('i11', 'natureza', 'automacao', 'automação de processo'),
  ('i11', 'natureza', 'extensao', 'extensão de plataforma'),
  ('i11', 'natureza', 'modulo', 'módulo: herda da plataforma-pai'),
  ('i12', 'gestao', 'isolada', 'ferramenta isolada do negócio'),
  ('i12', 'natureza', 'extensao', 'extensão de plataforma'),
  ('i12', 'natureza', 'modulo', 'módulo: herda da plataforma-pai'),
  ('i4', 'gestao', 'isolada', 'ferramenta isolada do negócio'),
  ('i4', 'natureza', 'automacao', 'automação de processo'),
  ('i4', 'natureza', 'extensao', 'extensão de plataforma'),
  ('i4', 'natureza', 'modulo', 'módulo: herda da plataforma-pai'),
  ('i5', 'natureza', 'automacao', 'automação de processo'),
  ('i5', 'natureza', 'extensao', 'extensão de plataforma'),
  ('i5', 'natureza', 'modulo', 'módulo: herda da plataforma-pai'),
  ('i6', 'gestao', 'isolada', 'ferramenta isolada do negócio'),
  ('i6', 'natureza', 'automacao', 'coberta por “quem percebe a falha” (Camada 4)'),
  ('i7', 'gestao', 'isolada', 'ferramenta isolada do negócio'),
  ('i7', 'natureza', 'automacao', 'automação de processo'),
  ('o3', 'natureza', 'modulo', 'módulo: herda da plataforma-pai'),
  ('o4', 'natureza', 'modulo', 'módulo: herda da plataforma-pai'),
  ('o5', 'natureza', 'automacao', 'automação de processo'),
  ('o5', 'natureza', 'modulo', 'módulo: herda da plataforma-pai'),
  ('o6', 'natureza', 'modulo', 'módulo: herda da plataforma-pai'),
  ('o7', 'gestao', 'isolada', 'ferramenta isolada do negócio'),
  ('o8', 'gestao', 'isolada', 'ferramenta isolada do negócio'),
  ('o8', 'natureza', 'modulo', 'módulo: herda da plataforma-pai'),
  ('s2', 'natureza', 'automacao_to', 'automação operacional (to)'),
  ('s5', 'natureza', 'automacao', 'automação de processo'),
  ('s7', 'natureza', 'automacao', 'coberta por “com qual usuário o robô entra” (Camada 5)'),
  ('s8', 'natureza', 'automacao', 'automação de processo'),
  ('s9', 'natureza', 'automacao', 'automação de processo');

insert into pergunta_variante (pergunta_id, por, codigo, texto, dica) values
  ('d1', 'natureza', 'automacao', null, 'Registre os sistemas que o robô lê e aqueles em que ele grava.'),
  ('d2', 'natureza', 'automacao', null, 'Feito no Power Automate? A ligação com a Microsoft Power Platform já vem da ferramenta informada na Camada 1.'),
  ('d2', 'natureza', 'modulo', null, 'A infraestrutura da plataforma-pai já está na ficha dela: registre só o que for próprio do módulo.'),
  ('d3', 'natureza', 'automacao', null, 'Se o robô parar, o que deixa de acontecer no processo?'),
  ('i11', 'gestao', 'fornecedor', null, 'Responsabilidade do fornecedor: registre a evidência (contrato/SLA, relatório SOC 2 ou ISO 27001).'),
  ('i4', 'gestao', 'fornecedor', null, 'Responsabilidade do fornecedor: registre a evidência (contrato/SLA, relatório SOC 2 ou ISO 27001).'),
  ('i5', 'gestao', 'fornecedor', null, 'Responsabilidade do fornecedor: registre a evidência (contrato/SLA, relatório SOC 2 ou ISO 27001).'),
  ('i5', 'gestao', 'isolada', null, 'Ferramenta na estação do usuário: os arquivos de trabalho estão no OneDrive/SharePoint ou só no computador?'),
  ('o1', 'gestao', 'fornecedor', 'Quem mais na área sabe administrar o sistema e resolver problemas quando o responsável não está?', null),
  ('o1', 'gestao', 'isolada', 'Quem mais na área sabe usar, configurar e resolver problemas na ferramenta?', null),
  ('o2', 'gestao', 'compartilhada', null, 'Modelo compartilhado: normalmente “Área de negócio + TI”.'),
  ('o2', 'gestao', 'fornecedor', null, 'Modelo com fornecedor: normalmente “Fornecedor do produto”.'),
  ('o2', 'gestao', 'isolada', null, 'Ferramenta isolada: normalmente “A própria área de negócio”.'),
  ('o2', 'natureza', 'modulo', null, 'Normalmente o mesmo time que sustenta a plataforma-pai.'),
  ('o8', 'gestao', 'fornecedor', null, 'Está no contrato assinado pela área. Sem SLA, a Aegea não tem como cobrar a disponibilidade.'),
  ('s3', 'natureza', 'automacao_to', null, 'Considere também acesso remoto de fornecedores às unidades.'),
  ('s4', 'gestao', 'compartilhada', null, 'Se o negócio administra usuários com senha própria, o desligamento não remove o acesso automaticamente.'),
  ('s4', 'gestao', 'fornecedor', null, 'Ponto de atenção: com senha própria, quem sai da Aegea continua com acesso — o desligamento não remove o acesso automaticamente.'),
  ('s4', 'natureza', 'automacao', null, 'Para robôs, a conta usada é registrada na pergunta própria logo abaixo.');

comment on column pergunta.so_para_naturezas is 'Inclui as pseudonaturezas ext_aegea, ext_terceiro e produto.';
comment on column pergunta.opcional_na_basica is 'Na profundidade básica aparece, alimenta o Impacto e não vira pendência.';
comment on column pergunta_dispensa.motivo is 'Frase que a ficha mostra quando a pergunta não se aplica.';

grant select on pergunta, pergunta_dispensa, pergunta_variante to painel_app;
