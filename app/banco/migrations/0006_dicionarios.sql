-- Dicionários fechados: o rótulo e a descrição vêm daqui para a tela. Mudam por migration.

create table natureza (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true,
  rotulo_curto text not null
);

insert into natureza (codigo, rotulo, rotulo_curto, descricao, ordem) values
  ('produto_mercado', 'Produto de mercado', 'Mercado', 'Software pronto, comprado ou assinado de um fornecedor, ou software livre.', 0),
  ('modulo', 'Módulo de plataforma', 'Módulo', 'Parte do mesmo fabricante, ativada dentro de outro sistema. Segue o contrato e a infraestrutura dele.', 1),
  ('extensao', 'Extensão de plataforma', 'Extensão', 'Complemento de outro fornecedor, ou ajuste feito para a Aegea, instalado dentro de outro sistema. Pode quebrar quando esse sistema é atualizado.', 2),
  ('desenvolvida', 'Solução desenvolvida', 'Desenvolvida', 'Feita sob medida para a Aegea (por equipe interna, consultoria ou em ferramenta low-code) e usada por pessoas.', 3),
  ('automacao', 'Automação de processo', 'Automação', 'Feita para a Aegea e roda sozinha, sem ninguém operando: robô (RPA), fluxo ou script.', 4),
  ('automacao_to', 'Automação operacional (TO)', 'Automação TO', 'Lê ou comanda equipamentos de campo: SCADA, telemetria, historiador.', 5),
  ('dados', 'Dados e analytics', 'Dados', 'Usado para acompanhar ou decidir, com dados que vêm de outros sistemas: painéis, bases, modelos.', 6),
  ('componente', 'Componente técnico', 'Componente', 'Serve a outros sistemas ou à própria TI: identidade, rede, segurança, integração.', 7);

create table modelo_gestao (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true,
  rotulo_curto text not null,
  fora_da_ti boolean not null default false
);

insert into modelo_gestao (codigo, rotulo, rotulo_curto, descricao, fora_da_ti, ordem) values
  ('ti', 'Gerida pela TI', 'TI', 'A TI dá suporte (equipe própria ou terceirizada). A área de negócio define as prioridades.', false, 0),
  ('compartilhada', 'Gerida por negócio e tecnologia', 'Negócio + TI', 'A área de negócio cuida das configurações e dos usuários; a TI cuida de infraestrutura, integrações e segurança.', false, 1),
  ('fornecedor', 'Gerida pelo negócio com fornecedor', 'Negócio + fornecedor', 'A área contratou e o fornecedor dá suporte. A TI não opera, mas indica um ponto focal para cadastro, acessos e segurança.', true, 2),
  ('isolada', 'Ferramenta isolada do negócio', 'Isolada no negócio', 'Usada só pela área, no próprio computador (ex.: software de modelagem), sem suporte contratado nem integração.', true, 3);

create table camada_arquitetura (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true,
  subtitulo text
);

insert into camada_arquitetura (codigo, rotulo, subtitulo, ordem) values
  ('front', 'Canais e front-end', 'portais, apps, URA, chatbot', 0),
  ('app', 'Aplicações de negócio', 'ERP, CRM, sistemas das áreas', 1),
  ('integ', 'Integração e automação', 'APIs, barramentos, robôs (RPA)', 2),
  ('dados', 'Dados e analytics', 'bases, painéis, modelos', 3),
  ('to', 'Operação (TO)', 'SCADA, telemetria, historiador', 4),
  ('infra', 'Plataforma e infra', 'identidade, rede, endpoints, nuvem', 5),
  ('seg', 'Segurança', 'firewall, EDR, cofre de senhas, SIEM', 6);

create table hospedagem (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true,
  subtitulo text,
  e_pendencia boolean not null default false
);

insert into hospedagem (codigo, rotulo, subtitulo, e_pendencia, ordem) values
  ('saas', 'SaaS do fornecedor', 'o fornecedor hospeda', false, 0),
  ('azure', 'Nuvem Aegea (Azure)', 'aparece no Cost Management', false, 1),
  ('onprem', 'On-prem', 'datacenter próprio', false, 2),
  ('ot', 'Unidades operacionais', 'ETAs, ETEs e elevatórias', false, 3),
  ('confirmar', 'A confirmar', 'ninguém informou ainda', true, 4);

-- `conta_na_base`: só o que está em uso, implantação ou substituição entra nas contas das telas.

create table situacao_ativo (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true,
  conta_na_base boolean not null default false
);

insert into situacao_ativo (codigo, rotulo, conta_na_base, ordem) values
  ('implementacao', 'Em implantação', true, 0),
  ('em-uso', 'Em produção', true, 1),
  ('substituicao', 'Em substituição', true, 2),
  ('desativado', 'Descontinuado', false, 3),
  ('confirmar', 'A confirmar', false, 4);

-- `faixa` é a que a divergência criticidade × tolerância compara (§8.2 das regras).

create table criticidade (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true,
  faixa smallint not null
);

insert into criticidade (codigo, rotulo, descricao, faixa, ordem) values
  ('Crítica', 'Crítica', 'Se parar, interrompe na hora um serviço essencial ou uma obrigação regulatória.', 0, 0),
  ('Alta', 'Alta', 'Se parar, em até 4 horas afeta atendimento, operação, faturamento ou obrigação regulatória.', 0, 1),
  ('Média', 'Média', 'Atrapalha, mas dá para contornar por até 1 dia útil.', 1, 2),
  ('Baixa', 'Baixa', 'Pode ficar parado mais de 1 dia útil sem impacto relevante.', 2, 3);

create table tolerancia_parada (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true,
  horas int not null
);

insert into tolerancia_parada (codigo, rotulo, horas, ordem) values
  ('Imediato', 'Imediato', 0, 0),
  ('Até 1 h', 'Até 1 h', 1, 1),
  ('Até 4 h úteis', 'Até 4 h úteis', 4, 2),
  ('1 dia útil', '1 dia útil', 24, 3),
  ('2 dias úteis', '2 dias úteis', 48, 4),
  ('1 semana', '1 semana', 168, 5),
  ('1 mês', '1 mês', 720, 6);

create table profundidade (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true,
  nivel smallint not null,
  meses_do_selo smallint not null,
  tempo_estimado text
);

insert into profundidade (codigo, rotulo, descricao, nivel, meses_do_selo, tempo_estimado, ordem) values
  ('basica', 'Básica', 'Selo de qualidade renovado a cada 12 meses pelo responsável técnico.', 0, 12, 'nada além desta tela', 0),
  ('intermediaria', 'Intermediária', 'Selo de qualidade renovado a cada 12 meses pelo responsável técnico.', 1, 12, '~15–20 min', 1),
  ('profunda', 'Profunda', 'Selo de qualidade renovado a cada 6 meses pelo responsável técnico.', 2, 6, '~45 min', 2);

create table tipo_tecnologia (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true
);

insert into tipo_tecnologia (codigo, rotulo, ordem) values
  ('produto', 'Release de produto', 0),
  ('banco', 'Banco de dados', 1),
  ('so', 'Sistema operacional', 2),
  ('runtime', 'Plataforma ou runtime', 3),
  ('framework', 'Framework ou linguagem', 4),
  ('ot', 'Controlador ou SCADA', 5);

create table radar (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true,
  gravidade smallint not null
);

insert into radar (codigo, rotulo, descricao, gravidade, ordem) values
  ('adotar', 'Adotar', 'Padrão para sistemas novos', 0, 0),
  ('manter', 'Manter', 'Pode continuar; não usar em sistema novo', 1, 1),
  ('evitar', 'Evitar', 'Planejar a saída; não usar em sistema novo', 2, 2),
  ('proibido', 'Proibido', 'Sair com prioridade; bloqueia sistema novo', 3, 3);

-- Nome que parece tecnologia e não ativo (§1 das regras).

create table termo_de_tecnologia (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true
);

insert into termo_de_tecnologia (codigo, rotulo, ordem) values
  ('windows server', 'windows server', 0),
  ('sql server', 'sql server', 1),
  ('oracle database', 'oracle database', 2),
  ('postgresql', 'postgresql', 3),
  ('mysql', 'mysql', 4),
  ('red hat', 'red hat', 5),
  ('rhel', 'rhel', 6),
  ('linux', 'linux', 7),
  ('ubuntu', 'ubuntu', 8),
  ('.net', '.net', 9),
  ('java', 'java', 10),
  ('python', 'python', 11),
  ('php', 'php', 12),
  ('node', 'node', 13),
  ('angular', 'angular', 14),
  ('react', 'react', 15),
  ('hana', 'hana', 16),
  ('tomcat', 'tomcat', 17),
  ('jboss', 'jboss', 18),
  ('iis', 'iis', 19),
  ('apache', 'apache', 20),
  ('nginx', 'nginx', 21),
  ('kubernetes', 'kubernetes', 22),
  ('docker', 'docker', 23);

create table palavra_de_ativo (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true
);

insert into palavra_de_ativo (codigo, rotulo, ordem) values
  ('robô', 'robô', 0),
  ('robo', 'robo', 1),
  ('bot', 'bot', 2),
  ('chatbot', 'chatbot', 3),
  ('portal', 'portal', 4),
  ('app', 'app', 5),
  ('aplicativo', 'aplicativo', 6),
  ('sistema', 'sistema', 7),
  ('painel', 'painel', 8),
  ('dashboard', 'dashboard', 9),
  ('fluxo', 'fluxo', 10),
  ('automação', 'automação', 11),
  ('integração', 'integração', 12),
  ('serviço', 'serviço', 13),
  ('api', 'api', 14),
  ('site', 'site', 15),
  ('módulo', 'módulo', 16),
  ('relatório', 'relatório', 17);

create table termo_do_glossario (
  codigo text primary key,
  rotulo text not null,
  descricao text,
  ordem smallint not null,
  ativo boolean not null default true,
  grupo text not null,
  termo text not null,
  definicao text not null
);

insert into termo_do_glossario (codigo, rotulo, grupo, termo, definicao, ordem) values
  ('ativo', 'Ativo', 'Inventário e ficha', 'Ativo', 'Tudo o que a TI ou uma área usa ou opera e que pode parar: sistema, módulo, robô, painel, instância, equipamento. Tem responsável e ficha. Entra pelo Registro de ativo. Ex.: o SAP S/4 HANA da Aegea. A versão de software por baixo dele (S/4HANA 2023) é uma tecnologia.', 0),
  ('ficha', 'Ficha', 'Inventário e ficha', 'Ficha', 'A página de um ativo, com tudo o que se sabe sobre ele. É preenchida em até 5 camadas.', 1),
  ('camadas-1-a-5-da-ficha', 'Camadas 1 a 5 da ficha', 'Inventário e ficha', 'Camadas 1 a 5 da ficha', '1 · Paisagem (o básico), 2 · Dependências, 3 · Responsáveis e contrato, 4 · Impactos e continuidade, 5 · Dados e segurança.', 2),
  ('profundidade-basica-intermediaria-profunda', 'Profundidade (básica, intermediária, profunda)', 'Inventário e ficha', 'Profundidade (básica, intermediária, profunda)', 'Quanto da ficha é pedido. Depende de 4 perguntas: quanto mais “sim”, mais completa. A básica pede a Camada 1 (dependências são opcionais); a profunda pede tudo e inclui entrevistas.', 3),
  ('natureza-do-ativo', 'Natureza do ativo', 'Inventário e ficha', 'Natureza do ativo', 'O que o ativo é: produto de mercado, módulo, extensão, solução desenvolvida, automação, automação operacional (TO), dados ou componente técnico. Define quais perguntas a ficha terá.', 4),
  ('modelo-de-gestao', 'Modelo de gestão', 'Inventário e ficha', 'Modelo de gestão', 'Quem administra e quem dá suporte: a TI, a área de negócio com a TI, a área com um fornecedor, ou a própria área sozinha.', 5),
  ('classificacao-e-reclassificacao', 'Classificação e reclassificação', 'Inventário e ficha', 'Classificação e reclassificação', 'A natureza, a gestão e a profundidade são definidas uma vez, no registro do ativo. Para mudar, pede-se uma reclassificação, aprovada pela Arquitetura.', 6),
  ('fila-de-classificacao', 'Fila de classificação', 'Inventário e ficha', 'Fila de classificação', 'Ativos com alguma resposta “Não sei” na classificação. A Peers confirma e conclui.', 7),
  ('selo-de-qualidade', 'Selo de qualidade', 'Inventário e ficha', 'Selo de qualidade', 'Confirmação de que a ficha descreve o ativo como ele está hoje. Vale por 6 ou 12 meses e cai sozinho se algo mudar depois da aprovação.', 8),
  ('divergencia', 'Divergência', 'Inventário e ficha', 'Divergência', 'Duas fontes dizem coisas diferentes sobre o mesmo dado (ex.: criticidade alta e tolerância de 1 semana). Precisa ser corrigida ou justificada.', 9),
  ('proposta-peers', 'Proposta Peers', 'Inventário e ficha', 'Proposta Peers', 'Valor sugerido pela Peers a partir dos dados disponíveis. Fica marcado até alguém confirmar.', 10),
  ('etiquetas-inventario-q2', 'Etiquetas [Inventário], [Q2]…', 'Inventário e ficha', 'Etiquetas [Inventário], [Q2]…', 'Mostram de onde veio cada informação: planilha das torres, questionários, entrevistas ou o próprio portal.', 11),
  ('q2-q4-q6-q7', 'Q2, Q4, Q6, Q7', 'Inventário e ficha', 'Q2, Q4, Q6, Q7', 'Questionários e entrevistas do levantamento: Q2 = aplicações (respondido pelo responsável); Q4 = infraestrutura; Q6 = segurança; Q7 = dados e integração.', 12),
  ('torre', 'Torre', 'Pessoas e organização', 'Torre', 'Cada uma das quatro grandes áreas da TI, com um líder.', 13),
  ('n2-e-owner', 'N2 e owner', 'Pessoas e organização', 'N2 e owner', 'Subárea de uma torre (a equipe de sustentação) e a pessoa que responde por ela.', 14),
  ('responsavel-tecnico', 'Responsável técnico', 'Pessoas e organização', 'Responsável técnico', 'Quem conhece e cuida do ativo na TI. Completa a ficha e, quando o ativo é da TI, aprova o selo.', 15),
  ('responsavel-de-negocio', 'Responsável de negócio', 'Pessoas e organização', 'Responsável de negócio', 'Quem decide prioridades e aprova mudanças do ponto de vista da área usuária.', 16),
  ('ponto-focal-na-ti', 'Ponto focal na TI', 'Pessoas e organização', 'Ponto focal na TI', 'Pessoa da TI que acompanha um ativo gerido fora da TI: cadastro, acessos, contrato e selo.', 17),
  ('bp-de-negocio', 'BP de negócio', 'Pessoas e organização', 'BP de negócio', 'Business Partner: pessoa da TI que faz a ponte com uma área de negócio.', 18),
  ('product-owner-po', 'Product Owner (PO)', 'Pessoas e organização', 'Product Owner (PO)', 'Pessoa que decide as prioridades e o que entra em cada versão de um produto digital.', 19),
  ('ams', 'AMS', 'Pessoas e organização', 'AMS', 'Suporte terceirizado de aplicações: uma empresa contratada mantém os sistemas no dia a dia.', 20),
  ('funcao-do-mapa-de-processos-capability', 'Função do mapa de processos (capability)', 'Mapa e tecnologia', 'Função do mapa de processos (capability)', 'Uma atividade do negócio no mapa de processos da Aegea (ex.: Faturamento). O Mapa de Capabilities mostra quais sistemas sustentam cada uma.', 21),
  ('lacuna-e-sobreposicao', 'Lacuna e sobreposição', 'Mapa e tecnologia', 'Lacuna e sobreposição', 'Lacuna: função sem nenhum sistema. Sobreposição: dois ou mais sistemas fazendo o mesmo papel.', 22),
  ('camada-de-arquitetura', 'Camada de arquitetura', 'Mapa e tecnologia', 'Camada de arquitetura', 'Em que parte da arquitetura o ativo está: canais, aplicações, integração, dados, operação (TO), infraestrutura ou segurança. Vem da classificação.', 23),
  ('onde-roda', 'Onde roda', 'Mapa e tecnologia', 'Onde roda', 'Onde fica o servidor ou o serviço: SaaS do fornecedor, Nuvem Aegea (Azure), datacenter próprio (on-prem) ou unidades operacionais.', 24),
  ('saas', 'SaaS', 'Mapa e tecnologia', 'SaaS', 'Software usado pela internet e hospedado pelo fornecedor (ex.: Salesforce). A Aegea não cuida de servidor.', 25),
  ('to-tecnologia-operacional', 'TO (tecnologia operacional)', 'Mapa e tecnologia', 'TO (tecnologia operacional)', 'Sistemas que leem ou comandam equipamentos de campo, como bombas, válvulas e sensores.', 26),
  ('scada', 'SCADA', 'Mapa e tecnologia', 'SCADA', 'Sistema que supervisiona e comanda a operação das unidades (ETAs, ETEs, elevatórias) em tempo real.', 27),
  ('rpa-robo', 'RPA (robô)', 'Mapa e tecnologia', 'RPA (robô)', 'Automação que repete tarefas de uma pessoa nos sistemas, sem ninguém operando.', 28),
  ('tecnologia-de-base', 'Tecnologia (de base)', 'Mapa e tecnologia', 'Tecnologia (de base)', 'Versão do software por baixo de um ativo: sistema operacional, banco de dados, linguagem, release do produto (ex.: S/4HANA 2023, a versão do SAP da Aegea; SQL Server 2022). Não tem responsável nem ficha. Fica no Catálogo de tecnologias; não confundir com ativo.', 29),
  ('fim-do-suporte-padrao-e-estendido', 'Fim do suporte (padrão e estendido)', 'Mapa e tecnologia', 'Fim do suporte (padrão e estendido)', 'Data em que o fabricante deixa de corrigir falhas e brechas. O estendido é um prazo extra, em geral pago.', 30),
  ('adotar-manter-evitar-proibido', 'Adotar, Manter, Evitar, Proibido', 'Mapa e tecnologia', 'Adotar, Manter, Evitar, Proibido', 'Posição da Arquitetura sobre cada tecnologia: usar em sistemas novos, pode continuar, planejar a saída, sair com prioridade.', 31),
  ('excecao-risco-aceito', 'Exceção (risco aceito)', 'Mapa e tecnologia', 'Exceção (risco aceito)', 'Autorização formal para continuar usando uma tecnologia sem suporte por um prazo, com motivo registrado.', 32),
  ('criticidade', 'Criticidade', 'Continuidade, contrato e segurança', 'Criticidade', 'O tamanho do problema se o ativo parar: crítica, alta, média ou baixa.', 33),
  ('tolerancia-a-parada-rto', 'Tolerância à parada (RTO)', 'Continuidade, contrato e segurança', 'Tolerância à parada (RTO)', 'Por quanto tempo a operação aguenta sem o ativo antes de virar um problema sério.', 34),
  ('rpo', 'RPO', 'Continuidade, contrato e segurança', 'RPO', 'Quanta informação pode ser perdida numa falha, contada a partir da última cópia de segurança.', 35),
  ('sla', 'SLA', 'Continuidade, contrato e segurança', 'SLA', 'Nível de serviço garantido em contrato, como o percentual de tempo em que o sistema fica no ar.', 36),
  ('contingencia', 'Contingência', 'Continuidade, contrato e segurança', 'Contingência', 'Jeito alternativo (em geral manual) de continuar o trabalho enquanto o sistema está parado.', 37),
  ('cmdb-servicenow', 'CMDB / ServiceNow', 'Continuidade, contrato e segurança', 'CMDB / ServiceNow', 'O ServiceNow é a ferramenta de chamados da TI; a CMDB é o cadastro técnico dentro dele. O portal guarda o código de cada ativo lá.', 38),
  ('lgpd', 'LGPD', 'Continuidade, contrato e segurança', 'LGPD', 'Lei Geral de Proteção de Dados: regras para guardar e usar dados de pessoas.', 39),
  ('sso', 'SSO', 'Continuidade, contrato e segurança', 'SSO', 'Login único: a pessoa entra com o mesmo usuário da rede da Aegea, sem senha separada.', 40),
  ('vpn-ztna', 'VPN / ZTNA', 'Continuidade, contrato e segurança', 'VPN / ZTNA', 'Acesso remoto seguro à rede da Aegea, de fora do escritório.', 41),
  ('it-score-gartner', 'IT Score (Gartner)', 'Continuidade, contrato e segurança', 'IT Score (Gartner)', 'Modelo de maturidade da TI usado na Avaliação. N2, N3 e N4 indicam o nível de maturidade de cada evidência.', 42);

comment on column situacao_ativo.conta_na_base is 'Só o que está em uso, implantação ou substituição entra nas contas das telas.';
comment on column modelo_gestao.fora_da_ti is 'Muda quem responde cada camada da ficha.';
comment on column hospedagem.e_pendencia is 'Ninguém informou: não vale como resposta de onde roda.';
comment on column criticidade.faixa is 'A divergência criticidade × tolerância compara esta faixa (§8.2 das regras).';
comment on column tolerancia_parada.horas is 'As horas que o protótipo calcula do texto; decidem a faixa da tolerância.';
comment on column profundidade.meses_do_selo is 'Validade do selo, contada da aprovação.';
comment on column radar.gravidade is 'Ordena o risco tecnológico: quanto maior, pior.';

grant select on natureza, modelo_gestao, camada_arquitetura, hospedagem, situacao_ativo, criticidade, tolerancia_parada, profundidade, tipo_tecnologia, radar, termo_de_tecnologia, palavra_de_ativo, termo_do_glossario to painel_app;
