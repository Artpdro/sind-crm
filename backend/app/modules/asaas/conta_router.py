"""Configuração da conta Asaas do sindicato. Só o superadministrador grava/testa. A chave é cifrada (AES-GCM) e nunca volta pela API:
só `key_final` (4 últimos caracteres), e só para o superadmin. O registro do webhook (sem ver chave nem token) está em /api/asaas/webhook/registrar."""
import hmac
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Connection, text

from app.db import get_db
from app.modules.asaas import client as ac
from app.modules.asaas import conta as contas
from app.modules.audit import service as audit
from app.security import crypto, permissions, ratelimit

router = APIRouter(prefix="/api/asaas/conta", tags=["asaas"])


class AsaasIn(BaseModel):
    api_key: str | None = Field(None, min_length=10, max_length=300)
    ambiente: Literal["sandbox", "producao"]
    webhook_email: str | None = Field(None, max_length=320)
    sync_auto_minutos: int | None = Field(None, ge=0, le=1440)

    @field_validator("api_key")
    @classmethod
    def _chave(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if len(v) < 10 or re.search(r"\s", v):
            raise ValueError("Chave de API inválida.")
        return v

    @field_validator("webhook_email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("E-mail inválido.")
        return v or None


def _recusa(e: Exception) -> HTTPException:
    """Mensagem para o superadmin quando a chave não passa na validação. Nunca inclui a chave."""
    if isinstance(e, ac.AsaasErro) and e.status in (401, 403):
        return HTTPException(status_code=422, detail="O Asaas recusou esta chave. Confira se ela é do ambiente escolhido (sandbox ou produção) e está ativa. Nada foi gravado.")
    if isinstance(e, ac.AsaasErro):
        return HTTPException(status_code=422, detail="Não foi possível validar a chave no Asaas. Nada foi gravado.")
    return HTTPException(status_code=502, detail="O Asaas não respondeu agora; a chave não pôde ser validada. Nada foi gravado: tente de novo em instantes.")


@router.get("")
def ver(user=Depends(permissions.so_super), db: Connection = Depends(get_db)):
    return contas.resumo_publico(contas.obter(db), superadmin=True)


@router.put("")
def salvar(body: AsaasIn, request: Request, user=Depends(permissions.so_super), db: Connection = Depends(get_db)):
    """Grava (cifrada) a chave da conta Asaas, DEPOIS de validá-la com uma chamada leve ao Asaas (consulta de saldo).
    Sem `api_key` só atualiza e-mail do webhook e intervalo da conferência automática (o ambiente tem de ser o atual)."""
    if not ratelimit.allow(db, "asaas_conta", str(user.user_id), 30, 3600):
        raise HTTPException(status_code=429, detail="Muitas tentativas. Aguarde um pouco.")
    atual = contas.obter(db)
    if body.api_key is None:
        if not atual:
            raise HTTPException(status_code=422, detail="Informe a chave de API do Asaas.")
        if body.ambiente != atual["ambiente"]:
            raise HTTPException(status_code=422, detail="Para trocar o ambiente informe também a chave de API.")
        db.execute(text("UPDATE asaas_contas SET webhook_email = COALESCE(:e, webhook_email), sync_auto_minutos = COALESCE(:m, sync_auto_minutos) WHERE id = 1"),
                   {"e": body.webhook_email, "m": body.sync_auto_minutos})
    else:
        try:
            contas.validar_chave(body.api_key, body.ambiente)
        except (ac.AsaasErro, ac.AsaasIndisponivel) as e:
            raise _recusa(e) from e
        if not atual:
            contas.gravar_conta(db, api_key=body.api_key, ambiente=body.ambiente, webhook_email=body.webhook_email,
                                sync_auto_minutos=30 if body.sync_auto_minutos is None else body.sync_auto_minutos, created_by=user.user_id)
        else:
            mesma = False  # mesma chave e ambiente: preserva o webhook já cadastrado no Asaas
            if body.ambiente == atual["ambiente"]:
                try:
                    antiga = db.execute(text("SELECT api_key_cifrada FROM asaas_contas WHERE id = 1")).scalar_one()
                    mesma = hmac.compare_digest(crypto.decifrar(antiga, crypto.CTX_ASAAS_API_KEY).encode(), body.api_key.encode())
                except crypto.SegredoIndisponivel:
                    mesma = False
            db.execute(text("UPDATE asaas_contas SET api_key_cifrada = :k, key_final = :f, ambiente = :a, ativa = 1, "
                            "webhook_email = COALESCE(:e, webhook_email), sync_auto_minutos = COALESCE(:m, sync_auto_minutos) WHERE id = 1"),
                       {"k": crypto.cifrar(body.api_key, crypto.CTX_ASAAS_API_KEY), "f": body.api_key[-4:], "a": body.ambiente,
                        "e": body.webhook_email, "m": body.sync_auto_minutos})
            if not mesma:  # outra conta do Asaas: o webhook antigo não vale mais; novo endereço, token a registrar de novo
                db.execute(text("UPDATE asaas_contas SET webhook_id = :w, webhook_token_cifrado = NULL WHERE id = 1"), {"w": contas.novo_webhook_id()})
        contas.marcar_validacao(db, None)
    # auditoria SEM chave, final da chave ou token
    audit.record(db, request, "asaas_conta_salva", user_id=user.user_id, username=user.username, entity_type="asaas",
                 details={"ambiente": body.ambiente, "chave_trocada": body.api_key is not None})
    db.commit()
    return contas.resumo_publico(contas.obter(db), superadmin=True)


@router.post("/testar")
def testar(request: Request, user=Depends(permissions.so_super), db: Connection = Depends(get_db)):
    """Testa a conexão com a chave JÁ gravada (consulta de saldo). Não devolve nada da credencial."""
    if not contas.obter(db):
        raise HTTPException(status_code=404, detail="A conta do Asaas ainda não foi configurada.")
    if not ratelimit.allow(db, "asaas_conta_teste", str(user.user_id), 60, 3600):
        raise HTTPException(status_code=429, detail="Muitos testes seguidos. Aguarde um pouco.")
    try:
        ac.get_asaas(db).saldo()
        erro, ok = None, True
    except ac.AsaasNaoConfigurado as e:
        erro, ok = str(e), False
    except ac.AsaasErro as e:
        erro, ok = ("O Asaas recusou a chave desta conta." if e.status in (401, 403) else "O Asaas recusou a consulta."), False
    except ac.AsaasIndisponivel:
        erro, ok = "O Asaas não respondeu agora.", False
    contas.marcar_validacao(db, erro)
    audit.record(db, request, "asaas_conta_testada", user_id=user.user_id, username=user.username, entity_type="asaas", details={"ok": ok})
    db.commit()
    c = contas.obter(db)
    return {"ok": ok, "mensagem": "Conexão com o Asaas funcionando." if ok else erro, "ambiente": c["ambiente"], "ultima_validacao_em": c["ultima_validacao_em"]}
