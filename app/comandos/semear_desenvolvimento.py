"""Um inventário pequeno e sintético, só para desenvolver.

Roda com `python -m app.comandos.semear_desenvolvimento`.

Recusa produção e banco fora do host local. Nenhum job de deploy o chama.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.banco.sessao import obter_fabrica_de_sessao
from app.banco.tabelas_ativos import Ativo
from app.banco.tabelas_organizacao import Area, Torre
from app.casos_de_uso import registrar_ativo
from app.casos_de_uso.provisionar_usuario import provisionar
from app.configuracao import Configuracao, obter_configuracao
from app.dominio.identidade import Perfil
from app.dominio.nome_do_ativo import nome_normalizado
from app.dominio.organizacao import codigo_do_nome
from app.esquemas.ativos import RegistroDeAtivo

#: Lista fechada: um nome qualquer sem ponto também pode ser um banco remoto.
HOSTS_LOCAIS = frozenset({"localhost", "127.0.0.1", "::1", "banco", "portal-ti-banco"})
TORRES = ("Torre de Exemplo Um", "Torre de Exemplo Dois")
AREAS = ("Área de Exemplo Comercial", "Área de Exemplo Operacional")
NAO_E_PRODUTO = {"produto": "nao"}
TRIAGEM_INTERMEDIARIA = ["sim", "sim", "nao", "nao"]


def conferir_ambiente(configuracao: Configuracao) -> None:
    if configuracao.producao:
        raise SystemExit("Este comando não roda em produção.")
    host = make_url(configuracao.banco_url).host or ""
    if host not in HOSTS_LOCAIS:
        raise SystemExit(f"Este comando só roda com banco local; o host é {host or 'vazio'}.")


def _garantir_torres(sessao: Session, autor_id) -> None:  # noqa: ANN001
    for nome in TORRES:
        codigo = codigo_do_nome(nome)
        if sessao.get(Torre, codigo) is None:
            sessao.add(Torre(id=codigo, nome=nome, ativo=True, versao=1, criado_por=autor_id))
    sessao.flush()


def _garantir_areas(sessao: Session, autor_id) -> list:  # noqa: ANN001
    ids = []
    for nome in AREAS:
        area = sessao.scalar(select(Area).where(Area.nome == nome))
        if area is None:
            area = Area(nome=nome, sinonimos=[], versao=1, criado_por=autor_id)
            sessao.add(area)
            sessao.flush()
        ids.append(area.id)
    return ids


def _registrar_se_faltar(sessao: Session, autor, areas: list, **corpo) -> None:  # noqa: ANN001, ANN003
    if sessao.scalar(
        select(Ativo.id).where(Ativo.nome_normalizado == nome_normalizado(corpo["nome"]))
    ):
        return
    dados = RegistroDeAtivo(
        descricao="Ativo sintético para desenvolvimento",
        areas=areas,
        # Para que serve é obrigatório: P001 (Novos Negócios) basta para o dado sintético.
        funcoes=["P001"],
        produto=NAO_E_PRODUTO,
        triagem=TRIAGEM_INTERMEDIARIA,
        situacao="em-uso",
        **corpo,
    )
    registrar_ativo.registrar(sessao, dados, autor)


def semear(sessao: Session) -> None:
    autor = provisionar(
        sessao,
        entra_object_id="semeador-local",
        email="semeador@exemplo.invalid",
        nome="Semeador local",
        papel_inicial=Perfil.PLATAFORMA,
    )
    _garantir_torres(sessao, autor.id)
    areas = _garantir_areas(sessao, autor.id)
    torre = codigo_do_nome(TORRES[0])

    _registrar_se_faltar(
        sessao,
        autor,
        areas,
        nome="Sistema de Exemplo Comprado",
        torre_id=torre,
        modelo_gestao="ti",
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "e", "quem": "fornecedor"},
    )
    pai = sessao.scalar(
        select(Ativo.id).where(
            Ativo.nome_normalizado == nome_normalizado("Sistema de Exemplo Comprado")
        )
    )
    _registrar_se_faltar(
        sessao,
        autor,
        areas,
        nome="Módulo de Exemplo",
        torre_id=torre,
        modelo_gestao="ti",
        respostas_do_registro={
            "campo": "nao",
            "dentro": "sim",
            "pai": str(pai),
            "quemDentro": "mesmo",
        },
    )
    _registrar_se_faltar(
        sessao,
        autor,
        areas,
        nome="Robô de Exemplo",
        modelo_gestao="compartilhada",
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "a", "quem": "area"},
    )
    _registrar_se_faltar(
        sessao,
        autor,
        areas,
        nome="Sistema de Exemplo na Fila",
        modelo_gestao="ti",
        respostas_do_registro={"campo": "nao", "dentro": "nao", "uso": "e", "quem": "ns"},
    )


def main() -> None:
    conferir_ambiente(obter_configuracao())
    with obter_fabrica_de_sessao()() as sessao:
        semear(sessao)
        sessao.commit()
    print("Inventário sintético pronto.")  # noqa: T201


if __name__ == "__main__":
    main()
