"""Relatório de Débitos da empresa: cálculos, classificação, filtros, ordem, exportações (PDF/Excel), permissões e isolamento."""
import io
from datetime import date, timedelta

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from app.modules.asaas import debitos
from app.modules.asaas.situacao import hoje

H = date.fromisoformat(hoje())


def d(dias: int) -> str:
    return (H + timedelta(days=dias)).isoformat()


def _cob(c, sid, eid, aid, status, valor, venc, pago=None, removida=0, desc=None, parcela=None):
    c.execute(text("INSERT INTO asaas_cobrancas (sindicato_id, asaas_id, empresa_id, forma, status, valor_centavos, vencimento, data_pagamento, removida, descricao, "
                   "numero_parcela, payload, sincronizado_em) VALUES (:s,:a,:e,'BOLETO',:st,:v,:ve,:p,:r,:d,:n,'{}','x')"),
              {"s": sid, "a": aid, "e": eid, "st": status, "v": valor, "ve": venc, "p": pago, "r": removida, "d": desc, "n": parcela})


@pytest.fixture
def mundo(owner_engine, make_sindicato):
    sb = make_sindicato("Sindicato B")
    with owner_engine.begin() as c:
        e = c.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj) VALUES (1,'Empresa Alfa','11222333000181') RETURNING id")).scalar_one()
        outra = c.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj) VALUES (1,'Empresa Beta','22333444000172') RETURNING id")).scalar_one()
        eb = c.execute(text("INSERT INTO empresas (sindicato_id, nome, cnpj) VALUES (:s,'Empresa Gama','33444555000163') RETURNING id"), {"s": sb}).scalar_one()
        _cob(c, 1, e, "pg1", "RECEIVED", 10000, d(-60), pago=d(-58), desc="Contribuição jan", parcela=1)          # paga
        _cob(c, 1, e, "pg2", "CONFIRMED", 5000, d(-30), pago=d(-29), desc="Contribuição fev")                      # paga
        _cob(c, 1, e, "vc1", "OVERDUE", 20000, d(-20), desc="Contribuição mar")                                    # vencida
        _cob(c, 1, e, "vc2", "PENDING", 3000, d(-5), desc="Contribuição abr")                                      # pendente já passou -> vencida
        _cob(c, 1, e, "ab1", "PENDING", 7000, d(0), desc="Vence hoje")                                             # em aberto
        _cob(c, 1, e, "ab2", "PENDING", 8000, d(15), desc="Contribuição jun")                                      # em aberto
        _cob(c, 1, e, "can", "PENDING", 99999, d(-10), removida=1, desc="Cancelada")                               # nunca conta
        _cob(c, 1, e, "est", "REFUNDED", 4000, d(-40), desc="Estornada")                                           # fora dos valores
        _cob(c, 1, outra, "outra1", "OVERDUE", 123456, d(-3), desc="De outra empresa")                             # não pode aparecer
        _cob(c, sb, eb, "b1", "OVERDUE", 777777, d(-3), desc="Sigilo do sindicato B")
    return {"e": e, "outra": outra, "eb": eb}


def test_calculos_e_classificacao(client, login, mundo):
    c, h = login("ana", "admin")
    r = c.get(f"/api/asaas/empresas/{mundo['e']}/debitos", headers=h).json()
    res = r["resumo"]
    assert res["total_pago_centavos"] == 15000
    assert res["saldo_pendente_centavos"] == 20000 + 3000 + 7000 + 8000 == 38000
    assert res["total_debitos_centavos"] == 53000
    assert res["vencidos_qtd"] == 2 and res["vencidos_centavos"] == 23000
    assert res["lancamentos"] == 6 and res["estornadas_ignoradas"] == 1
    por = {i["asaas_id"]: i["situacao"] for i in r["itens"]}
    assert por == {"pg1": "paga", "pg2": "paga", "vc1": "vencida", "vc2": "vencida", "ab1": "em_aberto", "ab2": "em_aberto"}
    assert "can" not in por and "est" not in por and "outra1" not in por, "cancelada, estornada e de outra empresa não entram"


def test_sem_duplicidade_e_ordenado_por_vencimento(client, login, mundo):
    c, h = login("ana", "admin")
    ids = [i["asaas_id"] for i in c.get(f"/api/asaas/empresas/{mundo['e']}/debitos", headers=h).json()["itens"]]
    assert len(ids) == len(set(ids)) == 6
    assert ids == ["pg1", "pg2", "vc1", "vc2", "ab1", "ab2"]
    desc = [i["asaas_id"] for i in c.get(f"/api/asaas/empresas/{mundo['e']}/debitos?ordem=desc", headers=h).json()["itens"]]
    assert desc == ids[::-1]


def test_data_de_pagamento_so_aparece_nas_pagas(client, login, mundo):
    c, h = login("ana", "admin")
    for i in c.get(f"/api/asaas/empresas/{mundo['e']}/debitos", headers=h).json()["itens"]:
        assert (i["data_pagamento"] is not None) == (i["situacao"] == "paga")


@pytest.mark.parametrize("sit,esperado", [("paga", {"pg1", "pg2"}), ("vencida", {"vc1", "vc2"}), ("em_aberto", {"ab1", "ab2"}), ("todas", None)])
def test_filtro_por_situacao_recalcula_o_resumo(client, login, mundo, sit, esperado):
    c, h = login("ana", "admin")
    r = c.get(f"/api/asaas/empresas/{mundo['e']}/debitos?situacao={sit}", headers=h).json()
    if esperado is not None:
        assert {i["asaas_id"] for i in r["itens"]} == esperado
        assert r["resumo"]["lancamentos"] == len(esperado)
    assert r["resumo"]["total_debitos_centavos"] == sum(i["valor_centavos"] for i in r["itens"])


def test_filtro_por_periodo(client, login, mundo):
    c, h = login("ana", "admin")
    r = c.get(f"/api/asaas/empresas/{mundo['e']}/debitos?de={d(-30)}&ate={d(0)}", headers=h).json()
    assert [i["asaas_id"] for i in r["itens"]] == ["pg2", "vc1", "vc2", "ab1"]
    r = c.get(f"/api/asaas/empresas/{mundo['e']}/debitos?de={d(-30)}&ate={d(0)}&situacao=vencida", headers=h).json()
    assert [i["asaas_id"] for i in r["itens"]] == ["vc1", "vc2"] and r["resumo"]["saldo_pendente_centavos"] == 23000
    r = c.get(f"/api/asaas/empresas/{mundo['e']}/debitos?de={d(100)}", headers=h).json()
    assert r["itens"] == [] and r["resumo"]["total_debitos_centavos"] == 0


@pytest.mark.parametrize("qs", ["situacao=qualquer", "de=ontem", "ate=2026-13-40", f"de={d(5)}&ate={d(-5)}", "ordem=aleatoria"])
def test_filtros_invalidos_dao_422(client, login, mundo, qs):
    c, h = login("ana", "admin")
    assert c.get(f"/api/asaas/empresas/{mundo['e']}/debitos?{qs}", headers=h).status_code == 422


def test_empresa_sem_cobrancas(client, login, owner_engine):
    with owner_engine.begin() as c:
        e = c.execute(text("INSERT INTO empresas (sindicato_id, nome) VALUES (1,'Vazia') RETURNING id")).scalar_one()
    c, h = login("ana", "admin")
    r = c.get(f"/api/asaas/empresas/{e}/debitos", headers=h).json()
    assert r["itens"] == [] and r["resumo"]["total_debitos_centavos"] == 0 and r["resumo"]["vencidos_qtd"] == 0


def test_classificar_regras_de_borda():
    h = "2026-06-10"
    assert debitos.classificar("PENDING", "2026-06-10", h) == "em_aberto"   # vence hoje ainda não venceu
    assert debitos.classificar("PENDING", "2026-06-09", h) == "vencida"
    assert debitos.classificar("OVERDUE", "2026-07-01", h) == "vencida"
    assert debitos.classificar("RECEIVED", "2020-01-01", h) == "paga"        # paga atrasada continua paga


def test_o_relatorio_bate_com_o_resumo_da_lista_de_empresas(client, login, mundo):
    c, h = login("ana", "admin")
    rel = c.get(f"/api/asaas/empresas/{mundo['e']}/debitos", headers=h).json()["resumo"]
    lista = c.get("/api/empresas?q=Alfa", headers=h).json()["itens"][0]
    assert lista["fin_vencido_centavos"] == rel["vencidos_centavos"] and lista["fin_vencido_qtd"] == rel["vencidos_qtd"]
    assert lista["fin_pago_centavos"] == rel["total_pago_centavos"]


def test_exporta_pdf_e_xlsx_com_os_mesmos_numeros(client, login, mundo):
    c, h = login("ana", "admin")
    x = c.get(f"/api/exportar/empresas/{mundo['e']}/debitos.xlsx?situacao=vencida", headers=h)
    assert x.status_code == 200 and x.headers["content-type"].startswith("application/vnd.openxmlformats")
    wb = load_workbook(io.BytesIO(x.content))
    ws = wb["Débitos"]
    linhas = [[c.value for c in r] for r in ws.iter_rows(min_row=5)]
    assert [l[0] for l in linhas] == ["Contribuição mar", "Contribuição abr"]
    assert [l[1] for l in linhas] == [200.0, 30.0] and [l[4] for l in linhas] == ["Vencido", "Vencido"]
    assert all(isinstance(l[2], (date,)) or hasattr(l[2], "year") for l in linhas)
    resumo = {r[0].value: r[1].value for r in wb["Resumo"].iter_rows(min_row=3) if r[0].value}
    assert resumo["Saldo pendente"] == 230.0 and resumo["Vencidos (quantidade)"] == 2 and resumo["Empresa"] == "Empresa Alfa"
    p = c.get(f"/api/exportar/empresas/{mundo['e']}/debitos.pdf", headers=h)
    assert p.status_code == 200 and p.content.startswith(b"%PDF") and "attachment" in p.headers["content-disposition"]
    from pypdf import PdfReader
    texto = "".join(pg.extract_text() for pg in PdfReader(io.BytesIO(p.content)).pages)
    for esperado in ("Relatório de Débitos", "Empresa Alfa", "Contribuição mar", "R$ 530,00", "R$ 150,00", "R$ 380,00", "Vencido", "Pago", "Em aberto"):
        assert esperado in texto, esperado
    assert "De outra empresa" not in texto and "Cancelada" not in texto


def test_xlsx_nao_executa_formula_na_descricao(client, login, owner_engine, mundo):
    with owner_engine.begin() as c:
        _cob(c, 1, mundo["e"], "inj", "PENDING", 100, d(40), desc='=HYPERLINK("http://x","clique")')
    c, h = login("ana", "admin")
    wb = load_workbook(io.BytesIO(c.get(f"/api/exportar/empresas/{mundo['e']}/debitos.xlsx", headers=h).content))
    cel = [r[0] for r in wb["Débitos"].iter_rows(min_row=5) if r[0].value and "HYPERLINK" in str(r[0].value)][0]
    assert cel.data_type == "s"


def test_usuario_comum_consulta_e_exporta(client, login, mundo):
    c, h = login("joana", "comum")
    assert c.get(f"/api/asaas/empresas/{mundo['e']}/debitos", headers=h).status_code == 200
    assert c.get(f"/api/exportar/empresas/{mundo['e']}/debitos.pdf", headers=h).status_code == 200
    assert c.get(f"/api/exportar/empresas/{mundo['e']}/debitos.xlsx", headers=h).status_code == 200


def test_sem_login_nao_acessa(client, mundo):
    for u in (f"/api/asaas/empresas/{mundo['e']}/debitos", f"/api/exportar/empresas/{mundo['e']}/debitos.pdf", f"/api/exportar/empresas/{mundo['e']}/debitos.xlsx"):
        assert client.get(u).status_code == 401


def test_empresa_de_outro_sindicato_responde_404(client, login, mundo):
    c, h = login("ana", "admin")
    for u in (f"/api/asaas/empresas/{mundo['eb']}/debitos", f"/api/exportar/empresas/{mundo['eb']}/debitos.pdf", f"/api/exportar/empresas/{mundo['eb']}/debitos.xlsx",
              "/api/asaas/empresas/999999/debitos"):
        r = c.get(u, headers=h)
        assert r.status_code == 404 and "Sigilo" not in r.text, u


def test_exportacao_fica_na_auditoria(client, login, owner_engine, mundo):
    c, h = login("ana", "admin")
    c.get(f"/api/exportar/empresas/{mundo['e']}/debitos.pdf?situacao=paga", headers=h)
    with owner_engine.connect() as con:
        n = con.execute(text("SELECT COUNT(*) FROM audit_log WHERE action='exportacao_debitos_pdf' AND entity_id=:e AND sindicato_id=1"), {"e": str(mundo["e"])}).scalar()
    assert n == 1
