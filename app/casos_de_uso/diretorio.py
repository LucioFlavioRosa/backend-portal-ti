"""O grupo do Entra no portal: escolher responsáveis e conceder acesso antes do primeiro login.

Só o que veio da Graph vale: ninguém cria pessoa ou usuário com nome, e-mail ou `oid`
digitados aqui. O membro é sempre procurado de novo no grupo.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.banco.tabelas_acesso import Usuario
from app.banco.tabelas_organizacao import Pessoa
from app.casos_de_uso.provisionar_usuario import pre_cadastrar
from app.dominio.erros import Indisponivel, NaoEncontrado
from app.dominio.identidade import UsuarioAtual
from app.seguranca.diretorio_entra import Diretorio, DiretorioIndisponivel, Membro

SEM_GRUPO = (
    "O grupo do Entra ID ainda não foi configurado no portal. "
    "Peça a quem cuida da infraestrutura para definir ENTRA_GRUPO_ID."
)
GRAPH_FORA = "Não foi possível ler o grupo do Entra ID agora. Tente de novo em instantes."


@dataclass(frozen=True)
class MembroNoPortal:
    oid: str
    nome: str
    email: str
    #: Já está no cadastro de pessoas (pode ser escolhido como responsável).
    pessoa_id: UUID | None
    #: Já existe como usuário do portal (entrou ou foi preparado).
    usuario_id: UUID | None
    #: Tem papel concedido: entra no portal.
    tem_acesso: bool


def membros(
    sessao: Session, diretorio: Diretorio | None, q: str | None = None
) -> list[MembroNoPortal]:
    lista = _ler(diretorio)
    termo = (q or "").strip().lower()
    if termo:
        lista = [m for m in lista if termo in m.nome.lower() or termo in m.email.lower()]
    usuarios_por_oid = _usuarios_por_oid(sessao, lista)
    pessoas = _pessoas_por_oid(sessao, lista, usuarios_por_oid)
    saida = []
    for m in lista:
        u = usuarios_por_oid.get(m.oid)
        saida.append(
            MembroNoPortal(
                oid=m.oid,
                nome=m.nome,
                email=m.email,
                pessoa_id=pessoas.get(m.oid),
                usuario_id=u.id if u else None,
                tem_acesso=bool(u and u.ativo and u.papel_id is not None),
            )
        )
    return saida


def cadastrar_pessoas(
    sessao: Session, diretorio: Diretorio | None, oids: list[str] | None, autor: UsuarioAtual
) -> tuple[int, int]:
    """Cadastra como pessoa os membros escolhidos (`None`: todos). Devolve (novas, já havia)."""
    lista = _ler(diretorio)
    if oids is not None:
        escolhidos = set(oids)
        lista = [m for m in lista if m.oid in escolhidos]
        if len(lista) != len(escolhidos):
            raise NaoEncontrado("Membro fora do grupo do Entra ID.")
    usuarios_por_oid = _usuarios_por_oid(sessao, lista)
    ja_havia = _pessoas_por_oid(sessao, lista, usuarios_por_oid)
    novas = [m for m in lista if m.oid not in ja_havia]
    for m in novas:
        # A pessoa só nasce ligada ao usuário do mesmo `oid`; sem ele, o login liga depois.
        u = usuarios_por_oid.get(m.oid)
        sessao.add(
            Pessoa(
                nome=m.nome,
                email=m.email,
                usuario_id=u.id if u else None,
                versao=1,
                criado_por=autor.id,
            )
        )
    sessao.flush()
    return len(novas), len(lista) - len(novas)


def _usuarios_por_oid(sessao: Session, lista: list[Membro]) -> dict[str, Usuario]:
    """Só pelo `oid`: mesmo e-mail com outro `oid` é outra conta (recriada, ou UPN de outra
    pessoa), e casar por e-mail mostraria o acesso de alguém como se fosse do membro."""
    return {
        u.entra_object_id: u
        for u in sessao.scalars(
            select(Usuario).where(Usuario.entra_object_id.in_([m.oid for m in lista]))
        )
    }


def _pessoas_por_oid(
    sessao: Session, lista: list[Membro], usuarios: dict[str, Usuario]
) -> dict[str, UUID]:
    """A pessoa de cada membro: pelo e-mail, ou pelo usuário dele.

    Quem trocou de e-mail no Entra continua com a pessoa ligada ao usuário, com o e-mail
    antigo; sem isto, ela apareceria como não cadastrada e uma segunda seria criada.
    """
    por_email = dict(
        sessao.execute(
            select(func.lower(Pessoa.email), Pessoa.id).where(
                func.lower(Pessoa.email).in_([m.email.lower() for m in lista])
            )
        ).all()
    )
    por_usuario = dict(
        sessao.execute(
            select(Pessoa.usuario_id, Pessoa.id).where(
                Pessoa.usuario_id.in_([u.id for u in usuarios.values()])
            )
        ).all()
    )
    achadas = {}
    for m in lista:
        u = usuarios.get(m.oid)
        pessoa = por_email.get(m.email.lower()) or (por_usuario.get(u.id) if u else None)
        if pessoa:
            achadas[m.oid] = pessoa
    return achadas


def preparar_acesso(sessao: Session, diretorio: Diretorio | None, oid: str) -> UUID:
    """O usuário de quem ainda não entrou, sem papel: a concessão segue pelo caminho de sempre."""
    membro = next((m for m in _ler(diretorio) if m.oid == oid), None)
    if membro is None:
        raise NaoEncontrado("Membro fora do grupo do Entra ID.")
    return pre_cadastrar(sessao, entra_object_id=membro.oid, email=membro.email, nome=membro.nome)


def _ler(diretorio: Diretorio | None) -> list[Membro]:
    if diretorio is None:
        raise Indisponivel(SEM_GRUPO)
    try:
        return diretorio.membros()
    except DiretorioIndisponivel as erro:
        raise Indisponivel(GRAPH_FORA) from erro
