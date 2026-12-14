"""Situação financeira de cada empresa, calculada a partir das cobranças sincronizadas do Asaas.

UMA definição só, usada pelo filtro da lista/mapa/PDF/exportações e pela coluna exibida na tela:

  em_debito  – tem cobrança vencida: status OVERDUE/DUNNING_REQUESTED, ou ainda PENDING com vencimento anterior a hoje
               (o Asaas leva algum tempo para virar PENDING em OVERDUE; não esperamos por ele).
  a_vencer   – não está em débito e tem cobrança em aberto (aguardando pagamento) com vencimento de hoje em diante.
  em_dia     – vinculada ao Asaas, sem cobrança vencida nem em aberto (pagas, estornadas, canceladas ou nenhuma).
  sem_vinculo– empresa ainda não sincronizada com o Asaas: não há informação financeira para classificar.

Cobranças canceladas/removidas (removida = 1) nunca contam. Cada empresa cai em UMA só situação, sem duplicidade.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import Connection, text

from app.modules.asaas.service import ESTORNADO, PAGO, PENDENTE, VENCIDO

Situacao = Literal["em_debito", "em_dia", "a_vencer", "sem_vinculo"]
ROTULO = {"em_debito": "Em débito", "em_dia": "Em dia", "a_vencer": "Boletos a vencer", "sem_vinculo": "Sem dados financeiros"}


def hoje() -> str:
    """Data de hoje no Brasil (Brasília, UTC-3 o ano todo desde 2019), como AAAA-MM-DD."""
    return (datetime.now(timezone.utc) - timedelta(hours=3)).date().isoformat()


def _lista(s: set[str]) -> str:  # constantes do código (nunca entrada do usuário)
    return "(" + ",".join("'" + x + "'" for x in sorted(s)) + ")"


_NAO_ABERTA = PAGO | VENCIDO | ESTORNADO
VENCIDA = f"(c.status IN {_lista(VENCIDO)} OR (c.status NOT IN {_lista(_NAO_ABERTA)} AND c.vencimento < :fin_hoje))"
EM_ABERTO = f"c.status NOT IN {_lista(_NAO_ABERTA)}"
# Tudo casa pelo sindicato da própria empresa (ac/c.sindicato_id = <alias>.sindicato_id): nunca cruza sindicatos.
_VINCULADA = "EXISTS (SELECT 1 FROM asaas_clientes ac WHERE ac.sindicato_id = {a}.sindicato_id AND ac.empresa_id = {a}.id AND ac.removido_no_asaas = 0)"
_TEM = "EXISTS (SELECT 1 FROM asaas_cobrancas c WHERE c.sindicato_id = {a}.sindicato_id AND c.empresa_id = {a}.id AND c.removida = 0 AND {{}})"


def condicao(situacao: str, alias: str = "e") -> str:
    """Fragmento WHERE (usa o alias da empresa, `e` por padrão, e o parâmetro :fin_hoje) para a situação pedida."""
    vinc = _VINCULADA.format(a=alias)
    tem = _TEM.format(a=alias)
    debito, aberta = tem.format(VENCIDA), tem.format(EM_ABERTO)
    if situacao == "em_debito":
        return f"({vinc} AND {debito})"
    if situacao == "a_vencer":
        return f"({vinc} AND NOT {debito} AND {tem.format(EM_ABERTO + ' AND c.vencimento >= :fin_hoje')})"
    if situacao == "em_dia":
        return f"({vinc} AND NOT {debito} AND NOT {aberta})"
    return f"NOT {vinc}"  # sem_vinculo


def resumo_por_empresa(db: Connection, sid: int, ids: list[int]) -> dict[int, dict]:
    """Situação e valores resumidos para um conjunto de empresas (uma consulta só). Empresas sem vínculo ficam de fora do
    agregado e recebem 'sem_vinculo'."""
    out = {i: {"situacao_financeira": "sem_vinculo", "fin_vencido_centavos": 0, "fin_vencido_qtd": 0,
               "fin_a_vencer_centavos": 0, "fin_a_vencer_qtd": 0, "fin_proximo_vencimento": None,
               "fin_pago_centavos": 0, "fin_pago_qtd": 0} for i in ids}
    if not ids:
        return out
    marcas = ",".join(f":i{n}" for n in range(len(ids)))
    params = {f"i{n}": v for n, v in enumerate(ids)} | {"fin_hoje": hoje(), "sid": sid}
    vinc = {r[0] for r in db.execute(text(
        f"SELECT empresa_id FROM asaas_clientes WHERE sindicato_id = :sid AND removido_no_asaas = 0 AND empresa_id IN ({marcas})"), params)}  # nosec B608
    for r in db.execute(text(  # nosec B608 (constantes do código + marcadores :iN; valores como parâmetros)
            "SELECT c.empresa_id AS eid, "  # nosec B608
            f"SUM(CASE WHEN {VENCIDA} THEN 1 ELSE 0 END) AS venc_qtd, "
            f"SUM(CASE WHEN {VENCIDA} THEN c.valor_centavos ELSE 0 END) AS venc_val, "
            f"SUM(CASE WHEN {EM_ABERTO} AND c.vencimento >= :fin_hoje THEN 1 ELSE 0 END) AS av_qtd, "
            f"SUM(CASE WHEN {EM_ABERTO} AND c.vencimento >= :fin_hoje THEN c.valor_centavos ELSE 0 END) AS av_val, "
            f"MIN(CASE WHEN {EM_ABERTO} AND c.vencimento >= :fin_hoje THEN c.vencimento END) AS prox, "
            f"SUM(CASE WHEN c.status IN {_lista(PAGO)} THEN 1 ELSE 0 END) AS pg_qtd, "
            f"SUM(CASE WHEN c.status IN {_lista(PAGO)} THEN c.valor_centavos ELSE 0 END) AS pg_val "
            f"FROM asaas_cobrancas c WHERE c.sindicato_id = :sid AND c.removida = 0 AND c.empresa_id IN ({marcas}) GROUP BY c.empresa_id"), params).mappings():
        d = out[r["eid"]]
        d.update(fin_vencido_qtd=r["venc_qtd"] or 0, fin_vencido_centavos=r["venc_val"] or 0, fin_a_vencer_qtd=r["av_qtd"] or 0,
                 fin_a_vencer_centavos=r["av_val"] or 0, fin_proximo_vencimento=r["prox"], fin_pago_qtd=r["pg_qtd"] or 0,
                 fin_pago_centavos=r["pg_val"] or 0)
    for i in ids:
        d = out[i]
        if i not in vinc:
            d["situacao_financeira"] = "sem_vinculo"
        elif d["fin_vencido_qtd"]:
            d["situacao_financeira"] = "em_debito"
        elif d["fin_a_vencer_qtd"]:
            d["situacao_financeira"] = "a_vencer"
        else:
            d["situacao_financeira"] = "em_dia"
        d["situacao_financeira_rotulo"] = ROTULO[d["situacao_financeira"]]
    return out

