"""Carga inicial: copia a conta Asaas que está no .env (ASAAS_API_KEY etc.) para o banco, CIFRADA, no primeiro sindicato.

  python -m scripts.migrar_asaas_env            # usa o primeiro sindicato (o mais antigo)
  python -m scripts.migrar_asaas_env --sindicato sindinorte   # ou escolhe pelo identificador (slug)

Idempotente: se o sindicato já tem conta, não faz nada. Precisa de APP_SECRET_KEY no .env. Depois de conferir na tela
Sindicatos (chave terminando em ••••XXXX e "Testar conexão" ok), REMOVA as variáveis ASAAS_* do .env e reinicie.
Nunca imprime a chave: só os 4 últimos caracteres."""
import argparse
import sys

from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine
from app.modules.audit import service as audit
from app.modules.sindicatos.contas import gravar_conta
from app.schema import init_db
from app.security.crypto import SegredoIndisponivel


def migrar(slug: str | None = None) -> str:
    cfg = get_settings()
    if not cfg.asaas_api_key.strip():
        return "Nada a migrar: ASAAS_API_KEY não está no .env."
    eng = get_engine()
    init_db(eng)
    with eng.begin() as db:
        if slug:
            s = db.execute(text("SELECT id, nome FROM sindicatos WHERE slug = :s"), {"s": slug}).first()
        else:
            s = db.execute(text("SELECT id, nome FROM sindicatos ORDER BY id LIMIT 1")).first()
        if not s:
            raise SystemExit("Nenhum sindicato encontrado. Crie o sindicato antes (tela Sindicatos).")
        if db.execute(text("SELECT 1 FROM asaas_contas WHERE sindicato_id = :s"), {"s": s.id}).first():
            return f"O sindicato {s.nome} já tem conta Asaas cadastrada; nada foi alterado."
        try:
            gravar_conta(db, s.id, api_key=cfg.asaas_api_key, ambiente=cfg.asaas_ambiente, webhook_token=cfg.asaas_webhook_token or None,
                         webhook_email=cfg.asaas_webhook_email, sync_auto_minutos=cfg.asaas_sync_auto_minutos)
        except SegredoIndisponivel as e:
            raise SystemExit(str(e)) from e
        audit.record(db, None, "asaas_conta_migrada_do_env", username="script", entity_type="sindicato", entity_id=s.id,
                     details={"sindicato": s.nome, "ambiente": cfg.asaas_ambiente, "key_final": cfg.asaas_api_key.strip()[-4:]}, sindicato_id=s.id)
    return (f"Conta Asaas ({cfg.asaas_ambiente}, chave terminando em ••••{cfg.asaas_api_key.strip()[-4:]}) gravada, cifrada, no sindicato {s.nome}.\n"
            "Confira na tela Sindicatos e depois REMOVA as linhas ASAAS_* do .env e reinicie o serviço.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sindicato", help="identificador (slug) do sindicato; padrão: o primeiro")
    print(migrar(ap.parse_args().sindicato))
    sys.exit(0)
