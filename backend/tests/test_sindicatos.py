"""Módulo Sindicatos: CRUD (só superadmin), conta Asaas validada antes de gravar, teste de conexão e registro do webhook."""
import json
import logging

import pytest
from sqlalchemy import text

from app.modules.asaas import client as ac
from app.modules.sindicatos import contas
from app.security import crypto
from tests.asaas_fake import CHAVE_A, CHAVE_B, ContasFake, FakeAsaas, gravar_conta, segredo_app  # noqa: F401

CHAVE_RUIM = "$aact_chave_que_o_asaas_nao_conhece_" + "9" * 10


@pytest.fixture
def mux():
    fa, fb = FakeAsaas(CHAVE_A), FakeAsaas(CHAVE_B, base=5000)
    m = ContasFake(a=fa, b=fb)
    ac.usar(None)
    ac.usar_transporte(m)
    yield m
    ac.usar_transporte(None)
    ac.usar(None)


@pytest.fixture
def root(login):
    return login("root", "superadmin")


def _conta(engine, sid):
    with engine.connect() as db:
        return db.execute(text("SELECT * FROM asaas_contas WHERE sindicato_id = :s"), {"s": sid}).mappings().first()


# ───────── permissões ─────────
def test_so_superadmin_acessa(login, mux, client):
    c, h = login("adm", "admin")
    corpo = {"ambiente": "sandbox", "api_key": CHAVE_A}
    assert c.get("/api/sindicatos").status_code == 403
    assert c.post("/api/sindicatos", json={"nome": "X Y"}, headers=h).status_code == 403
    assert c.put("/api/sindicatos/1", json={"nome": "Novo Nome"}, headers=h).status_code == 403
    assert c.delete("/api/sindicatos/1", headers=h).status_code == 403
    assert c.put("/api/sindicatos/1/asaas", json=corpo, headers=h).status_code == 403
    assert c.post("/api/sindicatos/1/asaas/testar", headers=h).status_code == 403
    cv, hv = login("vera", "comum")
    assert cv.get("/api/sindicatos").status_code == 403
    assert cv.post("/api/sindicatos/1/asaas/webhook", headers=hv).status_code == 403
    client.cookies.clear()
    assert client.get("/api/sindicatos").status_code == 401


# ───────── CRUD ─────────
def test_criar_semeia_cadastros_gera_slug_unico_e_recusa_nome_repetido(root, owner_engine):
    c, h = root
    r = c.post("/api/sindicatos", json={"nome": "Sindicato Ação  Norte"}, headers=h)
    assert r.status_code == 201
    novo = r.json()
    assert novo["slug"] == "sindicato-acao-norte" and novo["ativo"] and novo["asaas"] == {"configurada": False}
    with owner_engine.connect() as db:
        for t, n in (("situacoes", 7), ("portes", 4), ("tipos_empresa", 3)):
            assert db.execute(text(f"SELECT count(*) FROM {t} WHERE sindicato_id = :s"), {"s": novo["id"]}).scalar_one() == n  # nosec B608
    assert c.post("/api/sindicatos", json={"nome": "sindicato ação norte"}, headers=h).status_code == 409
    r2 = c.post("/api/sindicatos", json={"nome": "Sindicato Acao Norte"}, headers=h)  # nome diferente, mesmo slug
    assert r2.status_code == 201 and r2.json()["slug"] == "sindicato-acao-norte-2"
    assert c.post("/api/sindicatos", json={"nome": "A"}, headers=h).status_code == 422
    assert c.post("/api/sindicatos", json={"nome": "Ok Nome", "sindicato_id": 1, "slug": "x"}, headers=h).status_code == 201  # extras ignorados


def test_listar_para_superadmin_traz_resumo_com_key_final(root, mux, owner_engine):
    c, h = root
    gravar_conta(owner_engine, 1, CHAVE_A, token="t" * 40, email="a@x.com")
    itens = c.get("/api/sindicatos").json()
    s1 = next(i for i in itens if i["id"] == 1)
    assert s1["asaas"]["configurada"] and s1["asaas"]["key_final"] == CHAVE_A[-4:] and s1["asaas"]["ambiente"] == "sandbox"
    assert s1["asaas"]["webhook_configurado"] is True and CHAVE_A not in json.dumps(itens)


def test_editar_inativar_e_excluir(root, owner_engine, make_user, make_sindicato):
    c, h = root
    sid = c.post("/api/sindicatos", json={"nome": "Temporario"}, headers=h).json()["id"]
    assert c.put(f"/api/sindicatos/{sid}", json={"nome": "Temporario Renomeado"}, headers=h).json()["nome"] == "Temporario Renomeado"
    assert c.put(f"/api/sindicatos/{sid}", json={"nome": "Sindicato Teste"}, headers=h).status_code == 409
    assert c.put(f"/api/sindicatos/{sid}", json={"ativo": False}, headers=h).json()["ativo"] is False
    assert c.put("/api/sindicatos/9999", json={"ativo": False}, headers=h).status_code == 404
    assert c.delete(f"/api/sindicatos/{sid}", headers=h).json() == {"excluido": True, "inativado": False}  # vazio: some de vez
    assert c.delete(f"/api/sindicatos/{sid}", headers=h).status_code == 404
    com_dados = make_sindicato("Com Dados")
    with owner_engine.begin() as db:
        db.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj) VALUES (:s, 'E', '11222333000181')"), {"s": com_dados})
    assert c.delete(f"/api/sindicatos/{com_dados}", headers=h).json() == {"excluido": False, "inativado": True}
    with owner_engine.connect() as db:
        assert db.execute(text("SELECT ativo FROM sindicatos WHERE id = :s"), {"s": com_dados}).scalar_one() == 0
        assert db.execute(text("SELECT count(*) FROM empresas WHERE sindicato_id = :s"), {"s": com_dados}).scalar_one() == 1  # nada se perde


# ───────── conta Asaas ─────────
def test_salvar_chave_valida_antes_e_devolve_so_key_final(root, mux, owner_engine, caplog):
    caplog.set_level(logging.DEBUG)
    c, h = root
    r = c.put("/api/sindicatos/1/asaas", json={"api_key": CHAVE_A, "ambiente": "sandbox", "webhook_email": "fin@x.com"}, headers=h)
    assert r.status_code == 200
    j = r.json()
    assert j["configurada"] and j["key_final"] == CHAVE_A[-4:] and j["ambiente"] == "sandbox" and j["ativa"] and j["webhook_configurado"] is False
    assert CHAVE_A not in r.text and CHAVE_A not in caplog.text
    assert mux["a"].chamou("GET", "/finance/balance") == 1  # a validação foi uma consulta de saldo
    row = _conta(owner_engine, 1)
    assert CHAVE_A not in json.dumps(dict(row), default=str) and row["api_key_cifrada"].startswith("v1.")
    assert crypto.decifrar(row["api_key_cifrada"], contas.ctx_api_key(1)) == CHAVE_A and row["ultima_validacao_em"]
    with owner_engine.connect() as db:
        det = json.dumps([r[0] for r in db.execute(text("SELECT details FROM audit_log WHERE action LIKE 'asaas_%'"))])
    assert CHAVE_A not in det and CHAVE_A[-4:] not in det


def test_chave_recusada_pelo_asaas_nao_grava_nada(root, mux, owner_engine, caplog):
    caplog.set_level(logging.DEBUG)
    c, h = root
    r = c.put("/api/sindicatos/1/asaas", json={"api_key": CHAVE_RUIM, "ambiente": "sandbox"}, headers=h)
    assert r.status_code == 422 and "Nada foi gravado" in r.json()["detail"] and CHAVE_RUIM not in r.text and CHAVE_RUIM not in caplog.text
    assert _conta(owner_engine, 1) is None
    # conta já existente continua intacta se a troca for recusada
    gravar_conta(owner_engine, 1, CHAVE_A)
    antes = _conta(owner_engine, 1)["api_key_cifrada"]
    assert c.put("/api/sindicatos/1/asaas", json={"api_key": CHAVE_RUIM, "ambiente": "sandbox"}, headers=h).status_code == 422
    assert _conta(owner_engine, 1)["api_key_cifrada"] == antes


def test_asaas_fora_do_ar_na_validacao_nao_grava(root, owner_engine):
    f = FakeAsaas(CHAVE_A)
    ac.usar_transporte(f)
    try:
        f.falhas = ["timeout"]
        c, h = root
        r = c.put("/api/sindicatos/1/asaas", json={"api_key": CHAVE_A, "ambiente": "sandbox"}, headers=h)
        assert r.status_code == 502 and "Nada foi gravado" in r.json()["detail"] and _conta(owner_engine, 1) is None
    finally:
        ac.usar_transporte(None)


def test_validacoes_de_entrada(root, mux):
    c, h = root
    for ruim in ({"api_key": CHAVE_A, "ambiente": "teste"}, {"api_key": "curta", "ambiente": "sandbox"}, {"api_key": "com espaco " + "x" * 12, "ambiente": "sandbox"},
                 {"api_key": CHAVE_A, "ambiente": "sandbox", "webhook_email": "sem-arroba"}, {"api_key": CHAVE_A, "ambiente": "sandbox", "sync_auto_minutos": -1}):
        assert c.put("/api/sindicatos/1/asaas", json=ruim, headers=h).status_code == 422
    assert c.put("/api/sindicatos/1/asaas", json={"ambiente": "sandbox"}, headers=h).status_code == 422  # sem conta, sem chave
    assert c.put("/api/sindicatos/999/asaas", json={"api_key": CHAVE_A, "ambiente": "sandbox"}, headers=h).status_code == 404


def test_trocar_chave_preserva_webhook_se_for_a_mesma_e_zera_se_for_outra(root, mux, owner_engine):
    c, h = root
    assert c.put("/api/sindicatos/1/asaas", json={"api_key": CHAVE_A, "ambiente": "sandbox", "webhook_email": "a@x.com"}, headers=h).status_code == 200
    with owner_engine.begin() as db:
        db.execute(text("UPDATE asaas_contas SET webhook_token_cifrado = :t WHERE sindicato_id = 1"), {"t": crypto.cifrar("t" * 40, contas.ctx_webhook_token(1))})
    antes = _conta(owner_engine, 1)
    assert c.put("/api/sindicatos/1/asaas", json={"api_key": CHAVE_A, "ambiente": "sandbox", "sync_auto_minutos": 15}, headers=h).status_code == 200
    mesma = _conta(owner_engine, 1)
    assert mesma["webhook_id"] == antes["webhook_id"] and mesma["webhook_token_cifrado"] and mesma["sync_auto_minutos"] == 15
    assert c.put("/api/sindicatos/1/asaas", json={"api_key": CHAVE_B, "ambiente": "sandbox"}, headers=h).status_code == 200
    outra = _conta(owner_engine, 1)
    assert outra["webhook_id"] != antes["webhook_id"] and outra["webhook_token_cifrado"] is None and outra["key_final"] == CHAVE_B[-4:]
    assert outra["webhook_email"] == "a@x.com"  # o que não foi informado é mantido
    # só e-mail/intervalo, sem a chave
    r = c.put("/api/sindicatos/1/asaas", json={"ambiente": "sandbox", "webhook_email": "novo@x.com"}, headers=h)
    assert r.status_code == 200 and r.json()["webhook_email"] == "novo@x.com" and _conta(owner_engine, 1)["key_final"] == CHAVE_B[-4:]
    assert c.put("/api/sindicatos/1/asaas", json={"ambiente": "producao"}, headers=h).status_code == 422  # trocar ambiente exige a chave


def test_testar_conexao(root, mux, owner_engine):
    c, h = root
    assert c.post("/api/sindicatos/1/asaas/testar", headers=h).status_code == 404  # sem conta
    gravar_conta(owner_engine, 1, CHAVE_A)
    r = c.post("/api/sindicatos/1/asaas/testar", headers=h)
    assert r.status_code == 200 and r.json()["ok"] is True and CHAVE_A not in r.text
    assert _conta(owner_engine, 1)["ultimo_erro"] is None
    mux.por_chave.pop(CHAVE_A)  # o Asaas passa a recusar a chave
    r = c.post("/api/sindicatos/1/asaas/testar", headers=h)
    assert r.status_code == 200 and r.json()["ok"] is False and CHAVE_A not in r.text
    assert _conta(owner_engine, 1)["ultimo_erro"] and CHAVE_A not in _conta(owner_engine, 1)["ultimo_erro"]


# ───────── webhook ─────────
def test_registrar_webhook_superadmin_em_qualquer_sindicato_e_admin_so_no_proprio(login, mux, owner_engine, make_sindicato, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "frontend_base_url", "https://crm.exemplo.com/")
    sb = make_sindicato("Sindicato B")
    wa = gravar_conta(owner_engine, 1, CHAVE_A, email="a@x.com")
    wb = gravar_conta(owner_engine, sb, CHAVE_B, email="b@x.com")
    adm, ha = login("adm_a", "admin")
    r = adm.post("/api/sindicatos/1/asaas/webhook", headers=ha)
    assert r.status_code == 200 and "url" not in r.json() and "token" not in r.text.lower().replace("authtoken", "")
    assert adm.post(f"/api/sindicatos/{sb}/asaas/webhook", headers=ha).status_code == 404  # outro sindicato
    assert adm.post("/api/sindicatos/999/asaas/webhook", headers=ha).status_code == 404
    assert not mux["b"].webhooks and mux["a"].webhooks[0]["url"] == f"https://crm.exemplo.com/api/asaas/webhook/{wa}"
    tok_a = mux["a"].webhooks[0]["authToken"]
    assert tok_a not in r.text and len(tok_a) >= 32
    root, hr = login("root", "superadmin")
    r = root.post(f"/api/sindicatos/{sb}/asaas/webhook", headers=hr)
    assert r.status_code == 200 and r.json()["url"] == f"https://crm.exemplo.com/api/asaas/webhook/{wb}" and r.json()["atualizado"] is False
    assert mux["b"].webhooks[0]["authToken"] not in r.text and mux["b"].webhooks[0]["authToken"] != tok_a
    # o token gravado é o que foi para o Asaas daquela conta, cifrado, e o webhook passa a valer na URL certa
    with owner_engine.connect() as db:
        guardado = crypto.decifrar(db.execute(text("SELECT webhook_token_cifrado FROM asaas_contas WHERE sindicato_id = :s"), {"s": sb}).scalar_one(), contas.ctx_webhook_token(sb))
    assert guardado == mux["b"].webhooks[0]["authToken"]
    assert root.post(f"/api/sindicatos/{sb}/asaas/webhook", headers=hr).json()["atualizado"] is True and len(mux["b"].webhooks) == 1


def test_registrar_webhook_exige_conta_email_e_url_publica(root, mux, owner_engine, monkeypatch):
    from app.config import get_settings
    c, h = root
    assert c.post("/api/sindicatos/1/asaas/webhook", headers=h).status_code == 404  # sem conta
    gravar_conta(owner_engine, 1, CHAVE_A)
    assert c.post("/api/sindicatos/1/asaas/webhook", headers=h).status_code == 422  # sem e-mail
    with owner_engine.begin() as db:
        db.execute(text("UPDATE asaas_contas SET webhook_email = 'a@x.com' WHERE sindicato_id = 1"))
    assert c.post("/api/sindicatos/1/asaas/webhook", headers=h).status_code == 422  # FRONTEND_BASE_URL sem https
    monkeypatch.setattr(get_settings(), "frontend_base_url", "https://crm.exemplo.com")
    mux["a"].falhas = [401]
    r = c.post("/api/sindicatos/1/asaas/webhook", headers=h)
    assert r.status_code == 502 and _conta(owner_engine, 1)["webhook_token_cifrado"] is None  # Asaas recusou: nada gravado
