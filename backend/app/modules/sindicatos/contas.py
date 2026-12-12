"""Conta Asaas de cada sindicato: gravação cifrada e leitura. A chave em claro só existe em memória, no instante do uso."""
import secrets

from sqlalchemy import text

from app.security import crypto


def ctx_api_key(sindicato_id: int) -> str:
    return f"asaas:{sindicato_id}:api_key"


def ctx_webhook_token(sindicato_id: int) -> str:
    return f"asaas:{sindicato_id}:webhook_token"


def novo_webhook_id() -> str:
    return secrets.token_urlsafe(24)  # parte aleatória e opaca da URL pública do webhook


def gravar_conta(db, sindicato_id: int, *, api_key: str, ambiente: str, webhook_token: str | None = None,
                 webhook_email: str | None = None, sync_auto_minutos: int = 30, created_by: int | None = None) -> int:
    """Cria a conta do sindicato (uma por sindicato). Devolve o id. Nada em claro vai ao banco."""
    api_key = api_key.strip()
    cur = db.execute(text(
        "INSERT INTO asaas_contas (sindicato_id, api_key_cifrada, key_final, ambiente, webhook_id, webhook_token_cifrado, "
        "webhook_email, sync_auto_minutos, created_by) VALUES (:s, :k, :f, :a, :w, :t, :e, :m, :u) RETURNING id"),
        {"s": sindicato_id, "k": crypto.cifrar(api_key, ctx_api_key(sindicato_id)), "f": api_key[-4:], "a": ambiente,
         "w": novo_webhook_id(), "t": crypto.cifrar(webhook_token, ctx_webhook_token(sindicato_id)) if webhook_token else None,
         "e": (webhook_email or "").strip() or None, "m": sync_auto_minutos, "u": created_by})
    return cur.scalar_one()
