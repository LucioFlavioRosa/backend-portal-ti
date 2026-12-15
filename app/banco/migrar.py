"""Aplica as migrations SQL e guarda o segredo de sessão, antes de a API atender.

A esteira da Aegea (AKS) não tem job de migração definido, e nos demais ambientes quem
aplica é um job da infra, em outro repositório. Aqui a própria imagem do back se prepara ao
subir, com a mesma identidade que a infra deu à aplicação.

DUAS RÉPLICAS SOBEM JUNTAS EM PRD. A trava consultiva do Postgres serializa: a segunda
espera a primeira terminar e encontra tudo aplicado. Sem ela, as duas tentariam a mesma
migration, e uma morreria no meio de um `create table` alheio.

CADA ARQUIVO NUMA TRANSAÇÃO SÓ, JUNTO DO SEU REGISTRO. Se o arquivo falha, nada dele fica e
ele não é marcado; a API não sobe, e o pod reinicia mostrando o erro no log.
"""

from __future__ import annotations

import logging
import secrets
from pathlib import Path

from sqlalchemy import Engine

from app.configuracao import AMBIENTES_DA_AEGEA

logger = logging.getLogger("painel_tecnologia.migracoes")

MIGRATIONS = Path(__file__).resolve().parent / "migrations"

#: As mesmas migrations, na forma que a identidade da Aegea consegue aplicar: sem extensão,
#: sem papel e sem `grant` (a identidade do back é dona da base). Os nomes são os mesmos de
#: `migrations/`; `tests/test_migrations_cabem_na_aegea.py` confere que as duas pastas andam
#: juntas.
MIGRATIONS_DA_AEGEA = Path(__file__).resolve().parent / "migrations_aegea"


def pasta_das_migrations(ambiente: str) -> Path:
    """A pasta de migrations do ambiente (dev, hml e prd da Aegea, ou a dos demais ambientes).

    Args:
        ambiente: o `AMBIENTE` da configuração, já em minúsculas.
    Returns:
        `migrations_aegea/` nos ambientes da Aegea; `migrations/` nos demais.
    """
    return MIGRATIONS_DA_AEGEA if ambiente in AMBIENTES_DA_AEGEA else MIGRATIONS

#: Número arbitrário e fixo: identifica a trava das migrations deste portal.
TRAVA_DAS_MIGRATIONS = 7_311_420_261

#: Controle de qual arquivo já entrou. Não está nas migrations porque é deste aplicador.
_CONTROLE = """
create table if not exists migracao_aplicada (
    nome text primary key,
    aplicada_em timestamptz not null default now()
)
"""

#: O segredo que assina o cookie de sessão. No banco porque a Aegea não entrega segredo ao
#: pod (sem Secret no namespace) e as réplicas precisam do MESMO valor: gerado em cada uma,
#: a sessão criada numa réplica seria recusada na outra.
_SEGREDOS = """
create table if not exists segredo_da_aplicacao (
    nome text primary key,
    valor text not null,
    criado_em timestamptz not null default now()
)
"""


def aplicar_migrations(engine: Engine, pasta: Path = MIGRATIONS) -> list[str]:
    """Aplica, em ordem alfabética, os arquivos ainda não registrados. Devolve os aplicados.

    Pelo cursor cru e sem parâmetros: `%` no SQL (`format('... %I')`) é literal.
    """
    aplicados: list[str] = []
    bruta = engine.raw_connection()
    try:
        with bruta.cursor() as cursor:
            cursor.execute("select pg_advisory_lock(%s)", (TRAVA_DAS_MIGRATIONS,))
            try:
                cursor.execute(_CONTROLE)
                bruta.commit()
                cursor.execute("select nome from migracao_aplicada")
                ja_aplicadas = {linha[0] for linha in cursor.fetchall()}
                bruta.commit()

                for arquivo in sorted(pasta.glob("*.sql")):
                    if arquivo.name in ja_aplicadas:
                        continue
                    logger.info("Aplicando a migration %s", arquivo.name)
                    try:
                        cursor.execute(arquivo.read_text(encoding="utf-8"))
                        cursor.execute(
                            "insert into migracao_aplicada (nome) values (%s)", (arquivo.name,)
                        )
                        bruta.commit()
                    except Exception:
                        bruta.rollback()
                        logger.exception("A migration %s falhou; nada dela ficou", arquivo.name)
                        raise
                    aplicados.append(arquivo.name)
            finally:
                cursor.execute("select pg_advisory_unlock(%s)", (TRAVA_DAS_MIGRATIONS,))
                bruta.commit()
    finally:
        bruta.close()

    logger.info("Migrations: %d aplicada(s) agora", len(aplicados))
    return aplicados


def obter_segredo_de_sessao(engine: Engine) -> str:
    """O segredo de sessão do ambiente: lê o guardado ou cria um na primeira subida.

    `on conflict do nothing` + releitura: se duas réplicas criarem juntas, vale o primeiro
    gravado, e as duas leem o mesmo.
    """
    bruta = engine.raw_connection()
    try:
        with bruta.cursor() as cursor:
            cursor.execute(_SEGREDOS)
            cursor.execute(
                "insert into segredo_da_aplicacao (nome, valor) values ('sessao', %s) "
                "on conflict (nome) do nothing",
                (secrets.token_urlsafe(48),),
            )
            cursor.execute("select valor from segredo_da_aplicacao where nome = 'sessao'")
            (valor,) = cursor.fetchone()
        bruta.commit()
    finally:
        bruta.close()
    return valor
