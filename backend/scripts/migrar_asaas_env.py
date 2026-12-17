"""Carga inicial: copia a conta Asaas que está no .env (ASAAS_API_KEY etc.) para o banco, CIFRADA.

  python -m scripts.migrar_asaas_env

Idempotente: se já existe conta no banco, não faz nada. Precisa de APP_SECRET_KEY no .env. Depois de conferir na tela
Configurações (chave terminando em ••••XXXX e "Testar conexão" ok), REMOVA as variáveis ASAAS_* do .env e reinicie."""
import argparse
import sys

from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine
from app.modules.audit import service as audit
from app.modules.asaas.conta import gravar_conta
from app.schema import init_db
from app.security.crypto import SegredoIndisponivel


def migrar() -> str:
    cfg = get_settings()
    if not cfg.asaas_api_key.strip():
        return "Nada a migrar: ASAAS_API_KEY não está no .env."
    eng = get_engine()
    init_db(eng)
    with eng.begin() as db:
        if db.execute(text("SELECT 1 FROM asaas_contas WHERE id = 1")).first():
            return "A conta Asaas já está cadastrada no banco; nada foi alterado."
        try:
            gravar_conta(db, api_key=cfg.asaas_api_key, ambiente=cfg.asaas_ambiente, webhook_token=cfg.asaas_webhook_token or None,
                         webhook_email=cfg.asaas_webhook_email, sync_auto_minutos=cfg.asaas_sync_auto_minutos)
        except SegredoIndisponivel as e:
            raise SystemExit(str(e)) from e
        audit.record(db, None, "asaas_conta_migrada_do_env", username="script", entity_type="asaas",
                     details={"ambiente": cfg.asaas_ambiente, "key_final": cfg.asaas_api_key.strip()[-4:]})
    return (f"Conta Asaas ({cfg.asaas_ambiente}, chave terminando em ••••{cfg.asaas_api_key.strip()[-4:]}) gravada, cifrada, no banco.\n"
            "Confira na tela Configurações e depois REMOVA as linhas ASAAS_* do .env e reinicie o serviço.")


if __name__ == "__main__":
    print(migrar())
    sys.exit(0)
