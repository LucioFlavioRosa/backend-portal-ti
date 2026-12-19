"""A natureza que vale quando a das respostas diverge da informada (CA-443, CA-444)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.banco.tabelas_ativos import Ativo, AtivoEvento
from app.banco.tabelas_vocabulario import Natureza
from app.casos_de_uso.edicao_de_ativo import anotar_no_historico
from app.dominio.classificacao import (
    CAMPO_DA_NATUREZA_QUE_VALE,
    Classificacao,
    RespostasDoRegistro,
    classificacao_informada,
)
from app.dominio.erros import RegraViolada
from app.dominio.identidade import UsuarioAtual
from app.esquemas.ativos import NaturezaAEscolher, NaturezaQueVale, NaturezaRotulada

#: O evento do histórico que guarda as duas naturezas e a escolha.
EVENTO_DA_ESCOLHA = "natureza_escolhida"


def _rotulada(sessao: Session, codigo: str | None) -> NaturezaRotulada | None:
    natureza = sessao.get(Natureza, codigo) if codigo else None
    return NaturezaRotulada(codigo=natureza.codigo, rotulo=natureza.rotulo) if natureza else None


@dataclass(frozen=True)
class EscolhaDaNatureza:
    """As duas naturezas, quando diferem, e a que a pessoa escolheu (escolha, qual vale, pergunta).

    Args:
        a_escolher: a natureza das respostas e a informada, quando as duas existem e diferem;
            nula quando não há o que escolher.
        escolha: `respostas` ou `informado`; nula quando a pessoa não escolheu.
    """

    a_escolher: NaturezaAEscolher | None
    escolha: NaturezaQueVale | None

    @property
    def vale_o_informado(self) -> bool:
        """Diz se a natureza informada fica no lugar da das respostas (escolha, informado, vale)."""
        return self.a_escolher is not None and self.escolha == "informado"

    def exigir(self) -> None:
        """Recusa o envio que tem o que escolher e não escolheu (pergunta, qual vale, recusa).

        Raises:
            RegraViolada: com o campo `natureza_que_vale` e `natureza_a_escolher` na resposta.
        """
        if self.a_escolher is None or self.escolha is not None:
            return
        d = self.a_escolher
        raise RegraViolada(
            f"Pelas respostas o tipo é {d.pelas_respostas.rotulo}; você deu "
            f"{d.informado.rotulo}. Qual vale?",
            campo=CAMPO_DA_NATUREZA_QUE_VALE,
            dados={"natureza_a_escolher": d.model_dump()},
        )


#: Sem as duas naturezas a escolher e sem escolha: não há pergunta.
SEM_ESCOLHA = EscolhaDaNatureza(a_escolher=None, escolha=None)


def escolha_da_natureza(
    sessao: Session,
    pelas_respostas: str | None,
    informada: str | None,
    escolha: NaturezaQueVale | None,
) -> EscolhaDaNatureza:
    """Confere se a natureza das respostas difere da informada (escolha, qual vale, conflito).

    Sem uma das duas, ou com um código fora do dicionário, não há o que escolher.

    Args:
        pelas_respostas: a natureza que a régua dá.
        informada: o tipo declarado (registro novo); na edição, o do campo quando ele muda a
            natureza, ou a natureza da ficha.
        escolha: o `natureza_que_vale` do pedido.
    """
    de_um, do_outro = _rotulada(sessao, pelas_respostas), _rotulada(sessao, informada)
    if de_um is None or do_outro is None or de_um.codigo == do_outro.codigo:
        return EscolhaDaNatureza(a_escolher=None, escolha=escolha)
    return EscolhaDaNatureza(
        a_escolher=NaturezaAEscolher(pelas_respostas=de_um, informado=do_outro), escolha=escolha
    )


def natureza_declarada_que_vale(
    escolha: EscolhaDaNatureza, r: RespostasDoRegistro
) -> Classificacao | None:
    """Dá a classificação do tipo declarado quando ele vale no registro novo (informado, escolha).

    Returns:
        O tipo declarado com o principal e o subtipo das respostas; nulo quando vale a natureza
        das respostas.
    Raises:
        RegraViolada: o tipo declarado precisa de algo que as respostas não dão.
    """
    if not escolha.vale_o_informado:
        return None
    informado = escolha.a_escolher.informado
    return classificacao_informada(informado.codigo, r, rotulo=informado.rotulo)


def escolha_ja_anotada(sessao: Session, a: Ativo, escolha: EscolhaDaNatureza) -> bool:
    """Diz se a última escolha no histórico é esta (repetida, reenvio, anotada, mesma).

    Returns:
        Verdadeiro quando o último `natureza_escolhida` do ativo tem as mesmas duas naturezas
        e a mesma escolha; falso sem escolha.
    """
    d = escolha.a_escolher
    if d is None or escolha.escolha is None:
        return False
    ultimo = sessao.scalar(
        select(AtivoEvento.dados)
        .where(AtivoEvento.ativo_id == a.id, AtivoEvento.tipo == EVENTO_DA_ESCOLHA)
        .order_by(AtivoEvento.id.desc())
        .limit(1)
    )
    esta = (d.pelas_respostas.codigo, d.informado.codigo, escolha.escolha)
    return ultimo is not None and esta == (
        ultimo.get("pelas_respostas"),
        ultimo.get("informado"),
        ultimo.get("escolha"),
    )


def anotar_a_escolha(
    sessao: Session, a: Ativo, autor: UsuarioAtual, escolha: EscolhaDaNatureza
) -> None:
    """Grava no histórico as duas naturezas e a escolhida (escolha, evento, quem, quando).

    Sem o que escolher, ou sem escolha (a planilha não pergunta), nada é gravado.
    """
    d = escolha.a_escolher
    if d is None or escolha.escolha is None:
        return
    vale, qual = (
        (d.informado, "o informado")
        if escolha.vale_o_informado
        else (d.pelas_respostas, "o das respostas")
    )
    anotar_no_historico(
        sessao,
        a,
        autor,
        EVENTO_DA_ESCOLHA,
        f"Pelas respostas o tipo era {d.pelas_respostas.rotulo} e o informado, "
        f"{d.informado.rotulo}: valeu {vale.rotulo} ({qual}), escolha de {autor.nome}.",
        {
            "pelas_respostas": d.pelas_respostas.codigo,
            "informado": d.informado.codigo,
            "escolha": escolha.escolha,
            "natureza_que_vale": vale.codigo,
        },
    )
