"""Sindicato ativo na sessão, perfil superadmin e gestão de usuários por escopo (Fase 2 do multitenancy)."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import ORIGIN, PASSWORD


@pytest.fixture
def entrar(make_user):
    """Cria o usuário e devolve um navegador NOVO já autenticado (vários usuários ao mesmo tempo)."""
    abertos = []

    def _entrar(username, role="admin", sindicato_id=1, **kw):
        from app.main import app
        uid = make_user(username=username, role=role, sindicato_id=sindicato_id, **kw)
        c = TestClient(app, base_url="http://localhost:5173", raise_server_exceptions=False)
        abertos.append(c)
        r = c.post("/api/auth/login", json={"username": username, "password": PASSWORD}, headers=ORIGIN)
        assert r.status_code == 200, r.text
        return c, {**ORIGIN, "X-CSRF-Token": r.json()["csrf_token"]}, uid, r.json()
    yield _entrar
    for c in abertos:
        c.close()


def _novo(c, h, username, role, sindicato_id=None):
    corpo = {"username": username, "role": role, "password": PASSWORD}
    if sindicato_id is not None:
        corpo["sindicato_id"] = sindicato_id
    return c.post("/api/users", json=corpo, headers=h)


# ---------------- login e sessão ----------------

def test_login_devolve_o_sindicato(entrar, make_sindicato):
    _, _, _, j = entrar("adm1", "admin", 1)
    assert j["user"]["sindicato"]["nome"] == "Sindicato Teste" and j["user"]["role"] == "admin"


def test_superadmin_com_um_so_sindicato_ja_entra_nele_e_com_dois_precisa_escolher(entrar, make_sindicato):
    c, h, _, j = entrar("super1", "superadmin")
    assert j["user"]["sindicato"]["id"] == 1  # só existe um sindicato ativo: já nasce nele
    make_sindicato("Sindicato Dois")
    c2, h2, _, j2 = entrar("super2", "superadmin")
    assert j2["user"]["sindicato"] is None  # agora são dois: escolhe no seletor


def test_login_recusado_se_o_sindicato_esta_inativo_e_mensagem_e_a_mesma(entrar, make_user, client, owner_engine):
    make_user("inativo1", "comum")
    with owner_engine.begin() as c:
        c.execute(text("UPDATE sindicatos SET ativo = 0 WHERE id = 1"))
    r = client.post("/api/auth/login", json={"username": "inativo1", "password": PASSWORD}, headers=ORIGIN)
    errada = client.post("/api/auth/login", json={"username": "inativo1", "password": "Errada-123456"}, headers=ORIGIN)
    assert r.status_code == 401 and r.json() == errada.json()  # não revela o motivo


def test_sessao_aberta_cai_quando_o_sindicato_e_desativado(entrar, owner_engine):
    c, h, _, _ = entrar("adm1", "admin", 1)
    assert c.get("/api/auth/me").status_code == 200
    with owner_engine.begin() as d:
        d.execute(text("UPDATE sindicatos SET ativo = 0 WHERE id = 1"))
    assert c.get("/api/auth/me").status_code == 401  # falha fechada, na hora


def test_lista_de_sindicatos_da_sessao(entrar, make_sindicato):
    make_sindicato("Sindicato Dois")
    c, *_ = entrar("super1", "superadmin")
    assert {s["nome"] for s in c.get("/api/sessao/sindicatos").json()["sindicatos"]} == {"Sindicato Teste", "Sindicato Dois"}
    c2, *_ = entrar("adm1", "admin", 1)
    assert [s["nome"] for s in c2.get("/api/sessao/sindicatos").json()["sindicatos"]] == ["Sindicato Teste"]  # só o dele


def test_so_superadmin_troca_de_sindicato(entrar, make_sindicato, owner_engine):
    sid2 = make_sindicato("Sindicato Dois")
    c, h, _, j = entrar("super1", "superadmin")
    assert j["user"]["sindicato"] is None
    r = c.post("/api/sessao/sindicato", json={"sindicato_id": sid2}, headers=h)
    assert r.status_code == 200 and r.json()["sindicato"]["nome"] == "Sindicato Dois"
    assert c.get("/api/auth/me").json()["user"]["sindicato"]["id"] == sid2
    # renovar a sessão preserva o sindicato escolhido
    assert c.post("/api/auth/refresh", headers=h).status_code == 200
    assert c.get("/api/auth/me").json()["user"]["sindicato"]["id"] == sid2
    # exige CSRF
    assert c.post("/api/sessao/sindicato", json={"sindicato_id": 1}, headers=ORIGIN).status_code == 403
    # admin e comum não trocam (nem tentando o próprio sindicato)
    for papel in ("admin", "comum"):
        cx, hx, *_ = entrar(f"u_{papel}", papel, 1)
        assert cx.post("/api/sessao/sindicato", json={"sindicato_id": sid2}, headers=hx).status_code == 403
        assert cx.get("/api/auth/me").json()["user"]["sindicato"]["id"] == 1
    with owner_engine.connect() as d:
        assert d.execute(text("SELECT count(*) FROM audit_log WHERE action = 'troca_sindicato_negada'")).scalar() == 2
        assert d.execute(text("SELECT sindicato_id FROM audit_log WHERE action = 'sindicato_ativo_alterado'")).scalar() == sid2


def test_troca_para_sindicato_inexistente_ou_inativo(entrar, make_sindicato, owner_engine):
    sid2 = make_sindicato("Sindicato Dois")
    with owner_engine.begin() as d:
        d.execute(text("UPDATE sindicatos SET ativo = 0 WHERE id = :i"), {"i": sid2})
    c, h, *_ = entrar("super1", "superadmin")
    assert c.post("/api/sessao/sindicato", json={"sindicato_id": sid2}, headers=h).status_code == 404
    assert c.post("/api/sessao/sindicato", json={"sindicato_id": 999}, headers=h).status_code == 404


def test_sindicato_nunca_e_aceito_do_cliente(entrar):
    c, h, *_ = entrar("adm1", "admin", 1)
    for extra in ({"X-Sindicato-Id": "2"},):
        assert c.get("/api/auth/me", headers={**h, **extra}).json()["user"]["sindicato"]["id"] == 1
    assert c.get("/api/auth/me?sindicato_id=2").json()["user"]["sindicato"]["id"] == 1


# ---------------- gestão de usuários por escopo ----------------

def test_admin_so_ve_usuarios_do_seu_sindicato_e_nunca_superadmin(entrar, make_user, make_sindicato):
    sid2 = make_sindicato("Sindicato Dois")
    make_user("do_um", "comum", sindicato_id=1)
    make_user("do_dois", "comum", sindicato_id=sid2)
    make_user("chefao", "superadmin")
    c, *_ = entrar("adm1", "admin", 1)
    nomes = {u["username"] for u in c.get("/api/users").json()}
    assert nomes == {"adm1", "do_um"}
    cs, *_ = entrar("super1", "superadmin")
    assert {u["username"] for u in cs.get("/api/users").json()} >= {"adm1", "do_um", "do_dois", "chefao", "super1"}
    assert {u["username"] for u in cs.get(f"/api/users?sindicato_id={sid2}").json()} == {"do_dois"}


def test_comum_nao_gerencia_usuarios(entrar):
    c, h, *_ = entrar("leitor1", "comum", 1)
    assert c.get("/api/users").status_code == 403
    assert _novo(c, h, "novo01", "comum").status_code == 403


def test_admin_cria_usuario_so_no_proprio_sindicato(entrar, make_sindicato):
    sid2 = make_sindicato("Sindicato Dois")
    c, h, *_ = entrar("adm1", "admin", 1)
    r = _novo(c, h, "novo01", "comum")
    assert r.status_code == 201 and r.json()["sindicato_id"] == 1 and r.json()["must_change_password"] is True
    assert _novo(c, h, "novo02", "comum", sindicato_id=sid2).status_code == 403  # nem tentando
    assert _novo(c, h, "novo03", "comum", sindicato_id=1).status_code == 403  # o sindicato nunca vem do corpo
    assert _novo(c, h, "novo04", "superadmin").status_code == 403
    assert _novo(c, h, "novo05", "admin").status_code == 201  # admin pode criar outro admin do seu sindicato


def test_superadmin_cria_escolhendo_o_sindicato(entrar, make_sindicato):
    sid2 = make_sindicato("Sindicato Dois")
    c, h, *_ = entrar("super1", "superadmin")
    assert _novo(c, h, "novo01", "admin").status_code == 422  # falta o sindicato
    assert _novo(c, h, "novo01", "admin", 999).status_code == 422  # sindicato inexistente
    r = _novo(c, h, "novo01", "admin", sid2)
    assert r.status_code == 201 and r.json()["sindicato_id"] == sid2 and r.json()["sindicato_nome"] == "Sindicato Dois"
    assert _novo(c, h, "super02", "superadmin", sid2).status_code == 422  # superadmin não tem sindicato
    r = _novo(c, h, "super02", "superadmin")
    assert r.status_code == 201 and r.json()["sindicato_id"] is None


def test_admin_nao_alcanca_usuarios_de_outro_sindicato_nem_superadmin(entrar, make_user, make_sindicato):
    sid2 = make_sindicato("Sindicato Dois")
    outro = make_user("do_dois", "comum", sindicato_id=sid2)
    chefao = make_user("chefao", "superadmin")
    c, h, *_ = entrar("adm1", "admin", 1)
    for alvo in (outro, chefao):
        assert c.patch(f"/api/users/{alvo}", json={"is_active": False}, headers=h).status_code == 404
        assert c.post(f"/api/users/{alvo}/senha", json={"password": PASSWORD}, headers=h).status_code == 404
        assert c.delete(f"/api/users/{alvo}", headers=h).status_code == 404  # igual a id inexistente


def test_admin_nao_muda_sindicato_nem_promove_a_superadmin(entrar, make_user, make_sindicato):
    sid2 = make_sindicato("Sindicato Dois")
    colega = make_user("colega1", "comum", sindicato_id=1)
    c, h, *_ = entrar("adm1", "admin", 1)
    assert c.patch(f"/api/users/{colega}", json={"sindicato_id": sid2}, headers=h).status_code == 403
    assert c.patch(f"/api/users/{colega}", json={"role": "superadmin"}, headers=h).status_code == 403
    assert c.patch(f"/api/users/{colega}", json={"role": "admin"}, headers=h).status_code == 200


def test_superadmin_move_usuario_de_sindicato_e_sessoes_caem(entrar, make_user, make_sindicato):
    sid2 = make_sindicato("Sindicato Dois")
    cu, hu, uid, _ = entrar("movel01", "comum", 1)
    assert cu.get("/api/auth/me").status_code == 200
    cs, hs, *_ = entrar("super1", "superadmin")
    r = cs.patch(f"/api/users/{uid}", json={"sindicato_id": sid2}, headers=hs)
    assert r.status_code == 200 and r.json()["sindicato_id"] == sid2
    assert cu.get("/api/auth/me").status_code == 401  # sessão antiga caiu


def test_ninguem_altera_o_proprio_perfil_ou_sindicato_nem_se_exclui(entrar, make_sindicato):
    sid2 = make_sindicato("Sindicato Dois")
    c, h, uid, _ = entrar("adm1", "admin", 1)
    assert c.patch(f"/api/users/{uid}", json={"role": "comum"}, headers=h).status_code == 409
    assert c.patch(f"/api/users/{uid}", json={"is_active": False}, headers=h).status_code == 409
    assert c.delete(f"/api/users/{uid}", headers=h).status_code == 409
    cs, hs, sid_user, _ = entrar("super1", "superadmin")
    assert cs.patch(f"/api/users/{sid_user}", json={"role": "admin", "sindicato_id": sid2}, headers=hs).status_code == 409
    assert cs.patch(f"/api/users/{sid_user}", json={"full_name": "Nome novo"}, headers=hs).status_code == 200  # dados comuns pode


def test_superadmin_pode_rebaixar_outro_superadmin_quando_sobra_um_ativo(entrar, make_user):
    cs, hs, uid1, _ = entrar("super1", "superadmin")
    outro = make_user("super2", "superadmin")
    r = cs.patch(f"/api/users/{outro}", json={"role": "comum", "sindicato_id": 1}, headers=hs)
    assert r.status_code == 200 and r.json()["role"] == "comum" and r.json()["sindicato_id"] == 1
    # o único superadmin ativo que sobrou (ele mesmo) não consegue se rebaixar, bloquear nem excluir
    assert cs.patch(f"/api/users/{uid1}", json={"role": "admin", "sindicato_id": 1}, headers=hs).status_code == 409
    assert cs.patch(f"/api/users/{uid1}", json={"is_active": False}, headers=hs).status_code == 409
    assert cs.delete(f"/api/users/{uid1}", headers=hs).status_code == 409


def test_cli_nao_desativa_o_unico_superadmin(make_user):
    from scripts import admin
    make_user("unico01", "superadmin")
    with pytest.raises(admin.ErroUsuario, match="único superadministrador"):
        admin.ativar("unico01", False)
    make_user("segundo1", "superadmin")
    admin.ativar("unico01", False)  # com outro ativo, pode


def test_senha_temporaria_de_usuario_do_proprio_sindicato(entrar, make_user):
    alvo = make_user("colega1", "comum", sindicato_id=1)
    c, h, *_ = entrar("adm1", "admin", 1)
    assert c.post(f"/api/users/{alvo}/senha", json={"password": "Outra-Senha-456!"}, headers=h).status_code == 200


def test_auditoria_registra_o_sindicato(entrar, make_sindicato, owner_engine):
    sid2 = make_sindicato("Sindicato Dois")
    c, h, *_ = entrar("super1", "superadmin")
    assert _novo(c, h, "novo01", "comum", sid2).status_code == 201
    with owner_engine.connect() as d:
        assert d.execute(text("SELECT sindicato_id FROM audit_log WHERE action = 'usuario_criado'")).scalar() == sid2


# ---------------- linha de comando ----------------

def test_cli_cria_superadmin_e_usuario_com_sindicato(monkeypatch, owner_engine):
    from scripts import admin
    monkeypatch.setenv("ADMIN_PASSWORD", PASSWORD)
    admin.criar_usuario("chefao", PASSWORD, "superadmin", trocar_senha=False)
    admin.criar_usuario("gerente1", PASSWORD, "admin", sindicato="sindicato-teste")
    with owner_engine.connect() as d:
        linhas = {r.username: (r.role, r.sindicato_id) for r in d.execute(text("SELECT username, role, sindicato_id FROM users"))}
    assert linhas == {"chefao": ("superadmin", None), "gerente1": ("admin", 1)}
    assert admin.tem_admin_ativo() is True


def test_cli_recusa_combinacoes_invalidas(owner_engine):
    from scripts import admin
    with pytest.raises(admin.ErroUsuario, match="sindicato"):
        admin.criar_usuario("semsind1", PASSWORD, "comum")
    with pytest.raises(admin.ErroUsuario, match="não pertence"):
        admin.criar_usuario("super_x", PASSWORD, "superadmin", sindicato="sindicato-teste")
    with pytest.raises(admin.ErroUsuario, match="não encontrado"):
        admin.criar_usuario("fantasma1", PASSWORD, "comum", sindicato="nao-existe")
