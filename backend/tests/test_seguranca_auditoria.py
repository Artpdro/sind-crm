"""Auditoria de segurança: ataques reais contra a API (injeção, CSRF, XSS armazenado, escalada de privilégio, sessão, vazamento)."""
import io
import re
from pathlib import Path

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader
from sqlalchemy import text

from tests.conftest import ORIGIN, PASSWORD

SQLI = ["' OR '1'='1", "'; DROP TABLE empresas; --", "\" OR 1=1 --", "x' UNION SELECT username, password_hash FROM users --",
        "%' AND 1=(SELECT count(*) FROM users) AND '%'='", "\\", "%", "_", "\x00", "a" * 5000]


def _tabelas(engine):
    controle = {"rate_limit_events", "audit_log", "sessions"}  # tabelas de controle: crescem a cada requisição, não são dados de negócio
    with engine.connect() as cn:
        return {r[0]: cn.execute(text(f'SELECT count(*) FROM "{r[0]}"')).scalar_one()
                for r in cn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")) if r[0] not in controle}


@pytest.mark.parametrize("payload", SQLI)
def test_sql_injection_nos_filtros_nao_vaza_nao_quebra_nem_apaga(login, owner_engine, payload):
    c, h = login("adm", "admin")
    c.post("/api/empresas", json={"nome": "Padaria Segura", "cnpj": "11222333000181"}, headers=h)
    antes = _tabelas(owner_engine)
    for campo in ("q", "rua", "bairro", "numero", "cidade"):
        r = c.get("/api/empresas", params={campo: payload})
        assert r.status_code in (200, 422), (campo, r.status_code)
        if r.status_code == 200:
            assert all("password" not in str(i).lower() for i in r.json()["itens"])
            assert r.json()["total"] <= 1  # nunca "todas" por causa de OR 1=1
    for rota in ("/api/mapa/empresas", "/api/relatorios/empresas.pdf", "/api/exportar/empresas.xlsx", "/api/exportar/empresas.pdf"):
        assert c.get(rota, params={"q": payload}).status_code in (200, 404, 422), rota
    assert c.get("/api/empresas", params={"campo": payload}).status_code in (200, 422)
    assert _tabelas(owner_engine) == antes  # nada apagado/alterado


def test_csrf_escrita_sem_token_ou_origem_errada_e_negada_ate_para_admin(login):
    c, h = login("adm", "admin")
    corpo = {"nome": "Sem CSRF"}
    assert c.post("/api/empresas", json=corpo, headers=ORIGIN).status_code == 403                       # sem X-CSRF-Token
    assert c.post("/api/empresas", json=corpo, headers={**h, "X-CSRF-Token": "errado"}).status_code == 403
    assert c.post("/api/empresas", json=corpo, headers={**h, "Origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/empresas", json={"nome": "Com CSRF"}, headers=h).status_code == 201


def test_xss_armazenado_nao_executa_em_nenhuma_saida(login):
    c, h = login("adm", "admin")
    xss = '<script>alert(1)</script><img src=x onerror=alert(2)>'
    r = c.post("/api/empresas", json={"nome": xss, "informacoes_adicionais": xss}, headers=h)
    assert r.status_code == 201
    eid = r.json()["id"]
    lista = c.get("/api/empresas")
    assert lista.headers["content-type"].startswith("application/json") and "nosniff" in lista.headers["x-content-type-options"]
    assert "default-src 'none'" in lista.headers["content-security-policy"]                          # API nunca roda script
    xl = load_workbook(io.BytesIO(c.get("/api/exportar/empresas.xlsx").content))["Empresas"]
    assert xl.cell(row=5, column=1).value == xss and xl.cell(row=5, column=1).data_type == "s"        # literal, não interpretado
    for url in (f"/api/exportar/empresas/{eid}/resumo.pdf", "/api/exportar/empresas.pdf"):
        p = c.get(url)
        assert p.status_code == 200 and p.content[:5] == b"%PDF-"
        assert "alert(1)" in "\n".join(pg.extract_text() for pg in PdfReader(io.BytesIO(p.content)).pages)  # texto puro no PDF


def test_comum_nao_se_promove_nem_mexe_em_usuarios_nem_por_requisicao_manual(login, owner_engine):
    c, h = login("zeca", "comum")
    with owner_engine.connect() as cn:
        meu = cn.execute(text("SELECT id FROM users WHERE username='zeca'")).scalar_one()
    alvos = [("PATCH", f"/api/users/{meu}", {"role": "admin"}), ("POST", "/api/users", {"username": "novo1", "password": PASSWORD, "role": "admin"}),
             ("POST", f"/api/users/{meu}/senha", {"password": PASSWORD}), ("DELETE", f"/api/users/{meu}", None)]
    for m, url, corpo in alvos:
        assert c.request(m, url, json=corpo, headers=h).status_code == 403, (m, url)
    with owner_engine.connect() as cn:
        assert cn.execute(text("SELECT role FROM users WHERE id=:i"), {"i": meu}).scalar_one() == "comum"
    # mass assignment no próprio perfil
    r = c.post("/api/auth/change-password", json={"current_password": PASSWORD, "new_password": "Outra-Senha-Forte-2027!", "role": "admin"}, headers=h)
    with owner_engine.connect() as cn:
        assert cn.execute(text("SELECT role FROM users WHERE id=:i"), {"i": meu}).scalar_one() == "comum"


def test_mudanca_de_perfil_tem_efeito_imediato_e_derruba_sessao_antiga(client, login, make_user, owner_engine):
    adm, ha = login("adm", "admin")
    uid = make_user("maria", "comum")
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app, base_url="http://localhost:5173") as outro:
        r = outro.post("/api/auth/login", json={"username": "maria", "password": PASSWORD}, headers=ORIGIN)
        hm = {**ORIGIN, "X-CSRF-Token": r.json()["csrf_token"]}
        assert outro.post("/api/empresas", json={"nome": "X"}, headers=hm).status_code == 403
        assert adm.patch(f"/api/users/{uid}", json={"role": "admin"}, headers=ha).status_code == 200
        # a sessão antiga não pode continuar válida com o perfil antigo: ou cai (401) ou já vale o novo perfil — nunca o antigo
        st = outro.post("/api/empresas", json={"nome": "Y"}, headers=hm).status_code
        assert st in (401, 201), st
        assert adm.patch(f"/api/users/{uid}", json={"role": "comum"}, headers=ha).status_code == 200
        assert outro.post("/api/empresas", json={"nome": "Z"}, headers=hm).status_code in (401, 403)


def test_usuario_bloqueado_perde_acesso_na_hora(client, login, make_user):
    adm, ha = login("adm", "admin")
    uid = make_user("joana", "comum")
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app, base_url="http://localhost:5173") as outro:
        outro.post("/api/auth/login", json={"username": "joana", "password": PASSWORD}, headers=ORIGIN)
        assert outro.get("/api/empresas").status_code == 200
        assert adm.patch(f"/api/users/{uid}", json={"is_active": False}, headers=ha).status_code == 200
        assert outro.get("/api/empresas").status_code == 401


def test_logout_invalida_a_sessao(login):
    c, h = login("adm", "admin")
    assert c.get("/api/empresas").status_code == 200
    c.post("/api/auth/logout", headers=h)
    assert c.get("/api/empresas").status_code == 401


def test_senhas_so_como_hash_argon2_e_nada_sensivel_nas_respostas(login, owner_engine):
    c, h = login("adm", "admin")
    with owner_engine.connect() as cn:
        hashes = [r[0] for r in cn.execute(text("SELECT password_hash FROM users"))]
    assert hashes and all(x.startswith("$argon2id$") and PASSWORD not in x for x in hashes)
    for url in ("/api/auth/me", "/api/users", "/api/asaas/status"):
        corpo = c.get(url).text.lower()
        assert "password_hash" not in corpo and "argon2" not in corpo and "aact_" not in corpo, url


def test_senha_fraca_e_rejeitada_na_criacao_e_na_redefinicao(login, make_user):
    c, h = login("adm", "admin")
    uid = make_user("fulano", "comum")
    assert c.post("/api/users", json={"username": "novo2", "password": "12345678", "role": "comum"}, headers=h).status_code == 422
    assert c.post(f"/api/users/{uid}/senha", json={"password": "senha"}, headers=h).status_code == 422
    assert c.post(f"/api/users/{uid}/senha", json={"password": "Temporaria-Forte-9!"}, headers=h).status_code == 200


def test_excluir_usuario_regras(login, make_user, owner_engine):
    c, h = login("adm", "admin")
    with owner_engine.connect() as cn:
        eu = cn.execute(text("SELECT id FROM users WHERE username='adm'")).scalar_one()
    assert c.delete(f"/api/users/{eu}", headers=h).status_code == 409                       # nem a si mesmo nem o último admin
    livre = make_user("sem.historico", "comum")
    assert c.delete(f"/api/users/{livre}", headers=h).status_code == 204
    assert c.delete(f"/api/users/{livre}", headers=h).status_code == 404
    com_hist = make_user("com.historico", "comum")
    with owner_engine.begin() as cn:
        eid = cn.execute(text("INSERT INTO empresas (sindicato_id, nome) VALUES (1, 'E') RETURNING id")).scalar_one()
        cn.execute(text("INSERT INTO interacoes (sindicato_id, empresa_id, usuario_id, tipo, descricao, data_interacao) VALUES (1,:e,:u,'visita','x','2026-01-01 00:00:00.000')"), {"e": eid, "u": com_hist})
    assert c.delete(f"/api/users/{com_hist}", headers=h).status_code == 409                   # tem histórico: só bloquear


def test_pagina_estatica_nao_expoe_arquivos_fora_do_frontend(client):
    for p in ("/../backend/.env", "/%2e%2e/%2e%2e/etc/passwd", "/assets/../../backend/app/config.py", "/..%2f..%2fetc/passwd", "/.env", "/backend/.env"):
        r = client.get(p)
        assert "root:" not in r.text and "SECRET" not in r.text and "ASAAS_API_KEY" not in r.text, p
        assert r.status_code in (200, 400, 404)  # 200 = index.html do SPA (fallback), nunca o arquivo pedido
        if r.status_code == 200:
            assert "<div id=\"root\">" in r.text or "<!doctype html>" in r.text.lower()


def test_frontend_compilado_nao_contem_chaves_nem_segredos():
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if not dist.is_dir():
        pytest.skip("frontend/dist ausente")
    padroes = re.compile(r"(\$aact_[A-Za-z0-9_]{10,}|ASAAS_API_KEY\s*[=:]\s*\S{8,}|asaas-access-token\s*[:=]\s*['\"]\w{16,}|BEGIN (RSA )?PRIVATE KEY)")
    for f in dist.rglob("*"):
        if f.is_file() and f.suffix in (".js", ".html", ".css", ".map", ".json"):
            assert not padroes.search(f.read_text(errors="ignore")), f
