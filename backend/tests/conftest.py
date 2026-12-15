import os
import tempfile

import pytest

# Ambiente de teste ANTES de importar a aplicação.
os.environ.update(APP_ENV="test", GEOCODER_AUTO="false", RECEITA_AUTO="false", COOKIE_SECURE="false", ALLOWED_ORIGINS="http://localhost:5173",
                  FRONTEND_BASE_URL="http://localhost:5173")

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app import timeutil  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import get_engine  # noqa: E402
from app.schema import init_db  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402

PASSWORD = "Senha-Forte-123"
ORIGIN = {"Origin": "http://localhost:5173"}


@pytest.fixture(autouse=True)
def _banco_novo(tmp_path):
    """Cada teste roda num arquivo SQLite novo e isolado (nada vaza entre testes)."""
    from app.modules.auth import mailer
    mailer.OUTBOX.clear()
    from app.modules.geocoding import service as gsvc
    gsvc.resetar_estatisticas()
    get_engine.cache_clear()
    get_settings().database_url = f"sqlite:///{tmp_path / 'teste.db'}"
    get_settings().cnefe_db = str(tmp_path / 'cnefe.db')
    get_settings().tiles_dir = str(tmp_path / 'tiles')
    get_settings().pdf_mapa_ruas = False  # testes nunca acessam a internet; os de mapa de ruas ligam e usam um servidor falso
    from app.modules.geocoding import cnefe as _cn
    _cn.limpar_cache()
    from app.modules.receita import client as _rc

    def _sem_internet(*a, **k):
        raise OSError("testes não acessam a internet")
    _rc._instancia = _rc.ConsultaReceita(abrir=_sem_internet)  # testes que precisam trocam por um servidor falso
    init_db(get_engine())
    # Sindicato padrão dos testes (id 1) com os cadastros-padrão: equivale ao "Sindinorte" de produção.
    with get_engine().begin() as c:
        _novo_sindicato(c, "Sindicato Teste")
    yield
    get_engine().dispose()
    get_engine.cache_clear()


def _novo_sindicato(c, nome: str) -> int:
    import re
    from app.seed import semear_cadastros
    slug = re.sub(r"[^a-z0-9]+", "-", nome.lower()).strip("-")
    sid = c.execute(text("INSERT INTO sindicatos (nome, slug) VALUES (:n, :s) RETURNING id"), {"n": nome, "s": slug}).scalar_one()
    semear_cadastros(c, sid)
    return sid


@pytest.fixture
def make_sindicato():
    """Cria outro sindicato (com os cadastros-padrão). Retorna o id."""
    def _make(nome="Sindicato Outro"):
        with get_engine().begin() as c:
            return _novo_sindicato(c, nome)
    return _make


@pytest.fixture
def owner_engine():
    """Acesso direto ao banco (para preparar/inspecionar dados, fora da API)."""
    return get_engine()


@pytest.fixture
def client():
    from app.main import app
    with TestClient(app, base_url="http://localhost:5173", raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def make_user():
    def _make(username="ana", role="admin", password=PASSWORD, email=None, must_change=False, active=True, sindicato_id=1):
        # superadmin não pertence a sindicato; admin/comum pertencem ao sindicato 1 (o padrão dos testes) se nada for dito
        sid = None if role == "superadmin" else sindicato_id
        with get_engine().begin() as c:
            return c.execute(
                text("INSERT INTO users (username, email, role, sindicato_id, password_hash, must_change_password, is_active) "
                     "VALUES (:u, :e, :r, :s, :h, :m, :a) RETURNING id"),
                {"u": username, "e": email, "r": role, "s": sid, "h": hash_password(password), "m": int(must_change), "a": int(active)},
            ).scalar_one()
    return _make


@pytest.fixture
def login(client, make_user):
    """Cria usuário e autentica. Retorna (client, csrf_headers)."""
    def _login(username="ana", role="admin", **kw):
        make_user(username=username, role=role, **kw)
        r = client.post("/api/auth/login", json={"username": username, "password": PASSWORD}, headers=ORIGIN)
        assert r.status_code == 200, r.text
        return client, {**ORIGIN, "X-CSRF-Token": r.json()["csrf_token"]}
    return _login


@pytest.fixture
def asaas():
    """Asaas simulado já ligado ao sistema (cliente injetado). Chave de teste; nada sai para a internet."""
    from app.modules.asaas import client as ac
    from tests.asaas_fake import FakeAsaas
    fake = FakeAsaas()
    ac.usar(fake.cliente())
    yield fake
    ac.usar(None)
