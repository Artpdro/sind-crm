"""Asaas por sindicato: duas contas distintas (A = sindicato 1, B = outro) que NUNCA se tocam: dados, credenciais, webhook,
laço automático, travas e segredos."""
import json
import logging
import time
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.modules.asaas import client as ac
from app.modules.asaas import service as svc
from app.modules.asaas.auto import ConferenciaAutomatica
from tests.asaas_fake import CHAVE_A, CHAVE_B, ContasFake, FakeAsaas, cnpj, gravar_conta, segredo_app  # noqa: F401

TA, TB = "a" * 20 + "TOKEN-DA-CONTA-A" + "1" * 8, "b" * 20 + "TOKEN-DA-CONTA-B" + "2" * 8
FUTURO = (date.today() + timedelta(days=20)).isoformat()
SEGREDOS = (CHAVE_A, CHAVE_B, TA, TB)


@pytest.fixture
def duas(owner_engine, make_sindicato):
    """Duas contas do Asaas simuladas, ligadas aos sindicatos 1 (A) e B pela credencial GRAVADA (cifrada) no banco."""
    sb = make_sindicato("Sindicato B")
    fa, fb = FakeAsaas(CHAVE_A), FakeAsaas(CHAVE_B, base=5000)
    mux = ContasFake(a=fa, b=fb)
    ac.usar(None)
    ac.usar_transporte(mux)
    wa = gravar_conta(owner_engine, 1, CHAVE_A, token=TA, email="a@x.com")
    wb = gravar_conta(owner_engine, sb, CHAVE_B, token=TB, email="b@x.com")
    yield type("D", (), dict(fa=fa, fb=fb, mux=mux, sb=sb, wa=wa, wb=wb))
    ac.usar_transporte(None)
    ac.usar(None)


def _sync(engine, sid, tipo="completa"):
    return svc.executar_sincronizacao(engine, sid, ac.get_asaas(sid), tipo, "manual", None)


def _n(engine, tabela, sid):
    with engine.connect() as db:
        return db.execute(text(f"SELECT count(*) FROM {tabela} WHERE sindicato_id = :s"), {"s": sid}).scalar_one()  # nosec B608


def _esperar(c, tentativas=200):
    for _ in range(tentativas):
        s = c.get("/api/asaas/status").json()
        if not s["sincronizando"] and s["ultimas_sincronizacoes"] and s["ultimas_sincronizacoes"][0]["situacao"] != "rodando":
            return s
        time.sleep(0.05)
    raise AssertionError("sincronização não terminou")


# ───────── sincronização ─────────
def test_sincronizacao_de_um_sindicato_nao_toca_dados_nem_credencial_do_outro(duas, owner_engine):
    comum = cnpj(7)  # o MESMO CNPJ existe nos dois sindicatos
    ca = duas.fa.add_cliente("Padaria A", comum)
    duas.fa.add_cobranca(ca["id"], 100.0)
    duas.fb.add_cliente("Padaria B", comum)
    duas.fb.add_cliente("Outra B", cnpj(8))
    assert _sync(owner_engine, 1)
    assert set(duas.mux.chaves_vistas) == {CHAVE_A}  # a conta B nem foi chamada
    assert not duas.fb.chamadas
    assert _n(owner_engine, "empresas", 1) == 1 and _n(owner_engine, "empresas", duas.sb) == 0
    assert _n(owner_engine, "asaas_cobrancas", 1) == 1 and _n(owner_engine, "asaas_cobrancas", duas.sb) == 0
    assert _sync(owner_engine, duas.sb)
    assert set(duas.mux.chaves_vistas) == {CHAVE_A, CHAVE_B}
    assert _n(owner_engine, "empresas", duas.sb) == 2 and _n(owner_engine, "asaas_cobrancas", duas.sb) == 0
    with owner_engine.connect() as db:
        nomes = {r[0]: r[1] for r in db.execute(text("SELECT sindicato_id, nome FROM empresas WHERE cnpj = :c"), {"c": comum})}
        assert nomes == {1: "Padaria A", duas.sb: "Padaria B"}  # cada um com a sua cópia, sem mistura
    assert _n(owner_engine, "asaas_sincronizacoes", 1) == 1 and _n(owner_engine, "asaas_sincronizacoes", duas.sb) == 1


def test_cliente_removido_de_um_asaas_nao_marca_o_outro(duas, owner_engine):
    a = duas.fa.add_cliente("A", cnpj(1))
    b = duas.fb.add_cliente("B", cnpj(1))
    _sync(owner_engine, 1)
    _sync(owner_engine, duas.sb)
    duas.fa.clientes[a["id"]]["deleted"] = True
    _sync(owner_engine, 1)
    with owner_engine.connect() as db:
        r = dict(db.execute(text("SELECT sindicato_id, removido_no_asaas FROM asaas_clientes")).all())
    assert r == {1: 1, duas.sb: 0}
    assert b["id"]


def test_sincronizar_pela_api_usa_a_conta_do_sindicato_do_usuario(duas, login, owner_engine):
    duas.fa.add_cliente("So A", cnpj(11))
    duas.fb.add_cliente("So B 1", cnpj(12))
    duas.fb.add_cliente("So B 2", cnpj(13))
    c, h = login("adm_b", "admin", sindicato_id=duas.sb)
    assert c.post("/api/asaas/sincronizar", headers=h).status_code == 202
    s = _esperar(c)
    assert s["empresas_vinculadas"] == 2 and s["ultimas_sincronizacoes"][0]["resumo"]["clientes"]["criadas"] == 2
    assert not duas.fa.chamadas
    assert _n(owner_engine, "empresas", 1) == 0


def test_trava_de_sincronizacao_e_por_sindicato(duas, owner_engine):
    assert svc._trava(1).acquire(blocking=False)
    try:
        assert _sync(owner_engine, 1) is None  # A ocupado
        assert _sync(owner_engine, duas.sb)  # B segue livre
    finally:
        svc._trava(1).release()
    assert not svc.sincronizacao_em_andamento(1)


# ───────── cobrança e rotas ─────────
def _empresa(engine, sid, nome, doc):
    with engine.begin() as db:
        return db.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj) VALUES (:s, :n, :c) RETURNING id"), {"s": sid, "n": nome, "c": doc}).scalar_one()


def test_criar_cobranca_vai_so_para_a_conta_do_sindicato(duas, login, owner_engine):
    ea = _empresa(owner_engine, 1, "Emp A", cnpj(21))
    eb = _empresa(owner_engine, duas.sb, "Emp B", cnpj(22))
    c, h = login("adm_a", "admin")
    assert c.post(f"/api/asaas/empresas/{ea}/enviar", headers=h).status_code == 200
    corpo = {"chave": str(uuid.uuid4()), "valor": 99.9, "descricao": "Mensalidade", "vencimento": FUTURO}
    r = c.post(f"/api/asaas/empresas/{ea}/cobrancas", json=corpo, headers=h)
    assert r.status_code == 201
    assert len(duas.fa.cobrancas) == 1 and not duas.fb.clientes and not duas.fb.cobrancas and not duas.fb.chamadas
    pid = r.json()["cobranca"]["asaas_id"]
    # empresa/cobrança do outro sindicato: 404 igual a inexistente, e nada sai para o Asaas de B
    assert c.post(f"/api/asaas/empresas/{eb}/enviar", headers=h).status_code == 404
    assert c.post(f"/api/asaas/empresas/{eb}/cobrancas", json={**corpo, "chave": str(uuid.uuid4())}, headers=h).status_code == 404
    assert c.get(f"/api/asaas/empresas/{eb}/financeiro").status_code == 404
    assert c.get(f"/api/asaas/empresas/{eb}/cobrancas/{pid}/linha-digitavel").status_code == 404
    assert not duas.fb.chamadas
    # a mesma chave de envio (UUID) em outro sindicato é outra cobrança: chaves de idempotência são por sindicato
    cb, hb = login("adm_b", "admin", sindicato_id=duas.sb)
    assert cb.post(f"/api/asaas/empresas/{eb}/enviar", headers=hb).status_code == 200
    r2 = cb.post(f"/api/asaas/empresas/{eb}/cobrancas", json=corpo, headers=hb)
    assert r2.status_code == 201 and len(duas.fb.cobrancas) == 1 and len(duas.fa.cobrancas) == 1
    assert cb.get(f"/api/asaas/empresas/{ea}/financeiro").status_code == 404
    assert cb.patch(f"/api/asaas/empresas/{eb}/cobrancas/{pid}", json={"valor": 1}, headers=hb).status_code == 404  # cobrança de A, empresa de B


def test_painel_e_status_so_mostram_o_proprio_sindicato(duas, login, owner_engine):
    duas.fa.add_cobranca(duas.fa.add_cliente("A", cnpj(31))["id"], 500.0, "2020-01-01", status="OVERDUE")
    duas.fb.add_cobranca(duas.fb.add_cliente("B", cnpj(32))["id"], 70.0)
    _sync(owner_engine, 1)
    _sync(owner_engine, duas.sb)
    c, h = login("adm_a", "admin")
    p = c.get("/api/asaas/painel").json()
    assert p["totais"]["vencida"]["valor_centavos"] == 50000 and p["totais"]["pendente"]["quantidade"] == 0
    assert [x["nome"] for x in p["maiores_vencidos"]] == ["A"]
    s = c.get("/api/asaas/status").json()
    assert s["cobrancas"] == 1 and s["empresas_vinculadas"] == 1
    cb, _ = login("adm_b", "admin", sindicato_id=duas.sb)
    assert cb.get("/api/asaas/painel").json()["totais"]["pendente"]["valor_centavos"] == 7000
    assert [e["pagamento_id"] for e in cb.get("/api/asaas/eventos").json()] == []


# ───────── webhook por conta ─────────
def _wh(client, wid, corpo, token):
    return client.post(f"/api/asaas/webhook/{wid}", json=corpo, headers={"asaas-access-token": token})


def test_webhook_so_vale_para_a_propria_conta(duas, owner_engine, client):
    ca = duas.fa.add_cliente("A", cnpj(41))
    cb = duas.fb.add_cliente("B", cnpj(42))
    _sync(owner_engine, 1)
    _sync(owner_engine, duas.sb)
    pa = duas.fa.add_cobranca(ca["id"], 10.0)
    ev = duas.fa.evento("PAYMENT_CREATED", pa["id"], eid="evt_igual")
    # token de B na URL de A, token de A na URL de B, ID inexistente e token vazio: todos a MESMA resposta genérica
    erradas = [_wh(client, duas.wa, ev, TB), _wh(client, duas.wb, ev, TA), _wh(client, "naoexiste" * 4, ev, TA), _wh(client, duas.wa, ev, "")]
    assert {r.status_code for r in erradas} == {404} and len({r.text for r in erradas}) == 1
    assert _n(owner_engine, "asaas_eventos", 1) == 0 and _n(owner_engine, "asaas_eventos", duas.sb) == 0
    assert _wh(client, duas.wa, ev, TA).status_code == 200
    assert _n(owner_engine, "asaas_cobrancas", 1) == 1 and _n(owner_engine, "asaas_cobrancas", duas.sb) == 0
    with owner_engine.connect() as db:
        assert db.execute(text("SELECT sindicato_id FROM asaas_eventos")).scalars().all() == [1]
    # o mesmo id de evento em outro sindicato é outro evento (a unicidade é por sindicato)
    pb = duas.fb.add_cobranca(cb["id"], 20.0)
    assert _wh(client, duas.wb, duas.fb.evento("PAYMENT_CREATED", pb["id"], eid="evt_igual"), TB).status_code == 200
    assert _n(owner_engine, "asaas_cobrancas", duas.sb) == 1 and _n(owner_engine, "asaas_eventos", duas.sb) == 1
    assert _wh(client, duas.wa, ev, TA).json().get("duplicado") is True  # repetido no MESMO sindicato é reconhecido


def test_evento_de_cliente_de_a_enviado_a_url_de_b_nao_entra_em_a(duas, owner_engine, client):
    ca = duas.fa.add_cliente("A", cnpj(51))
    _sync(owner_engine, 1)
    pa = duas.fa.add_cobranca(ca["id"], 10.0)
    r = _wh(client, duas.wb, duas.fa.evento("PAYMENT_CREATED", pa["id"]), TB)  # token certo de B, mas o cliente é de A
    assert r.status_code == 200 and r.json()["situacao"] == "erro"  # B não conhece esse cliente (e a API de B também não)
    assert _n(owner_engine, "asaas_cobrancas", 1) == 0 and _n(owner_engine, "asaas_cobrancas", duas.sb) == 0
    assert _n(owner_engine, "asaas_eventos", 1) == 0 and _n(owner_engine, "asaas_eventos", duas.sb) == 1


def test_rota_antiga_so_vale_para_o_primeiro_sindicato(duas, owner_engine, client):
    ca = duas.fa.add_cliente("A", cnpj(61))
    cb = duas.fb.add_cliente("B", cnpj(62))
    _sync(owner_engine, 1)
    _sync(owner_engine, duas.sb)
    pa, pb = duas.fa.add_cobranca(ca["id"]), duas.fb.add_cobranca(cb["id"])

    def antiga(ev, token):
        return client.post("/api/asaas/webhook", json=ev, headers={"asaas-access-token": token})
    assert antiga(duas.fb.evento("PAYMENT_CREATED", pb["id"]), TB).status_code == 401  # token de B não vale na rota antiga
    assert antiga(duas.fa.evento("PAYMENT_CREATED", pa["id"]), TA).status_code == 200
    assert _n(owner_engine, "asaas_cobrancas", 1) == 1 and _n(owner_engine, "asaas_cobrancas", duas.sb) == 0
    with owner_engine.begin() as db:  # sem conta ativa em A, "o primeiro" passa a ser o B
        db.execute(text("UPDATE asaas_contas SET ativa = 0 WHERE sindicato_id = 1"))
    assert antiga(duas.fa.evento("PAYMENT_UPDATED", pa["id"]), TA).status_code == 401
    assert antiga(duas.fb.evento("PAYMENT_CREATED", pb["id"]), TB).status_code == 200
    assert _wh(client, duas.wa, duas.fa.evento("PAYMENT_UPDATED", pa["id"]), TA).status_code == 404  # conta inativa: nem a URL própria


# ───────── laço automático ─────────
def test_laco_automatico_isola_falha_de_uma_conta(duas, owner_engine):
    duas.fa.add_cliente("A", cnpj(71))
    duas.fb.add_cliente("B", cnpj(72))
    gravar_conta  # noqa: B018 (ajuda: mantém o import usado)
    with owner_engine.begin() as db:  # a chave de B deixa de valer: simula revogação trocando o texto cifrado por outra chave desconhecida
        from app.modules.sindicatos import contas
        from app.security import crypto
        db.execute(text("UPDATE asaas_contas SET api_key_cifrada = :k WHERE sindicato_id = :s"),
                   {"k": crypto.cifrar("$aact_revogada_" + "r" * 20, contas.ctx_api_key(duas.sb)), "s": duas.sb})
    res = ConferenciaAutomatica().rodar_uma_vez(owner_engine, forcar=True)
    assert res == {1: "ok", duas.sb: "erro"}
    assert _n(owner_engine, "empresas", 1) == 1  # A sincronizou normalmente
    assert _n(owner_engine, "asaas_falhas", duas.sb) >= 1 and _n(owner_engine, "asaas_falhas", 1) == 0
    with owner_engine.connect() as db:
        erro = {r[0]: r[1] for r in db.execute(text("SELECT sindicato_id, ultimo_erro FROM asaas_contas"))}
    assert erro[1] is None and erro[duas.sb] and not any(s in erro[duas.sb] for s in SEGREDOS)


def test_laco_respeita_intervalo_por_conta_e_desligamento(duas, owner_engine):
    duas.fa.add_cliente("A", cnpj(81))
    duas.fb.add_cliente("B", cnpj(82))
    with owner_engine.begin() as db:
        db.execute(text("UPDATE asaas_contas SET sync_auto_minutos = 0 WHERE sindicato_id = :s"), {"s": duas.sb})
    a = ConferenciaAutomatica()
    assert a.rodar_uma_vez(owner_engine) == {1: "ok"}  # B desligada (0) não roda
    assert a.rodar_uma_vez(owner_engine) == {}  # A ainda dentro do intervalo
    assert a.intervalo_segundos(owner_engine) == 30 * 60
    with owner_engine.begin() as db:
        db.execute(text("UPDATE asaas_contas SET sync_auto_minutos = 10 WHERE sindicato_id = :s"), {"s": duas.sb})
    assert a.intervalo_segundos(owner_engine) == 10 * 60  # menor intervalo configurado
    assert a.rodar_uma_vez(owner_engine) == {duas.sb: "ok"}
    assert _n(owner_engine, "empresas", duas.sb) == 1 and _n(owner_engine, "empresas", 1) == 1


def test_laco_pula_sindicato_inativo(duas, owner_engine):
    with owner_engine.begin() as db:
        db.execute(text("UPDATE sindicatos SET ativo = 0 WHERE id = :s"), {"s": duas.sb})
    assert ConferenciaAutomatica().rodar_uma_vez(owner_engine, forcar=True) == {1: "ok"}


# ───────── cache de clientes ─────────
def test_cache_por_sindicato_valida_impressao_digital_e_decifra_so_ao_criar(duas, owner_engine, monkeypatch):
    from app.security import crypto
    chamadas = []
    original = crypto.decifrar
    monkeypatch.setattr(crypto, "decifrar", lambda v, ctx: (chamadas.append(ctx), original(v, ctx))[1])
    a1, a2, b1 = ac.get_asaas(1), ac.get_asaas(1), ac.get_asaas(duas.sb)
    assert a1 is a2 and a1 is not b1 and len(chamadas) == 2  # uma decifragem por cliente criado
    assert a1._chave == CHAVE_A and b1._chave == CHAVE_B
    gravar_conta  # noqa: B018
    with owner_engine.begin() as db:  # chave/ambiente mudou no banco: o cache é descartado
        from app.modules.sindicatos import contas
        db.execute(text("UPDATE asaas_contas SET api_key_cifrada = :k WHERE sindicato_id = 1"), {"k": crypto.cifrar(CHAVE_B, contas.ctx_api_key(1))})
    a3 = ac.get_asaas(1)
    assert a3 is not a1 and a3._chave == CHAVE_B and len(chamadas) == 3


def test_sem_conta_ativa_ou_com_segredo_errado(duas, owner_engine, monkeypatch):
    from app.config import get_settings
    with owner_engine.begin() as db:
        db.execute(text("UPDATE asaas_contas SET ativa = 0 WHERE sindicato_id = 1"))
    assert not ac.configurado(1) and ac.configurado(duas.sb)
    with pytest.raises(ac.AsaasNaoConfigurado):
        ac.get_asaas(1)
    monkeypatch.setattr(get_settings(), "app_secret_key", "outra-chave-mestra-bem-diferente-0000000")
    with pytest.raises(ac.AsaasNaoConfigurado):  # não decifra: erro claro, sem vazar nada
        ac.get_asaas(duas.sb)


def test_usar_injeta_para_um_sindicato_ou_para_todos(duas):
    fake = FakeAsaas().cliente()
    ac.usar(fake, duas.sb)
    assert ac.get_asaas(duas.sb) is fake and ac.get_asaas(1) is not fake
    ac.usar(None, duas.sb)
    assert ac.get_asaas(duas.sb) is not fake
    ac.usar(fake)
    assert ac.get_asaas(1) is fake and ac.get_asaas(duas.sb) is fake
    ac.usar(None)


# ───────── permissões e segredos ─────────
def test_admin_nao_ve_chave_nem_token_e_comum_nao_registra(duas, login, caplog):
    caplog.set_level(logging.DEBUG)
    c, h = login("adm_a", "admin")
    s = c.get("/api/asaas/status")
    assert s.status_code == 200 and s.json()["configurado"] is True and s.json()["ambiente"] == "sandbox"
    assert "key_final" not in s.text and CHAVE_A[-4:] not in s.text and s.json()["webhook_token_configurado"] is True
    assert c.get("/api/sindicatos").status_code == 403
    cv, hv = login("vera", "comum")
    assert cv.post("/api/asaas/webhook/registrar", headers=hv).status_code == 403
    assert cv.post("/api/asaas/sincronizar", headers=hv).status_code == 403
    assert cv.get("/api/asaas/status").status_code == 403


def test_segredos_nao_aparecem_em_resposta_log_nem_auditoria(duas, login, owner_engine, client, caplog, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "frontend_base_url", "https://crm.exemplo.com")
    caplog.set_level(logging.DEBUG)
    ca = duas.fa.add_cliente("A", cnpj(91))
    duas.fa.add_cobranca(ca["id"])
    corpos = []
    adm, ha = login("adm_a", "admin")
    corpos += [adm.post("/api/asaas/webhook/registrar", headers=ha).text]
    corpos += [adm.get(u).text for u in ("/api/asaas/status", "/api/asaas/falhas", "/api/asaas/eventos", "/api/asaas/painel", "/api/asaas/ignorados")]
    _sync(owner_engine, 1)
    eid = _empresa(owner_engine, 1, "E", cnpj(92))
    corpos += [adm.post(f"/api/asaas/empresas/{eid}/enviar", headers=ha).text, adm.get(f"/api/asaas/empresas/{eid}/financeiro").text]
    # token errado, chave inválida e conta quebrada: erros também não vazam
    corpos += [_wh(client, duas.wa, {"id": "x", "event": "PAYMENT_CREATED"}, CHAVE_A).text, _wh(client, "zzzz" * 8, {}, TA).text]
    root, hr = login("root", "superadmin")
    corpos += [root.get("/api/sindicatos").text]
    with owner_engine.connect() as db:
        audit = json.dumps([dict(r) for r in db.execute(text("SELECT * FROM audit_log")).mappings()], default=str)
        contas_linhas = json.dumps([dict(r) for r in db.execute(text("SELECT * FROM asaas_contas")).mappings()], default=str)
        falhas = json.dumps([dict(r) for r in db.execute(text("SELECT * FROM asaas_falhas")).mappings()], default=str)
    todo_token = [t for t in corpos] + [caplog.text, audit, falhas]
    for seg in SEGREDOS:
        assert all(seg not in t for t in todo_token), seg
        assert seg not in contas_linhas  # em repouso, só cifrado
    # webhook registrado: o token que foi para o Asaas também não está em lugar nenhum acessível
    assert duas.fa.webhooks and duas.fa.webhooks[0]["authToken"] not in "".join(todo_token + [contas_linhas])
