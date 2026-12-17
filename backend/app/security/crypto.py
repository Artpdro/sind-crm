"""Cifra das chaves do Asaas em repouso (AES-256-GCM).

A chave mestra vem de APP_SECRET_KEY (.env). Dela deriva-se, com HKDF, a chave de 256 bits; cada valor usa um
nonce aleatório novo e a "etiqueta" de contexto (aad) amarra o texto cifrado ao seu uso: um valor copiado de
outra coluna não decifra. Formato gravado: "v1." + base64url(nonce || cifra+tag).
Nada aqui registra, imprime ou devolve a chave em claro além do retorno de `decifrar`."""
import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings

_PREFIXO = "v1."
_INFO = b"sindnorte/asaas-credenciais/v1"

# Contextos (aad) da conta única do Asaas: amarram cada valor cifrado ao seu uso.
CTX_ASAAS_API_KEY = "asaas:api_key"
CTX_ASAAS_WEBHOOK_TOKEN = "asaas:webhook_token"


class SegredoIndisponivel(RuntimeError):
    """APP_SECRET_KEY ausente/curta, ou valor cifrado que não abre (chave errada ou dado adulterado)."""


def _chave() -> bytes:
    mestra = get_settings().app_secret_key.strip()
    if len(mestra) < 32:
        raise SegredoIndisponivel("APP_SECRET_KEY não configurada (32+ caracteres). Ela é necessária para guardar chaves do Asaas.")
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_INFO).derive(mestra.encode("utf-8"))


def cifrar(texto: str, contexto: str) -> str:
    nonce = os.urandom(12)
    cifra = AESGCM(_chave()).encrypt(nonce, texto.encode("utf-8"), contexto.encode("utf-8"))
    return _PREFIXO + base64.urlsafe_b64encode(nonce + cifra).decode("ascii")


def decifrar(valor: str, contexto: str) -> str:
    if not valor.startswith(_PREFIXO):
        raise SegredoIndisponivel("Valor cifrado em formato desconhecido.")
    try:
        bruto = base64.urlsafe_b64decode(valor[len(_PREFIXO):].encode("ascii"))
        return AESGCM(_chave()).decrypt(bruto[:12], bruto[12:], contexto.encode("utf-8")).decode("utf-8")
    except (InvalidTag, ValueError) as e:
        raise SegredoIndisponivel("Não foi possível abrir o valor cifrado (APP_SECRET_KEY diferente da usada ao gravar?).") from e
