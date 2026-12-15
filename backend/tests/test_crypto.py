import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.security import crypto
from app.security.crypto import SegredoIndisponivel

CHAVE = "k" * 48


@pytest.fixture(autouse=True)
def _chave_mestra():
    antes = get_settings().app_secret_key
    get_settings().app_secret_key = CHAVE
    yield
    get_settings().app_secret_key = antes


def test_cifra_e_decifra():
    seg = "aact_PRODUCAO_segredo_1234567890"
    c = crypto.cifrar(seg, "asaas:1:api_key")
    assert c.startswith("v1.") and seg not in c
    assert crypto.decifrar(c, "asaas:1:api_key") == seg


def test_nonce_aleatorio_mesmo_texto_gera_cifras_diferentes():
    assert crypto.cifrar("x", "ctx") != crypto.cifrar("x", "ctx")


def test_contexto_errado_nao_abre():  # valor copiado para outro sindicato/coluna não decifra
    c = crypto.cifrar("segredo", "asaas:1:api_key")
    with pytest.raises(SegredoIndisponivel):
        crypto.decifrar(c, "asaas:2:api_key")


def test_adulterado_ou_formato_desconhecido_nao_abre():
    c = crypto.cifrar("segredo", "ctx")
    adulterado = c[:-4] + ("AAAA" if not c.endswith("AAAA") else "BBBB")
    with pytest.raises(SegredoIndisponivel):
        crypto.decifrar(adulterado, "ctx")
    with pytest.raises(SegredoIndisponivel):
        crypto.decifrar("texto-puro", "ctx")


def test_chave_mestra_diferente_nao_abre():
    c = crypto.cifrar("segredo", "ctx")
    get_settings().app_secret_key = "z" * 48
    with pytest.raises(SegredoIndisponivel):
        crypto.decifrar(c, "ctx")


def test_sem_chave_mestra_erro_claro():
    get_settings().app_secret_key = ""
    with pytest.raises(SegredoIndisponivel, match="APP_SECRET_KEY"):
        crypto.cifrar("x", "ctx")


def test_producao_se_recusa_a_subir_sem_chave_mestra():
    base = dict(app_env="production", cookie_secure=True, allowed_origins="https://crm.exemplo.com.br")
    with pytest.raises(ValidationError, match="APP_SECRET_KEY"):
        Settings(_env_file=None, app_secret_key="", **base)
    with pytest.raises(ValidationError, match="APP_SECRET_KEY"):
        Settings(_env_file=None, app_secret_key="curta", **base)
    assert Settings(_env_file=None, app_secret_key=CHAVE, **base).is_production


def test_desenvolvimento_nao_exige_chave_mestra():
    assert Settings(_env_file=None, app_env="development", app_secret_key="").app_secret_key == ""
