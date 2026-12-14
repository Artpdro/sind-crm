"""Exportações: o conteúdo dos arquivos gerados confere com os filtros e com o banco; somente leitura; permissões."""
import io

import pytest
from openpyxl import load_workbook
from pypdf import PdfReader
from sqlalchemy import text

from tests.test_filtro_financeiro import _cob, _empresa, cenario  # noqa: F401  (fixture reutilizada)


def _xlsx(r):
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert r.content[:2] == b"PK" and "attachment" in r.headers["content-disposition"]
    return load_workbook(io.BytesIO(r.content))


def _linhas(wb):
    ws = wb["Empresas"]
    cab = [c.value for c in ws[4]]
    return [dict(zip(cab, [c.value for c in row])) for row in ws.iter_rows(min_row=5) if row[0].value]


def _pdf_texto(r):
    assert r.status_code == 200, r.text
    assert r.content[:5] == b"%PDF-" and r.headers["content-type"] == "application/pdf"
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)


def test_xlsx_respeita_filtro_e_traz_colunas_financeiras(cenario):
    c, ids = cenario
    wb = _xlsx(c.get("/api/exportar/empresas.xlsx", params={"financeiro": "em_debito"}))
    ls = _linhas(wb)
    assert {l["Empresa"] for l in ls} == {"Vencida Status", "Vencida Atraso Do Asaas", "Vencida E Futura"}
    assert all(l["Situação financeira"] == "Em débito" for l in ls)
    misto = next(l for l in ls if l["Empresa"] == "Vencida E Futura")
    assert misto["Valor vencido (R$)"] == 100.0 and misto["Boletos a vencer (qtd)"] == 2 and misto["Valor a vencer (R$)"] == 200.0
    assert misto["Próximo vencimento"] is not None
    resumo = [[c.value for c in r] for r in wb["Resumo e filtros"].iter_rows()]
    assert ["Situação financeira", "Em débito"] in [r[:2] for r in resumo]


def test_xlsx_sem_filtro_traz_todas_e_combina_com_busca(cenario):
    c, ids = cenario
    assert len(_linhas(_xlsx(c.get("/api/exportar/empresas.xlsx")))) == len(ids)
    ls = _linhas(_xlsx(c.get("/api/exportar/empresas.xlsx", params={"financeiro": "em_dia", "q": "Pago"})))
    assert [l["Empresa"] for l in ls] == ["So Pago"]


def test_xlsx_nao_vira_formula(login, owner_engine):
    with owner_engine.begin() as db:
        _empresa(db, '=HYPERLINK("http://evil","x")', vinculada=False)
        _empresa(db, "+SUM(1,1)", vinculada=False)
    c, h = login("ver", "comum")
    wb = _xlsx(c.get("/api/exportar/empresas.xlsx"))
    ws = wb["Empresas"]
    for cel in (ws.cell(row=5, column=1), ws.cell(row=6, column=1)):
        assert cel.data_type == "s" and cel.value[0] in "=+"
    assert not any(cel.data_type == "f" for row in ws.iter_rows() for cel in row)


def test_pdf_lista_tem_identificacao_data_filtros_e_so_as_empresas_filtradas(cenario):
    c, ids = cenario
    t = _pdf_texto(c.get("/api/exportar/empresas.pdf", params={"financeiro": "a_vencer"}))
    assert "Tavares de Melo Advogados Associados" in t and "Lista de empresas" in t and "Gerado em" in t
    assert "Situação financeira" in t and "Boletos a vencer" in t
    for nome in ("Aberta Futuro", "Vence Hoje", "Pix Aberto"):
        assert nome in t
    for nome in ("Vencida Status", "So Pago", "Nao Sincronizada"):
        assert nome not in t


def test_exportacao_vazia_da_404_e_filtro_invalido_422(cenario):
    c, ids = cenario
    assert c.get("/api/exportar/empresas.xlsx", params={"q": "zzzz-inexistente"}).status_code == 404
    assert c.get("/api/exportar/empresas.pdf", params={"q": "zzzz-inexistente"}).status_code == 404
    assert c.get("/api/exportar/empresas.xlsx", params={"financeiro": "x"}).status_code == 422


def test_resumo_individual_pdf_com_cadastro_financeiro_boletos_e_historico(cenario, owner_engine):
    c, ids = cenario
    eid = ids["misto"]
    with owner_engine.begin() as db:
        db.execute(text("INSERT INTO asaas_cobranca_historico (sindicato_id, cobranca_id, empresa_id, evento, status_depois, origem) "
                        "SELECT sindicato_id, asaas_id, empresa_id, 'PAYMENT_OVERDUE', status, 'webhook' FROM asaas_cobrancas WHERE empresa_id = :e AND status = 'OVERDUE'"), {"e": eid})
    t = _pdf_texto(c.get(f"/api/exportar/empresas/{eid}/resumo.pdf"))
    assert "Resumo da empresa" in t and "Vencida E Futura" in t and "Dados cadastrais" in t
    assert "Em débito" in t and "R$ 100,00" in t and "R$ 200,00" in t
    assert "Vencida" in t and "Aguardando pagamento" in t and "Cobrança vencida" in t
    t2 = _pdf_texto(c.get(f"/api/exportar/empresas/{ids['sem_vinculo']}/resumo.pdf"))
    assert "Sem dados financeiros" in t2 and "sem vínculo financeiro" in t2
    assert c.get("/api/exportar/empresas/99999/resumo.pdf").status_code == 404


def test_exportar_nao_altera_nada_so_audita(cenario, owner_engine):
    c, ids = cenario
    def foto():
        with owner_engine.connect() as cn:
            return [cn.execute(text(f"SELECT * FROM {t} ORDER BY 1")).all() for t in ("empresas", "asaas_cobrancas", "asaas_clientes", "asaas_cobranca_historico", "interacoes", "users")]
    antes = foto()
    c.get("/api/exportar/empresas.xlsx"); c.get("/api/exportar/empresas.pdf"); c.get(f"/api/exportar/empresas/{ids['misto']}/resumo.pdf")
    assert foto() == antes
    with owner_engine.connect() as cn:
        acoes = {r[0] for r in cn.execute(text("SELECT action FROM audit_log"))}
    assert {"exportacao_empresas_xlsx", "exportacao_empresas_pdf", "exportacao_resumo_empresa"} <= acoes


def test_exportar_exige_login(client):
    for p in ("/api/exportar/empresas.xlsx", "/api/exportar/empresas.pdf", "/api/exportar/empresas/1/resumo.pdf"):
        assert client.get(p).status_code == 401
