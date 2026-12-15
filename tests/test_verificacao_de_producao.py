"""A conferência de subida.

Único ponto do sistema que impede a aplicação de iniciar. Vale explicar por quê:
todo controle de segurança deste projeto depende de uma variável de ambiente
estar certa, e variável de ambiente é a parte do sistema que ninguém revisa —
sem teste, sem code review, e errando em silêncio. O serviço sobe, responde 200,
e a proteção não está lá.

Um contêiner que não inicia aparece em minutos no portal do Container App. Uma
allowlist de CORS com `localhost` dentro não aparece nunca.
"""

from __future__ import annotations

import pytest

from app.configuracao import Configuracao
from app.seguranca.verificacao_de_producao import (
    ConfiguracaoInsegura,
    conferir,
)

#: Uma produção que a conferência aceita inteira, para estragar um campo por vez.
#:
#: Precisa incluir `banco_url`: o padrão do código aponta para localhost, e a
#: conferência recusa isso em produção. Sem esta linha, todo teste desta suíte
#: falharia pelo motivo errado.
BANCO_GERENCIADO = (
    "postgresql+psycopg2://app:x@servidor.postgres.database.azure.com/painel"
    "?sslmode=require"
)


def producao(**ajustes) -> Configuracao:
    padrao = dict(
        ambiente="producao",
        auth_mock=False,
        origens_permitidas=["https://painel.aegea.com.br"],
        proxies_confiaveis=1,
        applicationinsights_connection_string="InstrumentationKey=algo",
        docs_publicos=False,
        banco_url=BANCO_GERENCIADO,
        # Segredo próprio: o padrão do código está no Git, e a conferência
        # de subida recusa produção com ele.
        sessao_secreta="x" * 48,
        # Sem tenant e client id ninguém entra; a identidade prova quem é o cliente.
        entra_tenant_id="tenant",
        entra_client_id="cliente",
        azure_client_id="id-da-identidade",
    )
    return Configuracao(_env_file=None, **{**padrao, **ajustes})


# -- como o cliente do SSO prova quem é ----------------------------------------


def test_sem_tenant_nao_sobe():
    """Sem a porta, não há para onde mandar ninguém."""
    with pytest.raises(ConfiguracaoInsegura) as erro:
        conferir(producao(entra_tenant_id=None))

    assert "ENTRA_TENANT_ID" in str(erro.value)


def test_sem_identidade_gerenciada_nao_sobe():
    """Sem ela, o tenant recusa a troca do `code` no meio do login."""
    with pytest.raises(ConfiguracaoInsegura) as erro:
        conferir(producao(azure_client_id=None))

    assert "AZURE_CLIENT_ID" in str(erro.value)


# -- fora de produção, nada acontece -------------------------------------------


def test_desenvolvimento_nao_e_conferido():
    """Os padrões de desenvolvimento SÃO os que a conferência recusa.

    `auth_mock=True` e `localhost` na allowlist são exatamente o ambiente local.
    Conferir fora de produção tornaria impossível rodar o projeto na máquina de
    quem desenvolve.
    """
    assert conferir(Configuracao(_env_file=None)) == []


# -- o que impede de subir -----------------------------------------------------


def test_auth_mock_em_producao_impede_a_subida():
    """O pior erro possível, e o mais fácil de cometer.

    Qualquer pessoa que alcance a URL entra como o usuário fixo de
    desenvolvimento — com o papel dele, sobre o escopo dele.
    """
    with pytest.raises(ConfiguracaoInsegura, match="AUTH_MOCK"):
        conferir(producao(auth_mock=True))


def test_diretorio_inventado_em_producao_impede_a_subida():
    """Quem administra concederia acesso a membros que não existem no grupo."""
    with pytest.raises(ConfiguracaoInsegura, match="DIRETORIO_MOCK"):
        conferir(producao(diretorio_mock=True))


GRUPOS_DOS_PERFIS = {
    "entra_grupo_superusuario_id": "g-super",
    "entra_grupo_owner_id": "g-owner",
    "entra_grupo_comum_id": "g-comum",
    "dominios_da_aegea": ["aegea.com.br"],
}


@pytest.mark.parametrize("dominios", [[], [" "]])
def test_perfil_pelo_grupo_sem_os_dominios_da_aegea_impede_a_subida(dominios):
    """Sem os domínios da casa ninguém é interno: todos virariam convidados."""
    with pytest.raises(ConfiguracaoInsegura, match="DOMINIOS_DA_AEGEA"):
        conferir(
            producao(perfis_pelo_entra=True, **{**GRUPOS_DOS_PERFIS, "dominios_da_aegea": dominios})
        )


@pytest.mark.parametrize(
    "faltando", ["entra_grupo_superusuario_id", "entra_grupo_owner_id", "entra_grupo_comum_id"]
)
def test_perfil_pelo_grupo_sem_os_tres_grupos_impede_a_subida(faltando):
    """Etapa GRP: com o modo ligado e um grupo faltando, ninguém teria aquele perfil."""
    with pytest.raises(ConfiguracaoInsegura, match="PERFIS_PELO_ENTRA"):
        conferir(producao(perfis_pelo_entra=True, **{**GRUPOS_DOS_PERFIS, faltando: None}))


def test_perfil_pelo_grupo_com_os_tres_grupos_sobe():
    conferir(producao(perfis_pelo_entra=True, **GRUPOS_DOS_PERFIS))


def test_perfil_pelo_grupo_usa_o_grupo_do_portal_como_comum():
    conferir(
        producao(
            perfis_pelo_entra=True,
            entra_grupo_id="g-portal",
            **{**GRUPOS_DOS_PERFIS, "entra_grupo_comum_id": None},
        )
    )


def test_modo_desligado_nao_exige_os_grupos():
    conferir(producao(perfis_pelo_entra=False))


@pytest.mark.parametrize("faltando", ["entra_tenant_id", "entra_client_id"])
def test_perfil_pelo_grupo_sem_a_graph_configurada_impede_a_subida(faltando):
    """Sem quem leia os grupos, ninguém perderia o perfil ao sair do grupo."""
    with pytest.raises(ConfiguracaoInsegura, match="PERFIS_PELO_ENTRA"):
        conferir(producao(perfis_pelo_entra=True, **{**GRUPOS_DOS_PERFIS, faltando: None}))


@pytest.mark.parametrize(
    "repetido",
    [
        {"entra_grupo_comum_id": "G-SUPER"},
        {"entra_grupo_owner_id": "g-comum"},
        {"entra_grupo_comum_id": None, "entra_grupo_id": "g-owner"},
    ],
)
def test_perfil_pelo_grupo_com_dois_perfis_no_mesmo_grupo_impede_a_subida(repetido):
    """Comum igual a Superusuário faria todo o grupo do portal virar superusuário."""
    with pytest.raises(ConfiguracaoInsegura, match="mesmo grupo"):
        conferir(producao(perfis_pelo_entra=True, **{**GRUPOS_DOS_PERFIS, **repetido}))


def test_com_o_modo_ligado_o_cache_de_autorizacao_vale_no_maximo_5_minutos():
    ligado = Configuracao(_env_file=None, perfis_pelo_entra=True, autorizacao_cache_segundos=900)
    desligado = Configuracao(_env_file=None, autorizacao_cache_segundos=900)
    curto = Configuracao(_env_file=None, perfis_pelo_entra=True, autorizacao_cache_segundos=0)
    assert ligado.autorizacao_cache_segundos == 300
    assert desligado.autorizacao_cache_segundos == 900
    assert curto.autorizacao_cache_segundos == 0


def test_localhost_na_allowlist_de_producao_impede_a_subida():
    """Com `allow_credentials=True`, uma origem a mais é uma porta a mais.

    Qualquer página servida em `localhost:5173` — na máquina de quem for — passa
    a poder ler esta API com a sessão de quem estiver logado no navegador.
    """
    with pytest.raises(ConfiguracaoInsegura, match="ORIGENS_PERMITIDAS"):
        conferir(producao(origens_permitidas=["https://painel.aegea.com.br", "http://localhost:5173"]))


def test_limite_de_taxa_desligado_em_producao_impede_a_subida():
    with pytest.raises(ConfiguracaoInsegura, match="LIMITE_DE_TAXA_LIGADO"):
        conferir(producao(limite_de_taxa_ligado=False))


def test_a_mensagem_diz_como_corrigir():
    """Recusar sem dizer o que fazer transforma a proteção em obstáculo.

    Quem encontra isto está com o deploy parado, provavelmente fora do
    expediente. A mensagem precisa bastar.
    """
    with pytest.raises(ConfiguracaoInsegura) as erro:
        conferir(producao(auth_mock=True))

    texto = str(erro.value)
    assert "AUTH_MOCK=false" in texto
    assert "Entra ID" in texto


def test_varios_problemas_saem_de_uma_vez():
    """Recusar um por vez faria o deploy falhar três vezes seguidas."""
    with pytest.raises(ConfiguracaoInsegura) as erro:
        conferir(
            producao(
                auth_mock=True,
                origens_permitidas=["http://localhost:5173"],
                limite_de_taxa_ligado=False,
            )
        )

    texto = str(erro.value)
    assert "AUTH_MOCK" in texto
    assert "ORIGENS_PERMITIDAS" in texto
    assert "LIMITE_DE_TAXA_LIGADO" in texto


# -- o que apenas avisa --------------------------------------------------------


def test_producao_correta_nao_gera_aviso():
    assert conferir(producao()) == []


def test_proxies_confiaveis_zero_apenas_avisa():
    """O acoplamento que erra em silêncio, e por isso não pode recusar.

    Com Front Door na frente e `PROXIES_CONFIAVEIS=0`, o limitador enxerga o IP
    do Front Door em toda requisição e o mundo inteiro divide um balde só — o
    serviço passa a devolver 429 para gente legítima. Mas zero é o valor CERTO
    quando a aplicação recebe conexão direta, e o código não tem como saber qual
    é o caso. Avisar é o máximo que dá para fazer com honestidade.
    """
    avisos = conferir(producao(proxies_confiaveis=0))
    assert [a.campo for a in avisos] == ["PROXIES_CONFIAVEIS"]


def test_hsts_desligado_em_producao_apenas_avisa():
    avisos = conferir(producao(HSTS_LIGADO=False))
    assert any(a.campo == "HSTS_LIGADO" for a in avisos)


def test_telemetria_vazia_apenas_avisa():
    """Sem telemetria nenhum alerta de segurança dispara — mas o painel funciona.

    Recusar aqui impediria de subir um ambiente de homologação sem recurso de
    Application Insights, o que é legítimo.
    """
    avisos = conferir(producao(applicationinsights_connection_string=None))
    assert any(a.campo == "APPLICATIONINSIGHTS_CONNECTION_STRING" for a in avisos)


# -- HSTS ----------------------------------------------------------------------


def test_hsts_liga_sozinho_em_producao():
    """Um `False` fixo pareceria seguro e seria o contrário.

    HSTS desligado em produção é o oposto do que se quer, e "depois eu ligo"
    não acontece. O padrão segue o ambiente; a variável ainda vence.
    """
    assert Configuracao(_env_file=None).hsts_ligado is False
    assert Configuracao(_env_file=None, ambiente="producao").hsts_ligado is True
    assert Configuracao(_env_file=None, ambiente="producao", HSTS_LIGADO=False).hsts_ligado is False


def test_include_subdomains_nao_liga_junto():
    """A metade perigosa do HSTS fica de fora até alguém pedir.

    Num domínio compartilhado como `aegea.com.br`, `includeSubDomains` obriga
    HTTPS em TODO subdomínio da companhia — inclusive nos que este time não
    conhece e que talvez ainda sirvam http. Derrubar sistema alheio a partir
    daqui não seria aceitável, e desfazer leva `max_age` inteiro.
    """
    assert Configuracao(_env_file=None, ambiente="producao").hsts_incluir_subdominios is False


# -- origens: parsear, não procurar substring ----------------------------------


@pytest.mark.parametrize(
    "origem",
    [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://[::1]:5173",       # loopback IPv6 — escapava da substring
        "http://0.0.0.0:5173",     # escapava
        "http://192.168.1.5:5173", # rede privada — escapava
        "http://painel.aegea.com.br",  # http puro com allow_credentials
        "https://10.0.0.4",
        "https://[::1]",
    ],
)
def test_origem_impropria_impede_a_subida(origem):
    """A origem é analisada, e não procurada por substring.

    Procurar `"localhost"` no texto deixa passar metade destes casos. O mais
    perigoso é `http://painel.aegea.com.br`: domínio legítimo, esquema errado —
    e com `allow_credentials=True` a sessão passa a trafegar a partir de página
    servida em claro.
    """
    with pytest.raises(ConfiguracaoInsegura, match="ORIGENS_PERMITIDAS"):
        conferir(producao(origens_permitidas=[origem]))


def test_dominio_com_localhost_no_nome_nao_e_falso_positivo():
    """O outro lado do erro: `https://localhost.aegea.com.br` é domínio comum.

    Recusar por conter a palavra impediria um deploy legítimo — e obrigaria a
    próxima pessoa a desligar a conferência inteira para subir.
    """
    assert conferir(producao(origens_permitidas=["https://localhost.aegea.com.br"])) == []


# -- banco ---------------------------------------------------------------------


def test_banco_echo_em_producao_impede_a_subida():
    """`echo` registra cada SQL COM OS PARÂMETROS.

    O termo pesquisado em `q=` e o conteúdo de `relato` iriam para o log e para
    a telemetria — exatamente os dados que o resto deste plano protege.
    """
    with pytest.raises(ConfiguracaoInsegura, match="BANCO_ECHO"):
        conferir(producao(banco_echo=True))


def test_banco_apontando_para_a_propria_maquina_impede_a_subida():
    """É o valor PADRÃO do código, o que torna o esquecimento provável.

    Esquecer `BANCO_URL` no Container App não dá erro de configuração: dá erro de
    conexão na primeira consulta — ou, pior, conecta num Postgres local se
    houver um no contêiner.
    """
    padrao_do_codigo = Configuracao(_env_file=None).banco_url
    with pytest.raises(ConfiguracaoInsegura, match="BANCO_URL"):
        conferir(producao(banco_url=padrao_do_codigo))


# -- os números do limite precisam limitar -------------------------------------


def test_reposicao_zero_impede_a_subida():
    """Limite ligado não é limite existente.

    Com reposição zero o balde nunca devolve ficha: depois da rajada inicial,
    quem for barrado fica barrado para sempre — inclusive gente legítima. E a
    espera calculada vira infinita, o que fazia o 429 virar 500.
    """
    with pytest.raises(ConfiguracaoInsegura, match="LIMITE_POR_IP_POR_SEGUNDO"):
        conferir(producao(limite_por_ip_por_segundo=0))


def test_capacidade_zero_impede_a_subida():
    with pytest.raises(ConfiguracaoInsegura, match="LIMITE_POR_USUARIO_CAPACIDADE"):
        conferir(producao(limite_por_usuario_capacidade=0))


@pytest.mark.parametrize("modo", ["", "?sslmode=prefer", "?sslmode=allow", "?sslmode=disable"])
def test_tls_frouxo_no_banco_impede_a_subida(modo):
    """`prefer` é a armadilha: parece seguro e não é.

    É o padrão do libpq quando ninguém define nada. Ele tenta TLS e, se o
    servidor recusar, **continua em texto claro sem avisar** — então quem
    estiver no caminho da rede só precisa recusar o TLS uma vez. `allow` é pior:
    tenta em claro primeiro.

    O tráfego entre o Container App e o Postgres carrega `relato` e o conteúdo das
    interações.
    """
    with pytest.raises(ConfiguracaoInsegura, match="BANCO_URL"):
        conferir(producao(banco_url=BANCO_GERENCIADO.replace("?sslmode=require", modo)))


@pytest.mark.parametrize("modo", ["require", "verify-ca", "verify-full"])
def test_tls_exigido_e_aceito(modo):
    assert conferir(producao(banco_url=BANCO_GERENCIADO.replace("require", modo))) == []


# -- o caminho REAL: variável de ambiente --------------------------------------


def test_configuracao_e_lida_do_ambiente_de_verdade(monkeypatch):
    """Os outros testes montam a configuração por argumento; produção não.

    Se alguém trocar um alias ou o `model_config`, `Configuracao(_env_file=None, ambiente=...)`
    continua verde enquanto `AMBIENTE=producao` no Container App deixa de ser
    lido — e a conferência inteira passa a não rodar, em silêncio.
    """
    for variavel, valor in {
        "AMBIENTE": "producao",
        "AUTH_MOCK": "false",
        "PROXIES_CONFIAVEIS": "1",
        "HSTS_LIGADO": "false",
        "BANCO_ECHO": "true",
    }.items():
        monkeypatch.setenv(variavel, valor)

    lida = Configuracao(_env_file=None)
    assert lida.producao
    assert lida.auth_mock is False
    assert lida.proxies_confiaveis == 1
    assert lida.hsts_ligado is False
    assert lida.banco_echo is True


# -- os quatro baldes, e nao dois ----------------------------------------------


def test_os_quatro_limites_invalidos_aparecem_todos():
    """Os quatro limites sao quatro verificacoes, e nao dois lacos.

    Um laco por balde, com `return` no primeiro invalido, faz uma configuracao
    que zera IP E USUARIO acusar so o IP.

    O CUSTO DISSO NAO E COSMETICO: quem corrigisse o que a mensagem apontou
    subiria de novo e levaria o segundo erro na cara, com o servico fora do ar
    no meio. A conferencia existe para dizer TUDO de uma vez.

    Nenhum teste pegou. Este pega.
    """
    with pytest.raises(ConfiguracaoInsegura) as erro:
        conferir(
            producao(
                limite_por_ip_por_segundo=0,
                limite_por_ip_capacidade=0,
                limite_por_usuario_por_segundo=0,
                limite_por_usuario_capacidade=0,
            )
        )

    mensagem = str(erro.value)
    for campo in (
        "LIMITE_POR_IP_POR_SEGUNDO",
        "LIMITE_POR_IP_CAPACIDADE",
        "LIMITE_POR_USUARIO_POR_SEGUNDO",
        "LIMITE_POR_USUARIO_CAPACIDADE",
    ):
        assert campo in mensagem, f"{campo} sumiu da conferencia"


def test_so_o_balde_do_usuario_invalido_e_acusado():
    """A prova negativa: acusar os quatro sempre seria tao inutil quanto um."""
    with pytest.raises(ConfiguracaoInsegura) as erro:
        conferir(producao(limite_por_usuario_capacidade=0))

    mensagem = str(erro.value)
    assert "LIMITE_POR_USUARIO_CAPACIDADE" in mensagem
    assert "LIMITE_POR_IP" not in mensagem


# -- o que não é local é conferido (auditoria de 25/11/2026) --------------------


@pytest.mark.parametrize(
    "ambiente", ["hml", "homologacao", "dev", "prod", "Producao", " producao ", "qualquer"]
)
def test_ambiente_que_nao_e_local_e_conferido(ambiente):
    """Antes, só o texto exato `producao` era conferido: `hml` subia com o mock ligado."""
    with pytest.raises(ConfiguracaoInsegura, match="AUTH_MOCK"):
        conferir(producao(ambiente=ambiente, auth_mock=True))


@pytest.mark.parametrize("ambiente", ["desenvolvimento", "local", "teste", " Local "])
def test_ambiente_local_nao_e_conferido(ambiente):
    assert conferir(Configuracao(_env_file=None, ambiente=ambiente, auth_mock=True)) == []


def test_ambiente_nao_local_conta_como_producao_para_cookie_e_hsts():
    """O cookie `Secure` e o HSTS seguem `producao`: valem também em hml."""
    c = Configuracao(_env_file=None, ambiente="hml")
    assert c.producao is True and c.hsts_ligado is True
    assert Configuracao(_env_file=None).producao is False


def test_mock_vem_desligado_por_padrao():
    """Quem quer o mock pede: esquecer a variável não abre a porta."""
    assert Configuracao(_env_file=None).auth_mock is False


def test_segredo_ausente_nao_sobe_fora_do_local():
    """Sem a variável cada réplica sorteia o seu; implantado, a variável é obrigatória."""
    c = producao()
    sem_segredo = Configuracao(
        _env_file=None, **{k: getattr(c, k) for k in c.model_fields_set if k != "sessao_secreta"}
    )
    with pytest.raises(ConfiguracaoInsegura, match="SESSAO_SECRETA"):
        conferir(sem_segredo)


def test_segredo_sorteado_nao_e_previsivel():
    um = Configuracao(_env_file=None).sessao_secreta
    outro = Configuracao(_env_file=None).sessao_secreta
    assert um != outro and len(um) >= 32


def test_segredo_publicado_no_git_nao_sobe():
    with pytest.raises(ConfiguracaoInsegura, match="SESSAO_SECRETA"):
        conferir(producao(sessao_secreta="desenvolvimento-nao-use-em-producao"))


def test_segredo_lido_do_ambiente_conta_como_configurado(monkeypatch):
    monkeypatch.setenv("SESSAO_SECRETA", "y" * 48)
    assert "sessao_secreta" in Configuracao(_env_file=None).model_fields_set


def test_mock_sem_ambiente_declarado_nao_sobe():
    """Revisão do Codex: sem AMBIENTE, o padrão local pulava a conferência com o mock ligado."""
    with pytest.raises(ConfiguracaoInsegura, match="AMBIENTE"):
        conferir(Configuracao(_env_file=None, auth_mock=True))
    with pytest.raises(ConfiguracaoInsegura, match="DIRETORIO_MOCK"):
        conferir(Configuracao(_env_file=None, diretorio_mock=True))


def test_ambiente_lido_do_ambiente_conta_como_declarado(monkeypatch):
    monkeypatch.setenv("AMBIENTE", "local")
    monkeypatch.setenv("AUTH_MOCK", "true")
    assert conferir(Configuracao(_env_file=None)) == []
