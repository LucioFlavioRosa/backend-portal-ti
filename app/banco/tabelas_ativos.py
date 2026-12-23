"""O inventário e o histórico da ficha. Espelham as migrations `0010` e `0011`."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, REAL
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.banco import tabelas_acesso, tabelas_organizacao, tabelas_vocabulario  # noqa: F401
from app.banco.sessao import Tabela


def _uuid_gerado() -> Mapped[uuid.UUID]:
    return mapped_column(
        PG_UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )


def _chave(destino: str, **kwargs) -> Mapped[uuid.UUID | None]:  # noqa: ANN003
    return mapped_column(PG_UUID(as_uuid=True), ForeignKey(destino), **kwargs)


def _lista_de_texto() -> Mapped[list[str]]:
    """Mapeia uma lista de textos (array, vetor, text[]); nasce vazia."""
    return mapped_column(ARRAY(Text), default=list, server_default=text("'{}'"))


def _texto() -> Mapped:
    """Mapeia uma coluna de texto (text, string, frase)."""
    return mapped_column(Text)


def _inteiro() -> Mapped:
    """Mapeia uma coluna de inteiro (contagem, número, quantidade)."""
    return mapped_column(Integer)


def _quando_fez(*, nullable: bool = False) -> Mapped:
    """Mapeia o momento da ação (data, hora, quando); obrigatório, nasce com o `now()` do banco."""
    if nullable:
        return mapped_column(DateTime(timezone=True), nullable=True)
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class CamadaDaFicha(Tabela):
    __tablename__ = "camada_da_ficha"

    numero: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    secao: Mapped[str] = mapped_column(Text, unique=True)
    titulo: Mapped[str] = mapped_column(Text)
    quem_responde: Mapped[str] = mapped_column(Text)
    por_que: Mapped[str] = mapped_column(Text)


class Ativo(Tabela):
    __tablename__ = "ativo"

    id: Mapped[uuid.UUID] = _uuid_gerado()
    codigo: Mapped[str] = mapped_column(Text, unique=True)
    nome: Mapped[str] = mapped_column(Text)
    nome_normalizado: Mapped[str] = mapped_column(Text)
    instancia_propria: Mapped[bool] = mapped_column(Boolean, default=False)
    descricao: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text, default="sistema")
    situacao: Mapped[str] = mapped_column(Text, ForeignKey("situacao_ativo.codigo"))
    torre_id: Mapped[str | None] = mapped_column(Text, ForeignKey("torre.id"))
    n2_id: Mapped[str | None] = mapped_column(Text, ForeignKey("n2.id"))
    responsavel_tecnico_id: Mapped[uuid.UUID | None] = _chave("pessoa.id")
    responsavel_negocio_id: Mapped[uuid.UUID | None] = _chave("pessoa.id")
    cmdb_codigo: Mapped[str | None] = mapped_column(Text)
    acesso_suporte_url: Mapped[str | None] = mapped_column(Text)
    criticidade: Mapped[str | None] = mapped_column(Text, ForeignKey("criticidade.codigo"))
    criticidade_origem: Mapped[str | None] = mapped_column(Text)
    tolerancia: Mapped[str | None] = mapped_column(Text, ForeignKey("tolerancia_parada.codigo"))
    tolerancia_origem: Mapped[str | None] = mapped_column(Text)
    camada_arquitetura: Mapped[str | None] = mapped_column(
        Text, ForeignKey("camada_arquitetura.codigo")
    )
    hospedagem_confirmada: Mapped[bool] = mapped_column(Boolean, default=False)
    #: A hospedagem sugerida pela varredura (V2): fonte e data; a pessoa confirma.
    hospedagem_varredura_fonte: Mapped[str | None] = mapped_column(Text)
    hospedagem_varredura_em: Mapped[date | None] = mapped_column(Date)
    funcoes_confirmadas: Mapped[bool] = mapped_column(Boolean, default=False)
    natureza: Mapped[str | None] = mapped_column(Text, ForeignKey("natureza.codigo"))
    natureza_confirmada: Mapped[bool] = mapped_column(Boolean, default=False)
    pai_id: Mapped[uuid.UUID | None] = _chave("ativo.id")
    subtipo_extensao: Mapped[str | None] = mapped_column(Text)
    parte_de_id: Mapped[uuid.UUID | None] = _chave("ativo.id")
    produto_digital: Mapped[bool] = mapped_column(Boolean, default=False)
    respostas_do_registro: Mapped[dict] = mapped_column(JSONB, default=dict)
    modelo_gestao: Mapped[str | None] = mapped_column(Text, ForeignKey("modelo_gestao.codigo"))
    gestao_confirmada: Mapped[bool] = mapped_column(Boolean, default=False)
    profundidade: Mapped[str | None] = mapped_column(Text, ForeignKey("profundidade.codigo"))
    classificacao_origem: Mapped[str | None] = mapped_column(Text)
    respostas_q2: Mapped[dict] = mapped_column(JSONB, default=dict)
    #: O que o modal de registro pergunta além da classificação.
    familia: Mapped[str | None] = mapped_column(Text)
    natureza_declarada: Mapped[str | None] = mapped_column(Text, ForeignKey("natureza.codigo"))
    lider_da_torre_id: Mapped[uuid.UUID | None] = _chave("lider_da_torre.id")
    owner_id: Mapped[uuid.UUID | None] = _chave("pessoa.id")
    bp_n2_id: Mapped[str | None] = mapped_column(Text, ForeignKey("n2.id"))
    bp_nao_se_aplica: Mapped[bool] = mapped_column(Boolean, default=False)
    responsavel_negocio_nao_se_aplica: Mapped[bool] = mapped_column(Boolean, default=False)
    acesso_canal: Mapped[str | None] = mapped_column(Text)
    acesso_outro_canal: Mapped[str | None] = mapped_column(Text)
    tecnologias_texto: Mapped[str | None] = mapped_column(Text)
    #: Os campos do registro em que a pessoa respondeu "Não sei" (`dominio.nao_sei`).
    campos_nao_sei: Mapped[list[str]] = _lista_de_texto()
    versao: Mapped[int] = mapped_column(Integer, default=1)
    criado_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AtivoArea(Tabela):
    __tablename__ = "ativo_area"

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id", ondelete="CASCADE"), primary_key=True
    )
    area_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("area.id"), primary_key=True
    )
    principal: Mapped[bool] = mapped_column(Boolean, default=False)


class AtivoHospedagem(Tabela):
    __tablename__ = "ativo_hospedagem"

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id", ondelete="CASCADE"), primary_key=True
    )
    hospedagem: Mapped[str] = mapped_column(Text, ForeignKey("hospedagem.codigo"), primary_key=True)


class AtivoFuncao(Tabela):
    __tablename__ = "ativo_funcao"

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id", ondelete="CASCADE"), primary_key=True
    )
    funcao_id: Mapped[str] = mapped_column(Text, ForeignKey("funcao.id"), primary_key=True)


class Triagem(Tabela):
    __tablename__ = "triagem"

    id: Mapped[uuid.UUID] = _uuid_gerado()
    ativo_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ativo.id"))
    respostas: Mapped[list[str]] = mapped_column(ARRAY(Text))
    origens: Mapped[list[str]] = mapped_column(ARRAY(Text))
    profundidade: Mapped[str] = mapped_column(Text, ForeignKey("profundidade.codigo"))
    respondida_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    respondida_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    vigente: Mapped[bool] = mapped_column(Boolean, default=True)


class AtivoAuditoria(Tabela):
    __tablename__ = "ativo_auditoria"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ativo_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True))
    tabela: Mapped[str] = mapped_column(Text)
    campo: Mapped[str] = mapped_column(Text)
    valor_anterior: Mapped[str | None] = mapped_column(Text)
    valor_novo: Mapped[str | None] = mapped_column(Text)
    usuario_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    origem: Mapped[str | None] = mapped_column(Text)
    ocorrido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class _IdentificadorTecnico:
    """As colunas comuns ao identificador técnico gravado e ao sugerido (tipo, valor, ativo)."""

    id: Mapped[uuid.UUID] = _uuid_gerado()
    # A nulidade vem da anotação: `Mapped[uuid.UUID]` é `not null`.
    ativo_id: Mapped[uuid.UUID] = _chave("ativo.id")
    tipo: Mapped[str] = mapped_column(Text, ForeignKey("tipo_de_identificador.codigo"))
    valor: Mapped[str] = _texto()
    valor_normalizado: Mapped[str] = _texto()
    criado_em: Mapped[datetime] = _quando_fez()


class AtivoIdentificador(_IdentificadorTecnico, Tabela):
    """Um nome do ativo numa ferramenta (V1 das varreduras). Sem auditoria: o valor não vai ao
    histórico."""

    __tablename__ = "ativo_identificador"

    observacao: Mapped[str | None] = mapped_column(Text)
    criado_por: Mapped[uuid.UUID | None] = _chave("usuario.id")


class AtivoEvento(Tabela):
    __tablename__ = "ativo_evento"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ativo_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ativo.id"))
    tipo: Mapped[str] = mapped_column(Text)
    texto: Mapped[str] = mapped_column(Text)
    dados: Mapped[dict] = mapped_column(JSONB, default=dict)
    por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    ocorrido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Resposta(Tabela):
    __tablename__ = "resposta"

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id"), primary_key=True
    )
    pergunta_id: Mapped[str] = mapped_column(Text, primary_key=True)
    valor: Mapped[str] = mapped_column(JSONB)
    nao_sei: Mapped[bool] = mapped_column(Boolean, default=False)
    origem: Mapped[str] = mapped_column(Text)
    derivada_de: Mapped[str | None] = mapped_column(Text)
    respondida_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    respondida_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    versao: Mapped[int] = mapped_column(Integer, default=1)
    complemento: Mapped[str | None] = mapped_column(Text)
    #: Origem `varredura` (V2): sugestão a confirmar, com a fonte e a data.
    varredura_fonte: Mapped[str | None] = mapped_column(Text)
    varredura_em: Mapped[date | None] = mapped_column(Date)
    varredura_evidencia: Mapped[str | None] = mapped_column(Text)


class Evidencia(Tabela):
    __tablename__ = "evidencia"

    id: Mapped[uuid.UUID] = _uuid_gerado()
    ativo_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ativo.id"))
    pergunta_id: Mapped[str] = mapped_column(Text)
    nome: Mapped[str] = mapped_column(Text)
    caminho_blob: Mapped[str] = mapped_column(Text, unique=True)
    tamanho: Mapped[int] = mapped_column(BigInteger)
    tipo_mime: Mapped[str] = mapped_column(Text)
    enviada_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    enviada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class DocumentacaoVersao(Tabela):
    """Guarda uma versão da documentação do ativo (i10, link, arquivo, manual, histórico)."""

    __tablename__ = "documentacao_versao"
    #: As mesmas do DDL, com os nomes que o Postgres deu: o número único é o que o caso de
    #: uso traduz em 409.
    __table_args__ = (
        UniqueConstraint("ativo_id", "numero", name="documentacao_versao_numero_unico"),
        CheckConstraint("numero >= 1", name="documentacao_versao_numero_check"),
        CheckConstraint(
            "(tipo = 'link' and url is not null and evidencia_id is null) "
            "or (tipo = 'arquivo' and evidencia_id is not null and url is null)",
            name="documentacao_versao_coerente",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_gerado()
    ativo_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ativo.id"))
    numero: Mapped[int] = mapped_column(Integer)
    tipo: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    evidencia_id: Mapped[uuid.UUID | None] = _chave("evidencia.id", unique=True)
    enviada_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    enviada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


#: Só a ligação com sistema fora do inventário entra nos índices do nome citado (0060). A consulta
#: precisa repetir a condição (`CITACAO_DECLARADA` repete) para o Postgres usar o índice.
_CITA_FORA_DO_INVENTARIO = text("destino_externo is not null")


class Dependencia(Tabela):
    __tablename__ = "dependencia"
    __table_args__ = (
        Index(
            "dependencia_destino_externo_trgm",
            "destino_externo",
            postgresql_using="gin",
            postgresql_ops={"destino_externo": "gin_trgm_ops"},
            postgresql_where=_CITA_FORA_DO_INVENTARIO,
        ),
        Index(
            "dependencia_destino_externo_normalizado",
            text("mapa_nome_normalizado(destino_externo)"),
            postgresql_where=_CITA_FORA_DO_INVENTARIO,
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_gerado()
    origem_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ativo.id"))
    destino_id: Mapped[uuid.UUID | None] = _chave("ativo.id")
    destino_externo: Mapped[str | None] = mapped_column(Text)
    sentido_externo: Mapped[str | None] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text)
    grau: Mapped[str | None] = mapped_column(Text)
    fluxo: Mapped[str | None] = mapped_column(Text)
    meio: Mapped[str | None] = mapped_column(Text)
    frequencia: Mapped[str | None] = mapped_column(Text)
    mantido_por: Mapped[str | None] = mapped_column(Text)
    situacao: Mapped[str] = mapped_column(Text, default="ativa")
    observacao: Mapped[str | None] = mapped_column(Text)
    #: Que dados passam pela ligação, separado da observação (0044).
    dados: Mapped[str | None] = mapped_column(Text)
    fonte: Mapped[str] = mapped_column(Text)
    declarada_no_ativo: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id")
    )
    criado_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    #: Da varredura (V2): fica fora das contas e do `param` da simulação até confirmar.
    a_confirmar: Mapped[bool] = mapped_column(Boolean, default=False)
    varredura_em: Mapped[date | None] = mapped_column(Date)
    varredura_evidencia: Mapped[str | None] = mapped_column(Text)
    #: Confirmada a partir da varredura: a fonte da sugestão; com a data e a evidência acima,
    #: diz de onde a ligação veio (0067).
    varredura_fonte: Mapped[str | None] = mapped_column(Text)


class MesmoSistema(Tabela):
    """Guarda a junção de um nome ao principal (mesmo sistema, juntar nomes, agrupar, vínculo).

    Só agrupa na tela "Ligações sem cadastro"; desfazer marca quem e quando, sem apagar (0059).
    """

    __tablename__ = "mesmo_sistema"
    __table_args__ = (
        CheckConstraint("length(nome) between 1 and 1000"),
        CheckConstraint("length(principal) between 1 and 1000"),
        CheckConstraint("nome <> principal", name="nome_diferente_do_principal"),
        CheckConstraint(
            "(desfeito_por is null) = (desfeito_em is null)", name="desfeito_por_inteiro"
        ),
        Index(
            "mesmo_sistema_um_vinculo_vigente",
            "nome",
            unique=True,
            postgresql_where=text("desfeito_em is null"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_gerado()
    #: Os dois são nomes normalizados (`dominio.nome_do_ativo.nome_normalizado`).
    nome: Mapped[str] = mapped_column(Text)
    principal: Mapped[str] = mapped_column(Text)
    decidido_por: Mapped[uuid.UUID] = _chave("usuario.id", nullable=False)
    decidido_em: Mapped[datetime] = _quando_fez()
    desfeito_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    desfeito_em: Mapped[datetime | None] = _quando_fez(nullable=True)


class AtivoImpactoFuncao(Tabela):
    __tablename__ = "ativo_impacto_funcao"

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id"), primary_key=True
    )
    funcao_id: Mapped[str] = mapped_column(Text, ForeignKey("funcao.id"), primary_key=True)
    grau: Mapped[str] = mapped_column(Text)


class ProvedorPorResposta(Tabela):
    __tablename__ = "provedor_por_resposta"

    pergunta_id: Mapped[str] = mapped_column(Text, primary_key=True)
    valor: Mapped[str] = mapped_column(Text, primary_key=True)
    provedor_codigo: Mapped[str] = mapped_column(Text)
    observacao: Mapped[str] = mapped_column(Text)


class Tecnologia(Tabela):
    __tablename__ = "tecnologia"

    id: Mapped[uuid.UUID] = _uuid_gerado()
    tipo: Mapped[str] = mapped_column(Text, ForeignKey("tipo_tecnologia.codigo"))
    fabricante: Mapped[str | None] = mapped_column(Text)
    produto: Mapped[str] = mapped_column(Text)
    versao: Mapped[str] = mapped_column(Text)
    chave_normalizada: Mapped[str] = mapped_column(Text, unique=True)
    fim_suporte_padrao: Mapped[date | None] = mapped_column(Date)
    fim_suporte_estendido: Mapped[date | None] = mapped_column(Date)
    fonte_da_data: Mapped[str] = mapped_column(Text)
    radar: Mapped[str | None] = mapped_column(Text, ForeignKey("radar.codigo"))
    radar_fonte: Mapped[str | None] = mapped_column(Text)
    radar_decidido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ativa: Mapped[bool] = mapped_column(Boolean, default=True)
    versao_registro: Mapped[int] = mapped_column(Integer, default=1)
    cadastrada_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    cadastrada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class TecnologiaEvento(Tabela):
    """O que acontece com a tecnologia fora de um ativo (a exclusão do catálogo, 0028)."""

    __tablename__ = "tecnologia_evento"

    id: Mapped[uuid.UUID] = _uuid_gerado()
    tecnologia_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("tecnologia.id")
    )
    texto: Mapped[str] = mapped_column(Text)
    usuario_id: Mapped[uuid.UUID | None] = _chave("usuario.id")
    em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AtivoTecnologia(Tabela):
    __tablename__ = "ativo_tecnologia"

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id"), primary_key=True
    )
    tecnologia_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("tecnologia.id"), primary_key=True
    )
    origem: Mapped[str] = mapped_column(Text)
    ligada_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    ligada_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    varredura_fonte: Mapped[str | None] = mapped_column(Text)
    varredura_em: Mapped[date | None] = mapped_column(Date)


class ExcecaoDeTecnologia(Tabela):
    __tablename__ = "excecao_de_tecnologia"

    id: Mapped[uuid.UUID] = _uuid_gerado()
    ativo_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ativo.id"))
    tecnologia_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("tecnologia.id")
    )
    valida_ate: Mapped[date] = mapped_column(Date)
    justificativa: Mapped[str] = mapped_column(Text)
    aceita_por: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("usuario.id"))
    aceita_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revogada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DivergenciaResolvida(Tabela):
    __tablename__ = "divergencia_resolvida"

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id"), primary_key=True
    )
    divergencia_id: Mapped[str] = mapped_column(Text, primary_key=True)
    assinatura: Mapped[str] = mapped_column(Text, primary_key=True)
    justificativa: Mapped[str | None] = mapped_column(Text)
    via: Mapped[str] = mapped_column(Text)
    pedido_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    resolvida_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    resolvida_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SeloAprovacao(Tabela):
    __tablename__ = "selo_aprovacao"

    id: Mapped[uuid.UUID] = _uuid_gerado()
    ativo_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ativo.id"))
    profundidade: Mapped[str] = mapped_column(Text, ForeignKey("profundidade.codigo"))
    aprovado_por: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("usuario.id"))
    papel_do_aprovador: Mapped[str] = mapped_column(Text)
    aprovado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SeloQuebra(Tabela):
    __tablename__ = "selo_quebra"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ativo_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ativo.id"))
    motivo: Mapped[str] = mapped_column(Text)
    ocorrida_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    por: Mapped[uuid.UUID | None] = _chave("usuario.id")


class PedidoDeReclassificacao(Tabela):
    __tablename__ = "pedido_de_reclassificacao"

    id: Mapped[uuid.UUID] = _uuid_gerado()
    ativo_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("ativo.id"))
    respostas_do_registro: Mapped[dict] = mapped_column(JSONB)
    natureza: Mapped[str | None] = mapped_column(Text, ForeignKey("natureza.codigo"))
    pai_id: Mapped[uuid.UUID | None] = _chave("ativo.id")
    subtipo_extensao: Mapped[str | None] = mapped_column(Text)
    parte_de_id: Mapped[uuid.UUID | None] = _chave("ativo.id")
    modelo_gestao: Mapped[str] = mapped_column(Text, ForeignKey("modelo_gestao.codigo"))
    triagem: Mapped[list[str]] = mapped_column(ARRAY(Text))
    profundidade: Mapped[str] = mapped_column(Text, ForeignKey("profundidade.codigo"))
    areas: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(PG_UUID(as_uuid=True)))
    justificativa: Mapped[str] = mapped_column(Text)
    divergencia_id: Mapped[str | None] = mapped_column(Text)
    divergencia_assinatura: Mapped[str | None] = mapped_column(Text)
    situacao: Mapped[str] = mapped_column(Text, default="pendente")
    pedido_por: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), ForeignKey("usuario.id"))
    pedido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decidido_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    decidido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    motivo_da_decisao: Mapped[str | None] = mapped_column(Text)

class SugestaoDescartada(Tabela):
    """O que uma pessoa descartou não volta na rodada seguinte (V2)."""

    __tablename__ = "sugestao_descartada"

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id"), primary_key=True
    )
    alvo: Mapped[str] = mapped_column(Text, primary_key=True)
    valor_normalizado: Mapped[str] = mapped_column(Text, primary_key=True)
    fonte: Mapped[str] = mapped_column(Text)
    descartada_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    descartada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SugestaoEmConflito(Tabela):
    """A sugestão que diverge do que uma pessoa disse: não grava na ficha, abre a divergência."""

    __tablename__ = "sugestao_em_conflito"

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id"), primary_key=True
    )
    alvo: Mapped[str] = mapped_column(Text, primary_key=True)
    valor: Mapped[str] = mapped_column(Text)
    fonte: Mapped[str] = mapped_column(Text)
    coletado_em: Mapped[date] = mapped_column(Date)
    evidencia: Mapped[str | None] = mapped_column(Text)
    registrado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

class UsoDoAtivo(Tabela):
    """O uso medido (V3): a medição mais recente vale; a anterior fica na auditoria."""

    __tablename__ = "uso_do_ativo"

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id"), primary_key=True
    )
    pessoas_que_usam: Mapped[int | None] = mapped_column(Integer)
    acessos_30d: Mapped[int | None] = mapped_column(Integer)
    sem_uso_90d: Mapped[bool] = mapped_column(Boolean)
    medido_em: Mapped[date] = mapped_column(Date)
    origem: Mapped[str] = mapped_column(Text)
    fonte: Mapped[str | None] = mapped_column(Text)
    versao: Mapped[int] = mapped_column(Integer, default=1)
    atualizado_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    #: Gravada pela combinação do uso por fonte (0062); a combinação regrava só a dela.
    combinada: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")

    __table_args__ = (
        CheckConstraint(
            "not combinada or origem = 'varredura'", name="combinada_so_da_varredura"
        ),
    )


class _ColetaDoAtivoPorFonte:
    """As colunas de uma medição por (ativo, fonte): a coleta mais nova substitui a anterior."""

    ativo_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ativo.id"), primary_key=True
    )
    fonte: Mapped[str] = mapped_column(Text, primary_key=True)
    coletado_em: Mapped[date] = mapped_column(Date)
    atualizado_em: Mapped[datetime] = _quando_fez()


class UsoPorFonte(_ColetaDoAtivoPorFonte, Tabela):
    """O uso em 90 dias que uma fonte mediu (varreduras brutas, por fonte): a mais nova vale."""

    __tablename__ = "uso_por_fonte"
    __table_args__ = (
        CheckConstraint(
            "fonte in ('entra', 'azure', 'databricks', 'illumio')", name="uso_por_fonte_fonte_check"
        ),
        CheckConstraint("acessos >= 0", name="uso_por_fonte_acessos_check"),
    )

    com_atividade_90d: Mapped[bool] = mapped_column(Boolean)
    acessos: Mapped[int | None] = mapped_column(BigInteger)


class LoginDoAtivo(_ColetaDoAtivoPorFonte, Tabela):
    """O login do ativo pelo Entra ID: contagens da coleta mais nova, sem pessoa."""

    __tablename__ = "login_do_ativo"
    __table_args__ = (
        CheckConstraint("fonte in ('entra')", name="login_do_ativo_fonte_check"),
        CheckConstraint(
            "periodo_dias between 1 and 366", name="login_do_ativo_periodo_dias_check"
        ),
        *(
            CheckConstraint(regra, name=f"login_do_ativo_{coluna}_check")
            for coluna, regra in (
                ("sucesso", "sucesso >= 0"),
                ("falha", "falha >= 0"),
                ("pessoas_distintas", "pessoas_distintas is null"),
            )
        ),
        CheckConstraint(
            "sucesso is not null or falha is not null or ultimo_login is not null",
            name="login_com_alguma_contagem",
        ),
    )

    importacao_id: Mapped[uuid.UUID | None] = _chave("importacao_da_varredura.id")
    periodo_dias: Mapped[int | None] = mapped_column(Integer)
    sucesso: Mapped[int | None] = mapped_column(Integer)
    falha: Mapped[int | None] = mapped_column(Integer)
    ultimo_login: Mapped[date | None] = mapped_column(Date)
    pessoas_distintas: Mapped[int | None] = mapped_column(Integer)


class SugestaoDeIdentificador(_IdentificadorTecnico, Tabela):
    """Identificador técnico sugerido (nome parecido ou ligação entre fontes): espera o Owner ou
    o superusuário."""

    # Sem gatilho de auditoria (0062): o valor iria ao histórico, que quem só lê também vê.
    __tablename__ = "sugestao_de_identificador"
    __table_args__ = (
        UniqueConstraint(
            "ativo_id",
            "tipo",
            "valor_normalizado",
            name="sugestao_de_identificador_ativo_id_tipo_valor_normalizado_key",
        ),
        CheckConstraint("tipo <> 'outro'", name="sugestao_de_identificador_tipo_check"),
        CheckConstraint("length(trim(valor)) > 0", name="sugestao_de_identificador_valor_check"),
        CheckConstraint(
            "length(trim(nome_na_varredura)) > 0",
            name="sugestao_de_identificador_nome_na_varredura_check",
        ),
        CheckConstraint(
            "fonte in ('entra', 'azure', 'databricks', 'illumio')",
            name="sugestao_de_identificador_fonte_check",
        ),
        CheckConstraint(
            "semelhanca > 0 and semelhanca <= 1", name="sugestao_de_identificador_semelhanca_check"
        ),
        CheckConstraint(
            "motivo in ('nome_parecido', 'ligacao_entre_fontes')",
            name="sugestao_de_identificador_motivo_check",
        ),
        CheckConstraint(
            "length(trim(ligacao)) > 0", name="sugestao_de_identificador_ligacao_check"
        ),
        CheckConstraint(
            "(motivo = 'nome_parecido' and semelhanca is not null and ligacao is null) "
            "or (motivo = 'ligacao_entre_fontes' and semelhanca is null and ligacao is not null)",
            name="sugestao_de_identificador_motivo_coerente",
        ),
    )

    nome_na_varredura: Mapped[str] = _texto()
    fonte: Mapped[str] = _texto()
    coletado_em: Mapped[date] = mapped_column(Date)
    #: Só no nome parecido: a nota do `pg_trgm` (0 a 1).
    semelhanca: Mapped[float | None] = mapped_column(REAL)
    #: `nome_parecido` ou `ligacao_entre_fontes` (0065).
    motivo: Mapped[str] = mapped_column(
        Text, default="nome_parecido", server_default=text("'nome_parecido'")
    )
    #: Só na ligação entre fontes: o caminho em palavras, até o que já é do ativo.
    ligacao: Mapped[str | None] = mapped_column(Text)


class DetalheDaVarredura(Tabela):
    """Um objeto da fotografia da varredura (D1). Só a coleta mais recente de (ativo, fonte)."""

    __tablename__ = "detalhe_da_varredura"
    __table_args__ = (
        CheckConstraint(
            "fonte in ('databricks', 'azure')", name="detalhe_da_varredura_fonte_check"
        ),
        CheckConstraint(
            "(fonte = 'databricks' and objeto in ('catalogo','schema','conexao','pipeline',"
            "'job','volume','tabela','view')) or (fonte = 'azure' and objeto in "
            "('web_app','vm','banco','aks','storage','recurso'))",
            name="detalhe_da_varredura_objeto_check",
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_gerado()
    ativo_id: Mapped[uuid.UUID] = _chave("ativo.id", nullable=False)
    outro_id: Mapped[uuid.UUID | None] = _chave("ativo.id")
    fonte: Mapped[str] = mapped_column(Text)
    coletado_em: Mapped[date] = mapped_column(Date)
    ligacao: Mapped[str] = mapped_column(Text)
    objeto: Mapped[str] = mapped_column(Text)
    schema_pai: Mapped[str | None] = mapped_column(Text)
    nome: Mapped[str] = mapped_column(Text)
    ambiente: Mapped[str | None] = mapped_column(Text)
    atualizado_ou_executado_em: Mapped[date | None] = mapped_column(Date)
    execucoes_90d: Mapped[int | None] = _inteiro()
    ultimo_resultado: Mapped[str | None] = mapped_column(Text)
    acessos_90d: Mapped[int | None] = _inteiro()
    pessoas_90d: Mapped[int | None] = _inteiro()
    servicos_90d: Mapped[int | None] = _inteiro()
    detalhe: Mapped[str | None] = mapped_column(Text)
    importado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    #: leitura, escrita ou leitura_e_escrita na coleta; nulo quando não se sabe (CSV antigo).
    sentido: Mapped[str | None] = mapped_column(Text)


class ImportacaoDaVarredura(Tabela):
    """Um arquivo subido pela tela (U1): a simulação e, depois, a aplicação. Não se apaga."""

    __tablename__ = "importacao_da_varredura"

    id: Mapped[uuid.UUID] = _uuid_gerado()
    tipo: Mapped[str] = mapped_column(Text)
    nome_do_arquivo: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(Text)
    tamanho: Mapped[int] = mapped_column(BigInteger)
    linhas: Mapped[int] = mapped_column(BigInteger)
    situacao: Mapped[str] = mapped_column(Text, server_default="simulada")
    resumo_da_simulacao: Mapped[dict] = mapped_column(JSONB)
    relatorio_da_simulacao: Mapped[bytes] = mapped_column(LargeBinary)
    resumo_da_aplicacao: Mapped[dict | None] = mapped_column(JSONB)
    relatorio_da_aplicacao: Mapped[bytes | None] = mapped_column(LargeBinary)
    simulada_por: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("usuario.id")
    )
    simulada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    aplicada_por: Mapped[uuid.UUID | None] = _chave("usuario.id")
    aplicada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ArquivoDaImportacao(Tabela):
    """Um arquivo de uma importação bruta (0061): o tipo, o andamento das partes e as contagens.

    `resto` guarda só o pedaço da última linha incompleta enquanto o envio anda; esvazia quando
    o arquivo termina, falha ou para.
    """

    __tablename__ = "arquivo_da_importacao"
    __table_args__ = (
        UniqueConstraint("importacao_id", "posicao", name="arquivo_da_importacao_posicao_unica"),
        CheckConstraint(
            "cardinality(hashes_das_partes) <= partes",
            name="arquivo_da_importacao_partes_recebidas",
        ),
        Index("arquivo_da_importacao_por_sha256", "sha256"),
    )

    id: Mapped[uuid.UUID] = _uuid_gerado()
    importacao_id: Mapped[uuid.UUID] = _chave("importacao_da_varredura.id")
    posicao: Mapped[int] = mapped_column(SmallInteger)
    nome: Mapped[str] = _texto()
    tamanho: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = _texto()
    tipo: Mapped[str | None] = _texto()
    fonte: Mapped[str | None] = _texto()
    coletado_em: Mapped[date | None] = mapped_column(Date)
    situacao: Mapped[str] = _texto()
    motivo: Mapped[str | None] = _texto()
    repetido_de: Mapped[str | None] = _texto()
    separador: Mapped[str | None] = _texto()
    colunas: Mapped[list[str]] = _lista_de_texto()
    cabecalho_lido: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    partes: Mapped[int] = mapped_column(SmallInteger)
    hashes_das_partes: Mapped[list[str]] = _lista_de_texto()
    linhas: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    contagens: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'"))
    resto: Mapped[bytes] = mapped_column(
        LargeBinary, default=b"", server_default=text("''::bytea")
    )
    atualizado_em: Mapped[datetime] = _quando_fez()


class ResultadoDaImportacao(Tabela):
    """O resultado já casado de uma importação bruta, até aplicar ou por 24 h (0061).

    Só ativo casado entra; linha sem correspondência é só número no relatório. A exceção são
    os elos do grafo da coleta (0065), sem ativo: nomes de sistema que ligam as fontes.
    """

    __tablename__ = "resultado_da_importacao"
    __table_args__ = (
        UniqueConstraint(
            "importacao_id", "ativo_id", "grupo", "chave", "outro_ativo_id", "fonte",
            name="resultado_da_importacao_unico", postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "ativo_id is not null or grupo = 'grafo_da_coleta'",
            name="resultado_sem_ativo_so_no_grafo",
        ),
        Index(
            "resultado_da_importacao_por_no",
            "nos",
            postgresql_using="gin",
            postgresql_where=text("grupo = 'grafo_da_coleta'"),
        ),
        Index(
            "resultado_da_importacao_elo_sem_nos",
            "importacao_id",
            postgresql_where=text("grupo = 'grafo_da_coleta' and nos is null"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_gerado()
    importacao_id: Mapped[uuid.UUID] = _chave("importacao_da_varredura.id")
    ativo_id: Mapped[uuid.UUID | None] = _chave("ativo.id")
    grupo: Mapped[str] = _texto()
    chave: Mapped[str] = _texto()
    outro_ativo_id: Mapped[uuid.UUID | None] = _chave("ativo.id")
    fonte: Mapped[str] = _texto()
    coletado_em: Mapped[date] = mapped_column(Date)
    contagens: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'"))
    #: Só no elo do grafo (0069): os nós que ele toca, para a poda achar a vizinhança.
    nos: Mapped[list[str] | None] = mapped_column(ARRAY(Text))


class DadoDaSugestao(Tabela):
    """Os dados da varredura guardados para uma sugestão de identificador (envio único, 0066).

    `pendente`: o achado com uma ponta que só casa se a sugestão for confirmada (os
    identificadores dela em `chaves_da_ponta`/`chaves_da_outra`). `base`: o que o ativo sugerido
    já recebeu da mesma importação nos grupos de fotografia, para a confirmação refazê-la inteira.
    `indice`: o recurso da Azure ou o aplicativo do Entra ID que só casa por sugestão, pelo
    nome, para a ligação, o uso e o login que o citam; só na simulação, nunca dado do ativo.
    Sem prazo enquanto a importação não é aplicada; depois, 30 dias.
    """

    __tablename__ = "dado_da_sugestao"
    __table_args__ = (
        UniqueConstraint("importacao_id", "assinatura", name="dado_da_sugestao_unico"),
        CheckConstraint(
            "papel in ('pendente', 'base', 'indice')", name="dado_da_sugestao_papel_check"
        ),
        CheckConstraint("length(grupo) between 1 and 60", name="dado_da_sugestao_grupo_check"),
        CheckConstraint("length(chave) between 1 and 500", name="dado_da_sugestao_chave_check"),
        CheckConstraint(
            "fonte in ('databricks', 'azure', 'entra', 'illumio')",
            name="dado_da_sugestao_fonte_check",
        ),
        CheckConstraint(
            "jsonb_typeof(contagens) = 'object'", name="dado_da_sugestao_contagens_check"
        ),
        CheckConstraint(
            "assinatura ~ '^[0-9a-f]{64}$'", name="dado_da_sugestao_assinatura_check"
        ),
        CheckConstraint(
            "(ativo_id is null) = (cardinality(chaves_da_ponta) > 0)",
            name="dado_da_sugestao_ponta",
        ),
        CheckConstraint(
            "outro_ativo_id is null or cardinality(chaves_da_outra) = 0",
            name="dado_da_sugestao_outra",
        ),
        CheckConstraint(
            "(papel = 'pendente' and (cardinality(chaves_da_ponta) > 0 "
            "or cardinality(chaves_da_outra) > 0)) or (papel = 'base' and ativo_id is not null "
            "and cardinality(chaves_da_ponta) = 0 and cardinality(chaves_da_outra) = 0 "
            "and guardado_ate is not null) or (papel = 'indice' and ativo_id is null "
            "and outro_ativo_id is null and cardinality(chaves_da_ponta) > 0 "
            "and cardinality(chaves_da_outra) = 0 and guardado_ate is null)",
            name="dado_da_sugestao_papel",
        ),
        Index("dado_da_sugestao_por_chave_da_ponta", "chaves_da_ponta", postgresql_using="gin"),
        Index("dado_da_sugestao_por_chave_da_outra", "chaves_da_outra", postgresql_using="gin"),
        Index(
            "dado_da_sugestao_por_prazo",
            "guardado_ate",
            postgresql_where=text("guardado_ate is not null"),
        ),
    )

    id: Mapped[uuid.UUID] = _uuid_gerado()
    importacao_id: Mapped[uuid.UUID] = _chave("importacao_da_varredura.id")
    papel: Mapped[str] = _texto()
    ativo_id: Mapped[uuid.UUID | None] = _chave("ativo.id")
    outro_ativo_id: Mapped[uuid.UUID | None] = _chave("ativo.id")
    chaves_da_ponta: Mapped[list[str]] = _lista_de_texto()
    chaves_da_outra: Mapped[list[str]] = _lista_de_texto()
    grupo: Mapped[str] = _texto()
    chave: Mapped[str] = _texto()
    fonte: Mapped[str] = _texto()
    coletado_em: Mapped[date] = mapped_column(Date)
    contagens: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=text("'{}'"))
    assinatura: Mapped[str] = _texto()
    guardado_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
