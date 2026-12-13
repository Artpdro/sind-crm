"""Conta Asaas de cada sindicato: gravação cifrada e leitura. A chave em claro só existe em memória, no instante do uso."""
import secrets

from fastapi import HTTPException
from sqlalchemy import text

from app import timeutil
from app.config import get_settings
from app.modules.asaas import client as ac
from app.modules.asaas import service as svc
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


# ───────── leitura / validação / webhook (usado pelo módulo sindicatos e pelo asaas) ─────────
def obter(db, sindicato_id: int):
    """Linha da conta (SEM decifrar nada) ou None."""
    return db.execute(text(
        "SELECT id, sindicato_id, key_final, ambiente, webhook_id, webhook_token_cifrado IS NOT NULL AS tem_token, webhook_email, "
        "sync_auto_minutos, ativa, ultima_validacao_em, ultimo_erro FROM asaas_contas WHERE sindicato_id = :s"),
        {"s": sindicato_id}).mappings().first()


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


def marcar_validacao(db, sindicato_id: int, erro: str | None) -> None:
    """Guarda o resultado do último teste/uso da conta (mensagem curta, nunca a chave)."""
    db.execute(text("UPDATE asaas_contas SET ultimo_erro = :e, ultima_validacao_em = CASE WHEN :e IS NULL THEN :n ELSE ultima_validacao_em END "
                    "WHERE sindicato_id = :s"), {"e": (erro or None) and erro[:300], "n": timeutil.now(), "s": sindicato_id})


def validar_chave(api_key: str, ambiente: str) -> None:
    """Chamada leve e somente-leitura (GET /v3/finance/balance, saldo da conta). Levanta AsaasErro/AsaasIndisponivel."""
    ac.novo_cliente(api_key, ambiente).saldo()


def registrar_webhook(db, sindicato_id: int, cli) -> dict:
    """Gera um token NOVO, cadastra/atualiza o webhook da conta no Asaas apontando para a URL própria da conta e só então
    grava o token (cifrado). Levanta HTTPException(422) se faltar e-mail/URL pública; erros do Asaas sobem como estão."""
    conta = obter(db, sindicato_id)
    if not conta:
        raise HTTPException(status_code=404, detail="Este sindicato não tem conta do Asaas.")
    if not conta["webhook_email"]:
        raise HTTPException(status_code=422, detail="Informe o e-mail de contato do webhook (exigido pelo Asaas) na configuração do Asaas.")
    url = url_webhook(conta["webhook_id"])
    if not url.startswith("https://"):
        raise HTTPException(status_code=422, detail="Defina FRONTEND_BASE_URL com o endereço público (https://) do sistema antes de registrar o webhook.")
    token = secrets.token_urlsafe(32)  # 43 caracteres (o Asaas aceita 32 a 255)
    nome = db.execute(text("SELECT nome FROM sindicatos WHERE id = :s"), {"s": sindicato_id}).scalar_one()
    dados = {"name": f"CRM {nome}"[:50], "url": url, "email": conta["webhook_email"], "enabled": True, "interrupted": False, "apiVersion": 3,
             "authToken": token, "sendType": "SEQUENTIALLY", "events": list(svc.EVENTOS_PAGAMENTO)}
    existente = next((w for w in cli.listar_webhooks() if w.get("url") == url), None)
    w = cli.atualizar_webhook(existente["id"], dados) if existente else cli.criar_webhook(dados)  # noqa: F841
    db.execute(text("UPDATE asaas_contas SET webhook_token_cifrado = :t WHERE sindicato_id = :s"),
               {"t": crypto.cifrar(token, ctx_webhook_token(sindicato_id)), "s": sindicato_id})
    return {"ok": True, "atualizado": bool(existente), "eventos": list(svc.EVENTOS_PAGAMENTO)}
