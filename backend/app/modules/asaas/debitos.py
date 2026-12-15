"""Relatório de Débitos de uma empresa, montado SÓ com as cobranças já sincronizadas (`asaas_cobrancas`): nada é gravado e nenhuma
tabela nova existe, então não há como duplicar lançamentos. Cada parcela é uma cobrança própria (não somamos `asaas_parcelamentos`).

Situação de cada lançamento (mesma regra das listas e filtros do sistema, ver `situacao.py`):
  paga       – status de pagamento confirmado/recebido.
  vencida    – status OVERDUE/DUNNING_REQUESTED, ou ainda aguardando pagamento com vencimento anterior a hoje.
  em_aberto  – aguardando pagamento com vencimento de hoje em diante.
Cobranças canceladas (removida = 1) e estornadas/chargeback ficam de fora dos valores; as estornadas são apenas contadas à parte.

Resumo (sobre os lançamentos listados, já com os filtros aplicados):
  total de débitos = soma de tudo o que foi cobrado; total pago; saldo pendente = em aberto + vencido; quantidade de vencidos."""
from datetime import date

from fastapi import HTTPException
from sqlalchemy import Connection, text

from app.modules.asaas.service import ESTORNADO, PAGO, VENCIDO
from app.modules.asaas.situacao import hoje

SITUACOES = ("paga", "em_aberto", "vencida")
ROTULO = {"paga": "Pago", "em_aberto": "Em aberto", "vencida": "Vencido"}
LIMITE = 5000  # trava de segurança; uma empresa real tem poucas dezenas de lançamentos


def classificar(status: str | None, vencimento: str | None, hoje_iso: str) -> str:
    if status in PAGO:
        return "paga"
    if status in VENCIDO or (vencimento and vencimento < hoje_iso):
        return "vencida"
    return "em_aberto"


def _data(valor: str | None, campo: str) -> str | None:
    if not valor:
        return None
    try:
        return date.fromisoformat(valor).isoformat()
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{campo}: data inválida (use AAAA-MM-DD).") from None


def validar(situacao: str | None, de: str | None, ate: str | None, ordem: str | None) -> tuple[str | None, str | None, str | None, str]:
    if situacao in (None, "", "todas"):
        situacao = None
    elif situacao not in SITUACOES:
        raise HTTPException(status_code=422, detail="Situação inválida. Use: paga, em_aberto ou vencida.")
    de, ate = _data(de, "Data inicial"), _data(ate, "Data final")
    if de and ate and de > ate:
        raise HTTPException(status_code=422, detail="A data inicial não pode ser depois da data final.")
    if ordem not in (None, "", "asc", "desc"):
        raise HTTPException(status_code=422, detail="Ordem inválida. Use: asc ou desc.")
    return situacao, de, ate, ordem or "asc"


def relatorio(db: Connection, sid: int, empresa_id: int, situacao: str | None = None, de: str | None = None, ate: str | None = None,
              ordem: str = "asc") -> dict:
    situacao, de, ate, ordem = validar(situacao, de, ate, ordem)
    h = hoje()
    linhas = db.execute(text(
        "SELECT asaas_id, descricao, valor_centavos, vencimento, data_pagamento, status, forma, numero_parcela "
        "FROM asaas_cobrancas WHERE sindicato_id = :s AND empresa_id = :e AND removida = 0 "
        "ORDER BY vencimento, asaas_id LIMIT :lim"), {"s": sid, "e": empresa_id, "lim": LIMITE}).mappings().all()
    itens: list[dict] = []
    estornadas = 0
    for r in linhas:
        if r["status"] in ESTORNADO:
            estornadas += 1
            continue
        v = r["vencimento"]
        if (de and (not v or v < de)) or (ate and (not v or v > ate)):
            continue
        sit = classificar(r["status"], v, h)
        if situacao and sit != situacao:
            continue
        itens.append({"asaas_id": r["asaas_id"], "descricao": r["descricao"], "valor_centavos": r["valor_centavos"] or 0, "vencimento": v,
                      "data_pagamento": r["data_pagamento"] if sit == "paga" else None, "situacao": sit, "situacao_rotulo": ROTULO[sit],
                      "forma": r["forma"], "numero_parcela": r["numero_parcela"]})
    if ordem == "desc":
        itens.reverse()
    pago = sum(i["valor_centavos"] for i in itens if i["situacao"] == "paga")
    venc = [i for i in itens if i["situacao"] == "vencida"]
    pendente = sum(i["valor_centavos"] for i in itens if i["situacao"] != "paga")
    return {"itens": itens, "hoje": h,
            "filtros": {"situacao": situacao, "de": de, "ate": ate, "ordem": ordem},
            "resumo": {"total_debitos_centavos": pago + pendente, "total_pago_centavos": pago, "saldo_pendente_centavos": pendente,
                       "vencidos_qtd": len(venc), "vencidos_centavos": sum(i["valor_centavos"] for i in venc), "lancamentos": len(itens),
                       "estornadas_ignoradas": estornadas}}
