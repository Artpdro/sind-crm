"""Planilha Excel (.xlsx) da lista de empresas. Todo texto entra como TEXTO (data_type 's'): nada vindo do cadastro é
interpretado como fórmula pelo Excel (proteção contra 'formula injection')."""
import io
import re
from datetime import date

from openpyxl import Workbook
from openpyxl.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.modules.asaas.situacao import ROTULO as FIN_ROTULO

GRAFITE, DOURADO, MARFIM = "22211F", "B89558", "F8F5EE"
COR_FIN = {"em_debito": "F6D5D0", "a_vencer": "F5E6C4", "em_dia": "D8EBDD", "sem_vinculo": "E6E3DE"}
BORDA = Side(style="thin", color="DDD4C2")
_ILEGAIS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _txt(ws, linha: int, col: int, valor) -> Cell:
    c = ws.cell(row=linha, column=col)
    c.value = _ILEGAIS.sub(" ", str(valor)) if valor not in (None, "") else None
    c.data_type = "s"  # nunca 'f': "=1+1" aparece literalmente
    return c


def _fmt_cnpj(c):
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if c and len(c) == 14 else (c or "")


def _data(iso):
    try:
        return date.fromisoformat(iso[:10]) if iso else None
    except ValueError:
        return None


COLUNAS = [  # (título, largura, chave|callable, tipo)
    ("Empresa", 40, lambda e: e["nome"], "t"), ("Nome fantasia", 28, lambda e: e.get("nome_fantasia"), "t"),
    ("CNPJ", 20, lambda e: _fmt_cnpj(e.get("cnpj")), "t"), ("Situação cadastral", 18, lambda e: e.get("situacao_nome"), "t"),
    ("Porte", 16, lambda e: e.get("porte_nome"), "t"), ("E-mail", 30, lambda e: e.get("email"), "t"),
    ("Celular", 16, lambda e: e.get("celular"), "t"), ("Telefone", 16, lambda e: e.get("fone"), "t"),
    ("Endereço", 38, lambda e: ", ".join(x for x in (e.get("rua"), e.get("numero"), e.get("complemento")) if x), "t"),
    ("Bairro", 20, lambda e: e.get("bairro"), "t"), ("Cidade", 20, lambda e: e.get("cidade"), "t"),
    ("UF", 6, lambda e: e.get("estado"), "t"), ("CEP", 11, lambda e: e.get("cep"), "t"),
    ("Situação financeira", 22, lambda e: FIN_ROTULO[e["situacao_financeira"]], "fin"),
    ("Boletos vencidos (qtd)", 12, lambda e: e["fin_vencido_qtd"], "n"),
    ("Valor vencido (R$)", 16, lambda e: e["fin_vencido_centavos"] / 100, "r"),
    ("Boletos a vencer (qtd)", 12, lambda e: e["fin_a_vencer_qtd"], "n"),
    ("Valor a vencer (R$)", 16, lambda e: e["fin_a_vencer_centavos"] / 100, "r"),
    ("Próximo vencimento", 14, lambda e: _data(e.get("fin_proximo_vencimento")), "d"),
    ("Cobranças pagas (qtd)", 12, lambda e: e["fin_pago_qtd"], "n"),
    ("Total pago (R$)", 16, lambda e: e["fin_pago_centavos"] / 100, "r"),
]


def gerar(*, titulo: str, criterios: list[tuple[str, str]], empresas: list[dict], totais: dict, usuario: str, agora: str, sindicato: str | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Empresas"
    cab_fill = PatternFill("solid", fgColor=GRAFITE)
    ws.sheet_properties.tabColor = DOURADO
    _txt(ws, 1, 1, "Tavares de Melo Advogados Associados").font = Font(bold=True, size=14, color=GRAFITE)
    _txt(ws, 2, 1, f"{titulo} — gerado em {agora} por {usuario} — {len(empresas)} empresa(s)").font = Font(italic=True, color="555555")
    if sindicato:
        _txt(ws, 3, 1, f"Sindicato: {sindicato}").font = Font(color="555555")
    linha0 = 4
    for n, (tit, larg, _f, _t) in enumerate(COLUNAS, 1):
        c = _txt(ws, linha0, n, tit)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), cab_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(n)].width = larg
    ws.row_dimensions[linha0].height = 32
    for r, e in enumerate(empresas, linha0 + 1):
        for n, (_tit, _l, fn, tp) in enumerate(COLUNAS, 1):
            v = fn(e)
            if tp in ("t", "fin"):
                c = _txt(ws, r, n, v)
            else:
                c = ws.cell(row=r, column=n, value=v)
                if tp == "r":
                    c.number_format = '"R$" #,##0.00'
                elif tp == "d":
                    c.number_format = "DD/MM/YYYY"
            c.border = Border(bottom=BORDA)
            c.alignment = Alignment(vertical="top", wrap_text=(n in (1, 2, 9)))
            if tp == "fin":
                c.fill = PatternFill("solid", fgColor=COR_FIN[e["situacao_financeira"]])
                c.font = Font(bold=True)
            elif r % 2 == 0:
                c.fill = PatternFill("solid", fgColor=MARFIM)
    fim = linha0 + len(empresas)
    ws.freeze_panes = ws.cell(row=linha0 + 1, column=2)
    ws.auto_filter.ref = f"A{linha0}:{get_column_letter(len(COLUNAS))}{max(fim, linha0 + 1)}"
    ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{linha0}:{linha0}"

    r2 = wb.create_sheet("Resumo e filtros")
    r2.column_dimensions["A"].width, r2.column_dimensions["B"].width = 34, 60
    _txt(r2, 1, 1, titulo).font = Font(bold=True, size=13)
    linhas: list[tuple[str, object]] = [("Gerado em", agora), ("Gerado por", usuario), ("Sindicato", sindicato or ""), ("Empresas listadas", len(empresas)), ("", ""),
                                        ("Em débito", totais["em_debito"]), ("Boletos a vencer", totais["a_vencer"]), ("Em dia", totais["em_dia"]),
                                        ("Sem dados financeiros", totais["sem_vinculo"]),
                                        ("Total vencido", totais["valor_vencido_centavos"] / 100), ("Total a vencer", totais["valor_a_vencer_centavos"] / 100),
                                        ("", ""), ("FILTROS APLICADOS", "")]
    linhas += criterios or [("Nenhum filtro", "Todas as empresas")]
    for i, (k, v) in enumerate(linhas, 3):
        a = _txt(r2, i, 1, k)
        if k in ("Total vencido", "Total a vencer"):
            b = r2.cell(row=i, column=2, value=v); b.number_format = '"R$" #,##0.00'; b.alignment = Alignment(horizontal="left")
        elif isinstance(v, int):
            b = r2.cell(row=i, column=2, value=v); b.alignment = Alignment(horizontal="left")
        else:
            b = _txt(r2, i, 2, v)
        a.font = Font(bold=True)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
