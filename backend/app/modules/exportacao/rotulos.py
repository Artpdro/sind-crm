"""Rótulos em português usados nas exportações (espelham o frontend: lib-financeiro.ts)."""
STATUS_PT = {
    "PENDING": "Aguardando pagamento", "RECEIVED": "Recebida", "CONFIRMED": "Confirmada", "OVERDUE": "Vencida", "REFUNDED": "Estornada",
    "RECEIVED_IN_CASH": "Recebida em dinheiro", "REFUND_REQUESTED": "Estorno solicitado", "REFUND_IN_PROGRESS": "Estorno em andamento",
    "CHARGEBACK_REQUESTED": "Chargeback solicitado", "CHARGEBACK_DISPUTE": "Chargeback em disputa",
    "AWAITING_CHARGEBACK_REVERSAL": "Aguardando reversão de chargeback", "DUNNING_REQUESTED": "Negativação solicitada",
    "DUNNING_RECEIVED": "Recebida (negativação)", "AWAITING_RISK_ANALYSIS": "Em análise de risco",
}
GRUPO_PT = {"pendente": "Pendente", "vencida": "Vencida", "paga": "Paga", "estornada": "Estornada", "cancelada": "Cancelada"}
FORMA_PT = {"BOLETO": "Boleto", "PIX": "Pix", "CREDIT_CARD": "Cartão", "UNDEFINED": "A definir"}
EVENTO_PT = {
    "CRIADA": "Cobrança criada", "EDITADA": "Cobrança editada", "REMOVIDA": "Cobrança cancelada", "RESTAURADA": "Cobrança restaurada",
    "SINCRONIZACAO": "Atualizada na sincronização", "ATUALIZADA": "Atualizada", "PAYMENT_CREATED": "Cobrança criada",
    "PAYMENT_UPDATED": "Cobrança alterada", "PAYMENT_CONFIRMED": "Pagamento confirmado", "PAYMENT_RECEIVED": "Pagamento recebido",
    "PAYMENT_OVERDUE": "Cobrança vencida", "PAYMENT_DELETED": "Cobrança removida", "PAYMENT_RESTORED": "Cobrança restaurada",
    "PAYMENT_REFUNDED": "Pagamento estornado", "PAYMENT_PARTIALLY_REFUNDED": "Estorno parcial",
}


def brl(centavos: int | None) -> str:
    v = (centavos or 0) / 100
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def data_br(iso: str | None) -> str:
    return "/".join(reversed(iso[:10].split("-"))) if iso else "—"
