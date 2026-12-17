"""Conta Asaas do sindicato (UMA só, linha id = 1): gravação cifrada e leitura. A chave em claro só existe em memória, no instante do uso."""
import secrets

from fastapi import HTTPException
from sqlalchemy import text

from app import timeutil
from app.config import get_settings
from app.modules.asaas import client as ac
from app.modules.asaas import service as svc
from app.security import crypto


def novo_webhook_id() -> str:
    return secrets.token_urlsafe(24)  # parte aleatória e opaca da URL pública do webhook


def gravar_conta(db, *, api_key: str, ambiente: str, webhook_token: str | None = None,
                 webhook_email: str | None = None, sync_auto_minutos: int = 30, created_by: int | None = None) -> int:
    """Cria a conta única do sistema. Nada em claro vai ao banco."""
    api_key = api_key.strip()
    cur = db.execute(text(
        "INSERT INTO asaas_contas (id, api_key_cifrada, key_final, ambiente, webhook_id, webhook_token_cifrado, "
        "webhook_email, sync_auto_minutos, created_by) VALUES (1, :k, :f, :a, :w, :t, :e, :m, :u) RETURNING id"),
        {"k": crypto.cifrar(api_key, crypto.CTX_ASAAS_API_KEY), "f": api_key[-4:], "a": ambiente,
         "w": novo_webhook_id(), "t": crypto.cifrar(webhook_token, crypto.CTX_ASAAS_WEBHOOK_TOKEN) if webhook_token else None,
         "e": (webhook_email or "").strip() or None, "m": sync_auto_minutos, "u": created_by})
    return cur.scalar_one()


# ───────── leitura / validação / webhook ─────────
def obter(db):
    """Linha da conta (SEM decifrar nada) ou None."""
    return db.execute(text(
        "SELECT id, key_final, ambiente, webhook_id, webhook_token_cifrado IS NOT NULL AS tem_token, webhook_email, "
        "sync_auto_minutos, ativa, ultima_validacao_em, ultimo_erro FROM asaas_contas WHERE id = 1")).mappings().first()


def resumo_publico(conta, *, superadmin: bool) -> dict:
    """O que a API pode mostrar da conta. Chave e token NUNCA saem; `key_final` e a URL do webhook só para o superadmin."""
    if not conta:
        return {"configurada": False}
    d = {"configurada": True, "ambiente": conta["ambiente"], "ativa": bool(conta["ativa"]), "webhook_configurado": bool(conta["tem_token"]),
         "sync_auto_minutos": conta["sync_auto_minutos"], "ultima_validacao_em": conta["ultima_validacao_em"], "ultimo_erro": conta["ultimo_erro"]}
    if superadmin:
        d.update(key_final=conta["key_final"], webhook_email=conta["webhook_email"], webhook_url=url_webhook(conta["webhook_id"]))
    return d


def url_webhook(webhook_id: str) -> str:
    return f"{get_settings().frontend_base_url.rstrip('/')}/api/asaas/webhook/{webhook_id}"


def marcar_validacao(db, erro: str | None) -> None:
    """Guarda o resultado do último teste/uso da conta (mensagem curta, nunca a chave)."""
    db.execute(text("UPDATE asaas_contas SET ultimo_erro = :e, ultima_validacao_em = CASE WHEN :e IS NULL THEN :n ELSE ultima_validacao_em END "
                    "WHERE id = 1"), {"e": (erro or None) and erro[:300], "n": timeutil.now()})


def validar_chave(api_key: str, ambiente: str) -> None:
    """Chamada leve e somente-leitura (GET /v3/finance/balance, saldo da conta). Levanta AsaasErro/AsaasIndisponivel."""
    ac.novo_cliente(api_key, ambiente).saldo()


def registrar_webhook(db, cli) -> dict:
    """Gera um token NOVO, cadastra/atualiza o webhook da conta no Asaas apontando para a URL própria da conta e só então
    grava o token (cifrado). Levanta HTTPException(422) se faltar e-mail/URL pública; erros do Asaas sobem como estão."""
    conta = obter(db)
    if not conta:
        raise HTTPException(status_code=404, detail="A conta do Asaas ainda não foi configurada.")
    if not conta["webhook_email"]:
        raise HTTPException(status_code=422, detail="Informe o e-mail de contato do webhook (exigido pelo Asaas) na configuração do Asaas.")
    url = url_webhook(conta["webhook_id"])
    if not url.startswith("https://"):
        raise HTTPException(status_code=422, detail="Defina FRONTEND_BASE_URL com o endereço público (https://) do sistema antes de registrar o webhook.")
    token = secrets.token_urlsafe(32)  # 43 caracteres (o Asaas aceita 32 a 255)
    dados = {"name": "CRM Sindicato", "url": url, "email": conta["webhook_email"], "enabled": True, "interrupted": False, "apiVersion": 3,
             "authToken": token, "sendType": "SEQUENTIALLY", "events": list(svc.EVENTOS_PAGAMENTO)}
    existente = next((w for w in cli.listar_webhooks() if w.get("url") == url), None)
    w = cli.atualizar_webhook(existente["id"], dados) if existente else cli.criar_webhook(dados)  # noqa: F841
    db.execute(text("UPDATE asaas_contas SET webhook_token_cifrado = :t WHERE id = 1"),
               {"t": crypto.cifrar(token, crypto.CTX_ASAAS_WEBHOOK_TOKEN)})
    return {"ok": True, "atualizado": bool(existente), "eventos": list(svc.EVENTOS_PAGAMENTO)}
