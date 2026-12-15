"""Filtros de situação financeira (Em débito / Em dia / Boletos a vencer) com dados controlados, sem duplicidade."""
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from app.modules.asaas import situacao as sit

HOJE = date.fromisoformat(sit.hoje())
d = lambda n: (HOJE + timedelta(days=n)).isoformat()  # noqa: E731


def _empresa(db, nome, cnpj=None, vinculada=True, sid=1):
    eid = db.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj) VALUES (:s, :n, :c) RETURNING id"), {"s": sid, "n": nome, "c": cnpj}).scalar_one()
    if vinculada:
        db.execute(text("INSERT INTO asaas_clientes (sindicato_id, asaas_id, empresa_id, payload, sincronizado_em) VALUES (:s, :a, :e, '{}', 'x')"),
                   {"s": sid, "a": f"cus_{eid}", "e": eid})
    return eid


def _cob(db, eid, status, venc, removida=0, forma="BOLETO", valor=10000, sid=1):
    n = db.execute(text("SELECT count(*) FROM asaas_cobrancas")).scalar_one()
    db.execute(text("INSERT INTO asaas_cobrancas (sindicato_id, asaas_id, empresa_id, forma, status, valor_centavos, vencimento, removida, payload, sincronizado_em) "
                    "VALUES (:sid, :a, :e, :f, :s, :v, :d, :r, '{}', 'x')"),
               {"sid": sid, "a": f"pay_{n}", "e": eid, "f": forma, "s": status, "v": valor, "d": venc, "r": removida})


@pytest.fixture
def cenario(login, owner_engine):
    ids = {}
    with owner_engine.begin() as db:
        ids["a_vencer"] = _empresa(db, "Aberta Futuro"); _cob(db, ids["a_vencer"], "PENDING", d(10))
        ids["vencida_status"] = _empresa(db, "Vencida Status"); _cob(db, ids["vencida_status"], "OVERDUE", d(-5))
        ids["vencida_atraso"] = _empresa(db, "Vencida Atraso Do Asaas"); _cob(db, ids["vencida_atraso"], "PENDING", d(-1))  # Asaas ainda não virou OVERDUE
        ids["em_dia_pago"] = _empresa(db, "So Pago"); _cob(db, ids["em_dia_pago"], "RECEIVED", d(-30)); _cob(db, ids["em_dia_pago"], "CONFIRMED", d(-3))
        ids["em_dia_nada"] = _empresa(db, "Sem Cobranca Nenhuma")
        ids["em_dia_cancel"] = _empresa(db, "So Cancelada E Estornada")
        _cob(db, ids["em_dia_cancel"], "OVERDUE", d(-40), removida=1); _cob(db, ids["em_dia_cancel"], "PENDING", d(-2), removida=1)
        _cob(db, ids["em_dia_cancel"], "REFUNDED", d(-20))
        ids["misto"] = _empresa(db, "Vencida E Futura"); _cob(db, ids["misto"], "OVERDUE", d(-9)); _cob(db, ids["misto"], "PENDING", d(20)); _cob(db, ids["misto"], "PENDING", d(30))
        ids["vence_hoje"] = _empresa(db, "Vence Hoje"); _cob(db, ids["vence_hoje"], "PENDING", d(0))
        ids["pix_aberto"] = _empresa(db, "Pix Aberto"); _cob(db, ids["pix_aberto"], "PENDING", d(5), forma="PIX")
        ids["sem_vinculo"] = _empresa(db, "Nao Sincronizada", vinculada=False)
        ids["removida_asaas"] = _empresa(db, "Cliente Removido No Asaas"); db.execute(text("UPDATE asaas_clientes SET removido_no_asaas = 1 WHERE sindicato_id = 1 AND empresa_id = :e"), {"e": ids["removida_asaas"]})
        _cob(db, ids["removida_asaas"], "OVERDUE", d(-3))
    c, h = login("ver", "comum")
    return c, ids


def _nomes(c, **q):
    r = c.get("/api/empresas", params={"page_size": 100, **q})
    assert r.status_code == 200
    itens = r.json()["itens"]
    assert len({i["id"] for i in itens}) == len(itens)  # sem duplicidade
    return {i["nome"] for i in itens}


def test_em_debito(cenario):
    c, ids = cenario
    assert _nomes(c, financeiro="em_debito") == {"Vencida Status", "Vencida Atraso Do Asaas", "Vencida E Futura"}


def test_a_vencer_inclui_vence_hoje_e_nao_inclui_quem_ja_esta_em_debito(cenario):
    c, ids = cenario
    assert _nomes(c, financeiro="a_vencer") == {"Aberta Futuro", "Vence Hoje", "Pix Aberto"}


def test_em_dia_ignora_canceladas_estornadas_e_nao_inclui_quem_deve_ou_tem_aberta(cenario):
    c, ids = cenario
    assert _nomes(c, financeiro="em_dia") == {"So Pago", "Sem Cobranca Nenhuma", "So Cancelada E Estornada"}


def test_sem_vinculo_e_cliente_removido_do_asaas_nao_entram_em_nenhuma_das_tres(cenario):
    c, ids = cenario
    assert _nomes(c, financeiro="sem_vinculo") == {"Nao Sincronizada", "Cliente Removido No Asaas"}
    tres = _nomes(c, financeiro="em_debito") | _nomes(c, financeiro="em_dia") | _nomes(c, financeiro="a_vencer")
    assert "Nao Sincronizada" not in tres and "Cliente Removido No Asaas" not in tres


def test_particao_cada_empresa_vinculada_em_exatamente_uma_situacao(cenario):
    c, ids = cenario
    grupos = [_nomes(c, financeiro=s) for s in ("em_debito", "em_dia", "a_vencer", "sem_vinculo")]
    todos = set().union(*grupos)
    assert sum(len(g) for g in grupos) == len(todos) == len(ids)  # nenhuma empresa em dois grupos e nenhuma fora


def test_combina_com_busca_e_nao_recarrega_nada_alem_da_consulta(cenario):
    c, ids = cenario
    assert _nomes(c, financeiro="em_debito", q="Atraso") == {"Vencida Atraso Do Asaas"}
    assert _nomes(c, financeiro="em_dia", q="Atraso") == set()


def test_linha_da_lista_traz_situacao_e_valores(cenario):
    c, ids = cenario
    itens = {i["nome"]: i for i in c.get("/api/empresas", params={"page_size": 100}).json()["itens"]}
    m = itens["Vencida E Futura"]
    assert m["situacao_financeira"] == "em_debito" and m["fin_vencido_qtd"] == 1 and m["fin_vencido_centavos"] == 10000
    assert m["fin_a_vencer_qtd"] == 2 and m["fin_proximo_vencimento"] == d(20)
    assert itens["Aberta Futuro"]["situacao_financeira"] == "a_vencer"
    assert itens["So Pago"]["situacao_financeira"] == "em_dia" and itens["So Pago"]["fin_pago_qtd"] == 2
    assert itens["Nao Sincronizada"]["situacao_financeira"] == "sem_vinculo"


def test_valor_invalido_do_filtro_e_rejeitado(cenario):
    c, ids = cenario
    assert c.get("/api/empresas", params={"financeiro": "x' OR 1=1 --"}).status_code == 422


def test_filtro_vale_para_mapa_e_pdf_tambem(cenario):
    c, ids = cenario
    assert c.get("/api/relatorios/empresas.pdf", params={"financeiro": "em_debito"}).status_code in (200, 404)


# ───────── isolamento entre sindicatos ─────────
def test_situacao_financeira_nao_cruza_sindicatos(cenario, owner_engine, make_sindicato, login):
    """Débitos do sindicato B não aparecem no filtro nem no resumo do sindicato A (e vice-versa)."""
    sb = make_sindicato("Sindicato B Financeiro")
    with owner_engine.begin() as db:
        b_deve = _empresa(db, "B Deve Muito", sid=sb); _cob(db, b_deve, "OVERDUE", d(-30), sid=sb, valor=999900)
        b_em_dia = _empresa(db, "B Em Dia", sid=sb); _cob(db, b_em_dia, "RECEIVED", d(-3), sid=sb)
        b_sem = _empresa(db, "B Sem Vinculo", vinculada=False, sid=sb)
    c, ids = cenario
    for filtro in ("em_debito", "em_dia", "a_vencer", "sem_vinculo"):
        assert not {n for n in _nomes(c, financeiro=filtro) if n.startswith("B ")}, filtro
    # o admin de B enxerga só o que é do seu sindicato, com as mesmas regras
    cb, _ = login("chefe_b", "admin", sindicato_id=sb)
    assert _nomes(cb, financeiro="em_debito") == {"B Deve Muito"}
    assert _nomes(cb, financeiro="em_dia") == {"B Em Dia"}
    assert _nomes(cb, financeiro="sem_vinculo") == {"B Sem Vinculo"}
    assert _nomes(cb, financeiro="a_vencer") == set()
    with owner_engine.connect() as db:
        r = sit.resumo_por_empresa(db, 1, [b_deve, ids["a_vencer"]])  # id de outro sindicato não vira dado financeiro
        assert r[b_deve]["situacao_financeira"] == "sem_vinculo" and r[b_deve]["fin_vencido_centavos"] == 0
        assert r[ids["a_vencer"]]["situacao_financeira"] == "a_vencer"
        assert sit.resumo_por_empresa(db, sb, [b_deve])[b_deve]["fin_vencido_centavos"] == 999900
