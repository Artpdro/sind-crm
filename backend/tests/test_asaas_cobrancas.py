"""Integração Asaas: cobranças (histórico, boleto, parcelado), webhook, idempotência."""
import time
import uuid
from datetime import date, timedelta

from sqlalchemy import text

from app.config import get_settings
from app.modules.asaas import service as svc
from tests.asaas_fake import cnpj, gravar_conta, segredo_app  # noqa: F401

FUTURO = (date.today() + timedelta(days=20)).isoformat()


def _setup(asaas, login, owner_engine, papel="admin"):
    """Empresa vinculada a um cliente do Asaas. Devolve (client, headers, empresa_id, cliente_asaas)."""
    c, h = login("chefe", role=papel) if papel else (None, None)
    cli = asaas.add_cliente("Padaria Teste LTDA", cnpj(50))
    with owner_engine.connect() as db:
        svc.sync_clientes(db, 1, asaas.cliente())
        eid = db.execute(text("SELECT id FROM empresas")).scalar_one()
    return c, h, eid, cli


def _nova(c, h, eid, **kw):
    corpo = {"chave": str(uuid.uuid4()), "valor": 150.5, "descricao": "Mensalidade dezembro", "vencimento": FUTURO, **kw}
    return c.post(f"/api/asaas/empresas/{eid}/cobrancas", json=corpo, headers=h), corpo


# ───────── sincronização de cobranças + histórico + indicadores ─────────
def test_sincroniza_cobrancas_historico_e_indicadores(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    a = asaas.add_cobranca(cli["id"], 100.0, "2030-01-10")
    b = asaas.add_cobranca(cli["id"], 200.0, "2020-01-10", status="OVERDUE")
    p = asaas.add_cobranca(cli["id"], 300.0, "2026-11-10")
    asaas.pagar(p["id"])
    asaas.add_cobranca(cli["id"], 50.0, "2026-10-10", status="REFUNDED")
    r = c.post(f"/api/asaas/empresas/{eid}/sincronizar", headers=h)
    assert r.status_code == 200 and r.json()["criadas"] == 4
    f = c.get(f"/api/asaas/empresas/{eid}/financeiro").json()
    assert f["vinculada"] and len(f["cobrancas"]) == 4
    assert f["resumo"]["pendente"] == {"valor_centavos": 10000, "quantidade": 1}
    assert f["resumo"]["vencida"] == {"valor_centavos": 20000, "quantidade": 1}
    assert f["resumo"]["paga"] == {"valor_centavos": 30000, "quantidade": 1}
    assert f["resumo"]["estornada"]["quantidade"] == 1
    por_id = {x["asaas_id"]: x for x in f["cobrancas"]}
    assert por_id[p["id"]]["data_pagamento"] == "2026-12-05" and por_id[a["id"]]["link_boleto"].startswith("https://sandbox.asaas.com/b/pdf/")
    assert [x["evento"] for x in f["historico"]].count("CRIADA") == 4
    asaas.pagar(a["id"])  # mudança no Asaas → próxima sincronização registra no histórico
    r2 = c.post(f"/api/asaas/empresas/{eid}/sincronizar", headers=h).json()
    assert r2["alteradas"] == 1 and r2["iguais"] == 3
    h2 = c.get(f"/api/asaas/empresas/{eid}/financeiro").json()["historico"][0]
    assert (h2["status_antes"], h2["status_depois"], h2["origem"]) == ("PENDING", "RECEIVED", "sincronizacao")


def test_cobranca_apagada_no_asaas_fica_cancelada_e_historico_e_mantido(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    a = asaas.add_cobranca(cli["id"])
    c.post(f"/api/asaas/empresas/{eid}/sincronizar", headers=h)
    a["deleted"] = True
    r = c.post(f"/api/asaas/empresas/{eid}/sincronizar", headers=h).json()
    assert r["marcadas_removidas"] == 1
    f = c.get(f"/api/asaas/empresas/{eid}/financeiro").json()
    assert f["cobrancas"][0]["grupo"] == "cancelada" and f["resumo"]["canceladas"] == 1 and f["resumo"]["pendente"]["quantidade"] == 0
    assert f["historico"][0]["evento"] == "REMOVIDA"


def test_sincronizacao_completa_percorre_todas_as_paginas_de_cobrancas(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    for _ in range(205):
        asaas.add_cobranca(cli["id"])
    outro = asaas.add_cliente("CPF Pessoa", "12345678909")
    asaas.add_cobranca(outro["id"])
    with owner_engine.connect() as db:
        r = svc.sync_cobrancas(db, 1, asaas.cliente())
        assert r["total_asaas"] == 206 and r["criadas"] == 205 and r["sem_cliente_local"] == 1


# ───────── gerar boleto ─────────
def test_gera_boleto_no_asaas_com_desconto_juros_e_multa(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    r, corpo = _nova(c, h, eid, desconto_valor=10, desconto_tipo="FIXED", desconto_dias=5, juros_percentual=1, multa_valor=2)
    assert r.status_code == 201, r.text
    cob = r.json()["cobranca"]
    assert cob["status"] == "PENDING" and cob["valor_centavos"] == 15050 and cob["link_boleto"] and cob["editavel"]
    enviado = [d for m, u, d in asaas.chamadas if m == "POST" and u.endswith("/payments")][0]
    assert enviado["customer"] == cli["id"] and enviado["billingType"] == "BOLETO" and enviado["value"] == 150.5
    assert enviado["discount"] == {"value": 10, "dueDateLimitDays": 5, "type": "FIXED"}
    assert enviado["interest"] == {"value": 1} and enviado["fine"] == {"value": 2, "type": "PERCENTAGE"}
    assert enviado["externalReference"] == "tm-" + corpo["chave"]
    assert len(asaas.cobrancas) == 1  # criada DE VERDADE no (simulado) Asaas


def test_mesma_chave_nao_gera_segunda_cobranca(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    r, corpo = _nova(c, h, eid)
    r2 = c.post(f"/api/asaas/empresas/{eid}/cobrancas", json=corpo, headers=h)
    assert r.status_code == 201 and r2.status_code == 200 and r2.json()["repetida"] is True
    assert len(asaas.cobrancas) == 1 and asaas.chamou("POST", "/payments") == 1


def test_timeout_na_criacao_confere_no_asaas_e_nao_duplica(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    asaas.perder_resposta_ao_criar = True  # o Asaas criou, mas a resposta se perdeu
    r, corpo = _nova(c, h, eid)
    assert r.status_code == 201 and len(asaas.cobrancas) == 1  # adotou a cobrança que já existia
    r2 = c.post(f"/api/asaas/empresas/{eid}/cobrancas", json=corpo, headers=h)
    assert r2.json()["repetida"] is True and len(asaas.cobrancas) == 1


def test_falha_real_na_criacao_permite_tentar_de_novo_com_a_mesma_chave(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    asaas.falhas = ["timeout"]  # 1ª chamada falha e nada foi criado
    r, corpo = _nova(c, h, eid)
    assert r.status_code == 502 and len(asaas.cobrancas) == 0
    asaas.falhas = []
    r2 = c.post(f"/api/asaas/empresas/{eid}/cobrancas", json=corpo, headers=h)
    assert r2.status_code == 201 and len(asaas.cobrancas) == 1


def test_validacoes_antes_de_chamar_o_asaas(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    ontem = (date.today() - timedelta(days=1)).isoformat()
    base = {"chave": str(uuid.uuid4()), "valor": 10, "descricao": "x", "vencimento": FUTURO}
    for ruim in ({"valor": 0}, {"valor": -5}, {"valor": 99999999}, {"descricao": "  "}, {"vencimento": ontem}, {"vencimento": "31/12/2030"},
                 {"chave": "curta"}, {"desconto_valor": 20, "desconto_tipo": "FIXED"}, {"desconto_valor": 100, "desconto_tipo": "PERCENTAGE"},
                 {"juros_percentual": 500}, {"parcelas": 1}, {"parcelas": 99}):
        r = c.post(f"/api/asaas/empresas/{eid}/cobrancas", json={**base, **ruim}, headers=h)
        assert r.status_code == 422, ruim
    assert asaas.chamou("POST", "/payments") == 0


def test_empresa_nao_vinculada_nao_gera_boleto(asaas, login, owner_engine):
    c, h = login("chefe", role="admin")
    with owner_engine.begin() as db:
        eid = db.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj) VALUES (1, 'Solta', :c) RETURNING id"), {"c": cnpj(60)}).scalar_one()
    r, _ = _nova(c, h, eid)
    assert r.status_code == 409 and "Enviar ao Asaas" in r.json()["detail"] and not asaas.cobrancas


def test_erro_do_asaas_volta_com_a_mensagem_dele(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    asaas.clientes.pop(cli["id"])  # cliente sumiu no Asaas
    r, _ = _nova(c, h, eid)
    assert r.status_code == 422 and "Cliente inválido" in r.json()["detail"]
    with owner_engine.connect() as cn:
        assert cn.execute(text("SELECT situacao FROM asaas_criacoes")).scalar_one() == "falhou"


def test_parcelado_gera_parcelas_e_carne(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    r, _ = _nova(c, h, eid, valor=300, parcelas=3, valor_e_total=True)
    assert r.status_code == 201 and r.json()["parcelas_criadas"] == 3
    f = c.get(f"/api/asaas/empresas/{eid}/financeiro").json()
    assert len(f["cobrancas"]) == 3 and sorted(x["valor_centavos"] for x in f["cobrancas"]) == [10000] * 3
    assert sorted(x["numero_parcela"] for x in f["cobrancas"]) == [1, 2, 3]
    assert f["parcelamentos"][0]["parcelas"] == 3 and f["parcelamentos"][0]["geradas"] == 3
    iid = f["parcelamentos"][0]["asaas_id"]
    pdf = c.get(f"/api/asaas/empresas/{eid}/parcelamentos/{iid}/carne.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]
    assert c.get(f"/api/asaas/empresas/{eid}/parcelamentos/ins_inexistente/carne.pdf").status_code == 404


def test_parcelado_valor_da_parcela(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    r, _ = _nova(c, h, eid, valor=80, parcelas=2)
    assert r.status_code == 201
    enviado = [d for m, u, d in asaas.chamadas if m == "POST" and u.endswith("/payments")][0]
    assert enviado["installmentCount"] == 2 and enviado["installmentValue"] == 80 and "value" not in enviado


# ───────── boleto: PDF, linha digitável ─────────
def test_pdf_linha_digitavel_e_codigo_de_barras(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    pid = _nova(c, h, eid)[0].json()["cobranca"]["asaas_id"]
    pdf = c.get(f"/api/asaas/empresas/{eid}/cobrancas/{pid}/boleto.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["content-disposition"].startswith("inline")
    assert c.get(f"/api/asaas/empresas/{eid}/cobrancas/{pid}/boleto.pdf?baixar=1").headers["content-disposition"].startswith("attachment")
    ld = c.get(f"/api/asaas/empresas/{eid}/cobrancas/{pid}/linha-digitavel").json()
    assert ld["linha_digitavel"].startswith("00190") and len(ld["codigo_barras"]) == 44
    outra = c.post("/api/empresas", json={"nome": "Outra"}, headers=h).json()["id"]
    assert c.get(f"/api/asaas/empresas/{outra}/cobrancas/{pid}/linha-digitavel").status_code == 404  # cobrança de outra empresa


def test_link_malicioso_no_payload_nao_e_guardado(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    asaas.add_cobranca(cli["id"], bankSlipUrl="javascript:alert(1)", invoiceUrl="https://evil.com/i/1")
    c.post(f"/api/asaas/empresas/{eid}/sincronizar", headers=h)
    cob = c.get(f"/api/asaas/empresas/{eid}/financeiro").json()["cobrancas"][0]
    assert cob["link_boleto"] is None and cob["link_fatura"] is None
    assert c.get(f"/api/asaas/empresas/{eid}/cobrancas/{cob['asaas_id']}/boleto.pdf").status_code == 404


# ───────── editar / cancelar / restaurar / atualizar ─────────
def test_editar_cancelar_e_restaurar(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    pid = _nova(c, h, eid)[0].json()["cobranca"]["asaas_id"]
    novo_venc = (date.today() + timedelta(days=40)).isoformat()
    r = c.patch(f"/api/asaas/empresas/{eid}/cobrancas/{pid}", json={"valor": 200, "vencimento": novo_venc, "descricao": "Ajustada"}, headers=h)
    assert r.status_code == 200 and r.json()["valor_centavos"] == 20000 and r.json()["vencimento"] == novo_venc
    assert asaas.cobrancas[pid]["value"] == 200
    r = c.delete(f"/api/asaas/empresas/{eid}/cobrancas/{pid}", headers=h)
    assert r.status_code == 200 and r.json()["grupo"] == "cancelada" and asaas.cobrancas[pid]["deleted"] is True
    assert c.delete(f"/api/asaas/empresas/{eid}/cobrancas/{pid}", headers=h).status_code == 409
    assert c.patch(f"/api/asaas/empresas/{eid}/cobrancas/{pid}", json={"valor": 5}, headers=h).status_code == 409
    r = c.post(f"/api/asaas/empresas/{eid}/cobrancas/{pid}/restaurar", headers=h)
    assert r.status_code == 200 and r.json()["grupo"] == "pendente"
    eventos = [x["evento"] for x in c.get(f"/api/asaas/empresas/{eid}/financeiro").json()["historico"]]
    assert eventos[:3] == ["RESTAURADA", "REMOVIDA", "EDITADA"] and eventos[-1] == "CRIADA"


def test_regras_do_asaas_sao_respeitadas_cobranca_paga(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    pid = _nova(c, h, eid)[0].json()["cobranca"]["asaas_id"]
    asaas.pagar(pid)
    c.post(f"/api/asaas/empresas/{eid}/cobrancas/{pid}/atualizar", headers=h)
    assert c.patch(f"/api/asaas/empresas/{eid}/cobrancas/{pid}", json={"valor": 5}, headers=h).status_code == 409  # paga: não edita
    r = c.delete(f"/api/asaas/empresas/{eid}/cobrancas/{pid}", headers=h)
    assert r.status_code == 422 and "já paga" in r.json()["detail"]
    assert c.get(f"/api/asaas/empresas/{eid}/financeiro").json()["cobrancas"][0]["grupo"] == "paga"  # nada mudou localmente


def test_atualizar_status_consulta_o_asaas(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    pid = _nova(c, h, eid)[0].json()["cobranca"]["asaas_id"]
    asaas.pagar(pid)
    r = c.post(f"/api/asaas/empresas/{eid}/cobrancas/{pid}/atualizar", headers=h)
    assert r.json()["status"] == "RECEIVED" and r.json()["data_pagamento"] == "2026-12-05"


def test_permissoes_de_cobranca(asaas, login, owner_engine, client):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    pid = _nova(c, h, eid)[0].json()["cobranca"]["asaas_id"]
    c2, h2 = login("vera", role="comum")
    assert _nova(c2, h2, eid)[0].status_code == 403
    assert c2.get(f"/api/asaas/empresas/{eid}/cobrancas/{pid}/linha-digitavel").status_code == 200
    c3, h3 = login("ana", role="comum")
    assert _nova(c3, h3, eid)[0].status_code == 403  # usuário comum não gera boleto
    assert c3.delete(f"/api/asaas/empresas/{eid}/cobrancas/{pid}", headers=h3).status_code == 403  # só admin cancela
    sem_csrf = {k: v for k, v in h3.items() if k != "X-CSRF-Token"}
    assert c3.post(f"/api/asaas/empresas/{eid}/cobrancas/{pid}/atualizar", headers=sem_csrf).status_code == 403


def test_auditoria_das_operacoes_financeiras(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    pid = _nova(c, h, eid)[0].json()["cobranca"]["asaas_id"]
    c.delete(f"/api/asaas/empresas/{eid}/cobrancas/{pid}", headers=h)
    with owner_engine.connect() as db:
        acoes = db.execute(text("SELECT action FROM audit_log WHERE action LIKE 'asaas_%' ORDER BY id")).scalars().all()
    assert acoes == ["asaas_cobranca_criada", "asaas_cobranca_cancelada"]


# ───────── webhook ─────────
TOKEN = "t" * 40


def _wh(c, corpo, token=TOKEN):
    return c.post("/api/asaas/webhook", json=corpo, headers={"asaas-access-token": token} if token is not None else {})


def test_webhook_exige_token_correto(asaas, login, owner_engine, monkeypatch, client):
    gravar_conta(owner_engine, 1, token=TOKEN)
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    p = asaas.add_cobranca(cli["id"])
    ev = asaas.evento("PAYMENT_CREATED", p["id"])
    assert _wh(client, ev, "errado").status_code == 401
    assert _wh(client, ev, None).status_code == 401
    assert _wh(client, ev, TOKEN[:-1]).status_code == 401
    with owner_engine.connect() as cn:
        assert cn.execute(text("SELECT count(*) FROM asaas_eventos")).scalar_one() == 0
    assert _wh(client, ev).status_code == 200


def test_webhook_sem_token_configurado_e_recusado(asaas, client, owner_engine):
    corpo = {"id": "e1", "event": "PAYMENT_CREATED"}
    assert client.post("/api/asaas/webhook", json=corpo, headers={"asaas-access-token": ""}).status_code == 503  # nenhuma conta
    gravar_conta(owner_engine, 1)  # conta sem token de webhook
    assert client.post("/api/asaas/webhook", json=corpo, headers={"asaas-access-token": ""}).status_code == 503


def test_webhook_atualiza_cobranca_e_historico(asaas, login, owner_engine, monkeypatch, client):
    gravar_conta(owner_engine, 1, token=TOKEN)
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    p = asaas.add_cobranca(cli["id"], 100.0)
    assert _wh(client, asaas.evento("PAYMENT_CREATED", p["id"])).json()["situacao"] == "processado"
    asaas.pagar(p["id"])
    assert _wh(client, asaas.evento("PAYMENT_RECEIVED", p["id"])).status_code == 200
    f = c.get(f"/api/asaas/empresas/{eid}/financeiro").json()
    assert f["cobrancas"][0]["status"] == "RECEIVED" and f["resumo"]["paga"]["valor_centavos"] == 10000
    assert [x["evento"] for x in f["historico"]][:2] == ["PAYMENT_RECEIVED", "PAYMENT_CREATED"]
    assert f["historico"][0]["origem"] == "webhook" and f["historico"][0]["status_antes"] == "PENDING"


def test_evento_repetido_nao_e_processado_duas_vezes(asaas, login, owner_engine, monkeypatch, client):
    gravar_conta(owner_engine, 1, token=TOKEN)
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    p = asaas.add_cobranca(cli["id"])
    ev = asaas.evento("PAYMENT_CREATED", p["id"], "evt_fixo_1")
    assert _wh(client, ev).json().get("duplicado") is None
    r = _wh(client, ev)
    assert r.status_code == 200 and r.json()["duplicado"] is True
    with owner_engine.connect() as db:
        assert db.execute(text("SELECT count(*) FROM asaas_eventos")).scalar_one() == 1
        assert db.execute(text("SELECT count(*) FROM asaas_cobranca_historico")).scalar_one() == 1


def test_todos_os_eventos_de_pagamento(asaas, login, owner_engine, monkeypatch, client):
    gravar_conta(owner_engine, 1, token=TOKEN)
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    p = asaas.add_cobranca(cli["id"], 100.0)
    pid = p["id"]

    def estado():
        return c.get(f"/api/asaas/empresas/{eid}/financeiro").json()["cobrancas"][0]

    _wh(client, asaas.evento("PAYMENT_CREATED", pid))
    p["status"] = "CONFIRMED"
    _wh(client, asaas.evento("PAYMENT_CONFIRMED", pid))
    assert estado()["status"] == "CONFIRMED"
    p.update(status="OVERDUE")
    _wh(client, asaas.evento("PAYMENT_OVERDUE", pid))
    assert estado()["grupo"] == "vencida"
    p["value"] = 120.0
    _wh(client, asaas.evento("PAYMENT_UPDATED", pid))
    assert estado()["valor_centavos"] == 12000
    _wh(client, asaas.evento("PAYMENT_DELETED", pid))
    assert estado()["grupo"] == "cancelada"
    _wh(client, asaas.evento("PAYMENT_RESTORED", pid))
    assert estado()["grupo"] == "vencida"
    p["status"] = "REFUNDED"
    _wh(client, asaas.evento("PAYMENT_REFUNDED", pid))
    assert estado()["grupo"] == "estornada"
    p.update(status="RECEIVED", value=100.0)
    _wh(client, asaas.evento("PAYMENT_PARTIALLY_REFUNDED", pid))
    assert estado()["status"] == "RECEIVED"
    with owner_engine.connect() as db:
        assert db.execute(text("SELECT count(*) FROM asaas_eventos WHERE situacao = 'processado'")).scalar_one() == 8


def test_evento_de_cliente_desconhecido_importa_o_cliente_pela_api(asaas, login, owner_engine, monkeypatch, client):
    gravar_conta(owner_engine, 1, token=TOKEN)
    login("chefe", role="admin")
    novo = asaas.add_cliente("Criado Fora", cnpj(70))
    p = asaas.add_cobranca(novo["id"], 77.0)
    assert _wh(client, asaas.evento("PAYMENT_CREATED", p["id"])).json()["situacao"] == "processado"
    with owner_engine.connect() as db:
        assert db.execute(text("SELECT nome FROM empresas WHERE cnpj = :c"), {"c": cnpj(70)}).scalar_one() == "Criado Fora"
        assert db.execute(text("SELECT valor_centavos FROM asaas_cobrancas")).scalar_one() == 7700


def test_evento_de_cliente_cpf_e_ignorado_sem_erro(asaas, login, owner_engine, monkeypatch, client):
    gravar_conta(owner_engine, 1, token=TOKEN)
    pessoa = asaas.add_cliente("Pessoa", "12345678909")
    p = asaas.add_cobranca(pessoa["id"])
    assert _wh(client, asaas.evento("PAYMENT_CREATED", p["id"])).json()["situacao"] == "ignorado"
    with owner_engine.connect() as cn:
        assert cn.execute(text("SELECT count(*) FROM asaas_cobrancas")).scalar_one() == 0


def test_evento_que_falha_fica_salvo_e_e_reprocessado(asaas, login, owner_engine, monkeypatch, client):
    gravar_conta(owner_engine, 1, token=TOKEN)
    login("chefe", role="admin")
    novo = asaas.add_cliente("Criado Fora", cnpj(71))
    p = asaas.add_cobranca(novo["id"])
    asaas.falhas = ["timeout"] * 3  # API fora do ar na hora do evento
    r = _wh(client, asaas.evento("PAYMENT_CREATED", p["id"], "evt_x"))
    assert r.status_code == 200 and r.json()["situacao"] == "erro"  # o Asaas recebe 200: a fila dele não pausa
    with owner_engine.connect() as db:
        assert db.execute(text("SELECT situacao, tentativas FROM asaas_eventos")).one() == ("erro", 1)
        assert svc.reprocessar_eventos_com_erro(db, 1, asaas.cliente()) == 1
        assert db.execute(text("SELECT situacao FROM asaas_eventos")).scalar_one() == "processado"
        assert db.execute(text("SELECT count(*) FROM asaas_cobrancas")).scalar_one() == 1


def test_evento_invalido_e_tipo_desconhecido(asaas, monkeypatch, client, owner_engine):
    gravar_conta(owner_engine, 1, token=TOKEN)
    assert _wh(client, {"sem": "id"}).status_code == 400
    assert client.post("/api/asaas/webhook", content=b"nao e json", headers={"asaas-access-token": TOKEN}).status_code == 400
    assert client.post("/api/asaas/webhook", content=b"[1,2]", headers={"asaas-access-token": TOKEN}).status_code == 400
    r = _wh(client, {"id": "evt_t", "event": "TRANSFER_DONE", "transfer": {"id": "t1"}})
    assert r.status_code == 200 and r.json()["situacao"] == "ignorado"


# ───────── webhook: registro no Asaas ─────────
def test_registrar_webhook_exige_configuracao_e_cria_depois_atualiza(asaas, login, owner_engine, monkeypatch):
    from app.config import get_settings
    from app.modules.sindicatos import contas
    from app.security import crypto
    c, h = login("chefe", role="admin")
    assert c.post("/api/asaas/webhook/registrar", headers=h).status_code == 404  # o sindicato ainda não tem conta
    wid = gravar_conta(owner_engine, 1)
    assert c.post("/api/asaas/webhook/registrar", headers=h).status_code == 422  # sem e-mail de contato
    with owner_engine.begin() as db:
        db.execute(text("UPDATE asaas_contas SET webhook_email = 'fin@exemplo.com' WHERE sindicato_id = 1"))
    assert c.post("/api/asaas/webhook/registrar", headers=h).status_code == 422  # FRONTEND_BASE_URL de teste não é https
    monkeypatch.setattr(get_settings(), "frontend_base_url", "https://crm.exemplo.com")
    r = c.post("/api/asaas/webhook/registrar", headers=h)
    assert r.status_code == 200 and r.json()["atualizado"] is False
    w = asaas.webhooks[0]
    assert w["sendType"] == "SEQUENTIALLY" and "PAYMENT_RECEIVED" in w["events"] and w["url"] == f"https://crm.exemplo.com/api/asaas/webhook/{wid}"
    with owner_engine.connect() as db:
        guardado = crypto.decifrar(db.execute(text("SELECT webhook_token_cifrado FROM asaas_contas WHERE sindicato_id = 1")).scalar_one(), contas.ctx_webhook_token(1))
    assert w["authToken"] == guardado and len(guardado) >= 32
    r2 = c.post("/api/asaas/webhook/registrar", headers=h)
    assert r2.json()["atualizado"] is True and len(asaas.webhooks) == 1
    assert w["authToken"] != guardado  # cada registro gira o token
    assert guardado not in r.text and w["authToken"] not in r2.text


def test_conferencia_automatica_atualiza_sem_webhook(asaas, login, owner_engine):
    """Sem webhook alcançável, a conferência periódica baixa clientes e cobranças e reprocessa eventos com erro."""
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    p = asaas.add_cobranca(cli["id"])
    novo = asaas.add_cliente("Cliente Novo", cnpj(80))
    asaas.add_cobranca(novo["id"])
    rid = svc.executar_sincronizacao(owner_engine, 1, asaas.cliente(), "completa", "automatica")
    with owner_engine.connect() as db:
        s = db.execute(text("SELECT situacao, origem, resumo FROM asaas_sincronizacoes WHERE id = :i"), {"i": rid}).one()
        assert s[0] == "ok" and s[1] == "automatica"
        assert db.execute(text("SELECT count(*) FROM asaas_cobrancas")).scalar_one() == 2
        assert db.execute(text("SELECT count(*) FROM empresas")).scalar_one() == 2
    asaas.pagar(p["id"])
    svc.executar_sincronizacao(owner_engine, 1, asaas.cliente(), "completa", "automatica")
    assert c.get(f"/api/asaas/empresas/{eid}/financeiro").json()["cobrancas"][0]["status"] == "RECEIVED"


def test_so_uma_sincronizacao_por_vez(asaas, owner_engine):
    assert svc._trava(1).acquire(blocking=False)
    try:
        assert svc.executar_sincronizacao(owner_engine, 1, asaas.cliente()) is None
    finally:
        svc._trava(1).release()


def test_falha_na_api_no_meio_da_sincronizacao_vira_parcial_ou_erro(asaas, owner_engine):
    asaas.add_cliente("A", cnpj(90))
    asaas.falhas = [401]
    rid = svc.executar_sincronizacao(owner_engine, 1, asaas.cliente())
    with owner_engine.connect() as db:
        s = db.execute(text("SELECT situacao, erro FROM asaas_sincronizacoes WHERE id = :i"), {"i": rid}).one()
        assert s[0] == "erro" and s[1]
        assert db.execute(text("SELECT count(*) FROM asaas_falhas")).scalar_one() == 1


def test_painel_geral_para_a_tela_inicial(asaas, login, owner_engine):
    c, h, eid, cli = _setup(asaas, login, owner_engine)
    asaas.add_cobranca(cli["id"], 100.0)
    asaas.add_cobranca(cli["id"], 250.0, "2020-01-01", status="OVERDUE")
    asaas.pagar(asaas.add_cobranca(cli["id"], 40.0)["id"])
    c.post(f"/api/asaas/empresas/{eid}/sincronizar", headers=h)
    p = c.get("/api/asaas/painel").json()
    assert p["totais"]["pendente"] == {"valor_centavos": 10000, "quantidade": 1}
    assert p["totais"]["vencida"]["valor_centavos"] == 25000 and p["totais"]["paga"]["valor_centavos"] == 4000
    assert p["maiores_vencidos"][0]["id"] == eid and p["maiores_vencidos"][0]["valor_centavos"] == 25000
    c2, _ = login("vera", role="comum")
    assert c2.get("/api/asaas/painel").status_code == 200
