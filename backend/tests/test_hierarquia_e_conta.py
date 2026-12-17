"""Hierarquia de três níveis (superadmin > admin > comum) e a conta única do Asaas (só o superadmin configura)."""
import pytest
from sqlalchemy import text

from tests.asaas_fake import CHAVE, segredo_app  # noqa: F401


def _usuario(owner_engine, username):
    with owner_engine.connect() as c:
        return c.execute(text("SELECT id, role, is_active FROM users WHERE username = :u"), {"u": username}).one()


# ───────── gestão de usuários por nível ─────────
def test_superadmin_cria_os_tres_niveis(login):
    c, h = login("sup", "superadmin")
    for nome, papel in (("sup2", "superadmin"), ("adm2", "admin"), ("com2", "comum")):
        r = c.post("/api/users", json={"username": nome, "role": papel, "password": "Senha-Nova-123!"}, headers=h)
        assert r.status_code == 201, (papel, r.text)


@pytest.mark.parametrize("papel", ["superadmin", "admin"])
def test_admin_nao_cria_admin_nem_superadmin(login, papel):
    c, h = login("adm", "admin")
    r = c.post("/api/users", json={"username": "x" + papel, "role": papel, "password": "Senha-Nova-123!"}, headers=h)
    assert r.status_code == 403


def test_admin_gerencia_apenas_comuns(login, make_user, owner_engine):
    c, h = login("adm", "admin")
    make_user("outroadm", "admin"); make_user("chefe", "superadmin"); cid = make_user("com", "comum")
    visiveis = {u["username"] for u in c.get("/api/users").json()}
    assert "outroadm" not in visiveis and "chefe" not in visiveis and "com" in visiveis
    for alvo in ("outroadm", "chefe"):
        uid = _usuario(owner_engine, alvo).id
        assert c.patch(f"/api/users/{uid}", json={"role": "comum"}, headers=h).status_code == 404  # nem enxerga
        assert c.patch(f"/api/users/{uid}", json={"is_active": False}, headers=h).status_code == 404
    assert c.patch(f"/api/users/{cid}", json={"role": "admin"}, headers=h).status_code == 403  # não promove
    assert c.patch(f"/api/users/{cid}", json={"is_active": False}, headers=h).status_code == 200


def test_comum_nao_gerencia_ninguem(login, make_user):
    c, h = login("com", "comum")
    uid = make_user("outro", "comum")
    assert c.get("/api/users").status_code == 403
    assert c.patch(f"/api/users/{uid}", json={"is_active": False}, headers=h).status_code == 403


def test_superadmin_gerencia_admin_e_nao_se_rebaixa(login, make_user, owner_engine):
    c, h = login("sup", "superadmin")
    aid = make_user("adm", "admin")
    assert c.patch(f"/api/users/{aid}", json={"role": "comum"}, headers=h).status_code == 200
    eu = _usuario(owner_engine, "sup").id
    assert c.patch(f"/api/users/{eu}", json={"role": "admin"}, headers=h).status_code == 409


# ───────── conta do Asaas: só superadmin ─────────
@pytest.mark.parametrize("papel", ["admin", "comum"])
def test_conta_asaas_so_superadmin(login, papel):
    c, h = login("usuario", papel)
    assert c.get("/api/asaas/conta").status_code == 403
    assert c.put("/api/asaas/conta", json={"api_key": CHAVE, "ambiente": "sandbox"}, headers=h).status_code == 403
    assert c.post("/api/asaas/conta/testar", headers=h).status_code == 403


def test_superadmin_le_conta_sem_expor_a_chave(login, owner_engine):
    from tests.asaas_fake import gravar_conta
    gravar_conta(owner_engine, CHAVE)
    c, h = login("sup", "superadmin")
    r = c.get("/api/asaas/conta")
    assert r.status_code == 200 and CHAVE not in r.text and "api_key_cifrada" not in r.text


# ───────── rotas protegidas sem sessão ─────────
@pytest.mark.parametrize("rota", ["/api/users", "/api/asaas/conta", "/api/empresas", "/api/dashboard", "/api/cadastros/situacoes"])
def test_rotas_protegidas_exigem_login(client, rota):
    assert client.get(rota).status_code == 401


def test_nao_existem_rotas_de_multisindicato(login):
    c, _ = login("sup", "superadmin")
    for rota in ("/api/sindicatos", "/api/sessao/sindicato"):
        assert c.get(rota).status_code == 404
    assert "sindicato" not in c.get("/api/auth/me").text.lower()
