"""Asaas SIMULADO (em memória) que imita a API v3 documentada: paginação offset/limit (máx. 100), filtros, regras de status,
parcelamento, idempotência por externalReference, links do boleto, erros no formato {"errors":[{code,description}]}.
Serve só para testes automáticos; o teste contra o Sandbox real é feito na máquina do usuário com a chave dele."""
import json
import re

import pytest
from sqlalchemy import text
from datetime import date, datetime
from urllib.parse import parse_qs, urlparse

from app.modules.asaas.client import AsaasClient, AsaasIndisponivel

CHAVE = "$aact_teste_" + "x" * 30
CHAVE_A = "$aact_teste_A_" + "a" * 28  # contas distintas (sindicato A e B) para os testes de multiconta
CHAVE_B = "$aact_teste_B_" + "b" * 28


def cnpj_valido(base12: str) -> str:
    def dv(b, w):
        r = sum(int(d) * p for d, p in zip(b, w)) % 11
        return 0 if r < 2 else 11 - r
    w1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    d1 = dv(base12, w1)
    d2 = dv(base12 + str(d1), [6] + w1)
    return f"{base12}{d1}{d2}"


def cnpj(n: int) -> str:
    return cnpj_valido(f"{n:08d}0001")


class FakeAsaas:
    def __init__(self, chave: str = CHAVE, base: int = 0):
        self.chave = chave  # cada conta simulada só aceita a PRÓPRIA chave
        self.clientes: dict[str, dict] = {}
        self.cobrancas: dict[str, dict] = {}
        self.parcelamentos: dict[str, dict] = {}
        self.webhooks: list[dict] = []
        self.chamadas: list[tuple[str, str, dict | None]] = []
        self.falhas: list = []  # próximos resultados forçados: int (status HTTP), "timeout" ou "ok" (chamada normal)
        self.perder_resposta_ao_criar = False  # cria no "Asaas" mas a resposta se perde (timeout)
        self._n = base  # contas diferentes começam em faixas diferentes: ids do Asaas não se repetem entre contas

    # ───────── ajudas de teste ─────────
    def novo_id(self, pref: str) -> str:
        self._n += 1
        return f"{pref}_{self._n:06d}"

    def add_cliente(self, nome="Padaria Teste LTDA", doc=None, **kw) -> dict:
        cid = self.novo_id("cus")
        c = {"object": "customer", "id": cid, "name": nome, "cpfCnpj": doc if doc is not None else cnpj(self._n + 100), "email": None, "phone": None,
             "mobilePhone": None, "address": None, "addressNumber": None, "complement": None, "province": None, "postalCode": None,
             "cityName": None, "state": None, "company": None, "additionalEmails": None, "externalReference": None, "deleted": False}
        c.update(kw)
        self.clientes[cid] = c
        return c

    def add_cobranca(self, cliente_id: str, valor=100.0, vencimento="2030-01-10", status="PENDING", **kw) -> dict:
        pid = self.novo_id("pay")
        n = pid.split("_")[1]
        p = {"object": "payment", "id": pid, "customer": cliente_id, "billingType": "BOLETO", "status": status, "value": valor, "netValue": valor,
             "originalValue": None, "dueDate": vencimento, "originalDueDate": vencimento, "dateCreated": "2026-12-01", "description": "Mensalidade",
             "externalReference": None, "bankSlipUrl": f"https://sandbox.asaas.com/b/pdf/{n}", "invoiceUrl": f"https://sandbox.asaas.com/i/{n}",
             "nossoNumero": n, "deleted": False, "installment": None, "paymentDate": None, "clientPaymentDate": None, "creditDate": None}
        p.update(kw)
        self.cobrancas[pid] = p
        return p

    def pagar(self, pid: str, data="2026-12-05") -> dict:
        p = self.cobrancas[pid]
        p.update(status="RECEIVED", paymentDate=data, clientPaymentDate=data, creditDate=data)
        return p

    def evento(self, nome: str, pid: str, eid: str | None = None) -> dict:
        return {"id": eid or f"evt_{self.novo_id('x')}", "event": nome, "dateCreated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "payment": dict(self.cobrancas[pid])}

    def chamou(self, metodo: str, trecho: str) -> int:
        return sum(1 for m, u, _ in self.chamadas if m == metodo and trecho in u)

    def cliente(self, **kw) -> AsaasClient:
        return AsaasClient(self.chave, "sandbox", transporte=self, espera=lambda s: None, **kw)

    # ───────── transporte ─────────
    def __call__(self, metodo, url, headers, corpo, timeout):
        dados = json.loads(corpo) if corpo else None
        self.chamadas.append((metodo, url, dados))
        if self.falhas:
            f = self.falhas.pop(0)
            if f == "timeout":
                raise AsaasIndisponivel("timeout simulado")
            if f != "ok":  # "ok" = deixa esta chamada passar normalmente
                return f, {}, json.dumps({"errors": [{"code": "falha", "description": "erro simulado"}]}).encode()
        u = urlparse(url)
        if u.hostname == "sandbox.asaas.com":  # PDF do boleto
            return 200, {}, b"%PDF-1.4 boleto"
        if headers.get("access_token") != self.chave:
            return 401, {}, json.dumps({"errors": [{"code": "invalid_access_token", "description": "A chave de API informada não pertence a esta conta."}]}).encode()
        if "User-Agent" not in headers:
            return 400, {}, b'{"errors":[{"code":"missing_user_agent","description":"User-Agent obrigatorio"}]}'
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        caminho = u.path.removeprefix("/v3")
        try:
            return self._rota(metodo, caminho, q, dados)
        except _Erro as e:
            return e.status, {}, json.dumps({"errors": [{"code": e.code, "description": e.msg}]}).encode()

    def _lista(self, itens: list[dict], q: dict):
        off, lim = int(q.get("offset", 0)), int(q.get("limit", 10))
        if lim > 100:
            raise _Erro(400, "invalid_limit", "O limite máximo é 100.")
        pag = itens[off:off + lim]
        return 200, {}, json.dumps({"object": "list", "hasMore": off + lim < len(itens), "totalCount": len(itens), "limit": lim, "offset": off, "data": pag}).encode()

    def _ok(self, d, st=200):
        return st, {}, json.dumps(d).encode()

    def _rota(self, m, c, q, d):
        if c == "/finance/balance":
            return self._ok({"balance": 1234.56})
        if c == "/customers":
            if m == "GET":
                itens = [x for x in self.clientes.values() if not x["deleted"] and (not q.get("cpfCnpj") or x["cpfCnpj"] == q["cpfCnpj"])]
                return self._lista(itens, q)
            if not d or not d.get("name") or not d.get("cpfCnpj"):
                raise _Erro(400, "invalid_object", "Informe o nome e o CPF/CNPJ do cliente.")
            if any(x["cpfCnpj"] == d["cpfCnpj"] and not x["deleted"] for x in self.clientes.values()):
                pass  # o Asaas permite repetir; a prevenção é do sistema
            novo = self.add_cliente(d["name"], d["cpfCnpj"], **{k: v for k, v in d.items() if k not in ("name", "cpfCnpj")})
            return self._ok(novo)
        mm = re.fullmatch(r"/customers/([\w-]+)", c)
        if mm:
            cli = self.clientes.get(mm.group(1))
            if not cli or cli["deleted"]:
                raise _Erro(404, "not_found", "Cliente não encontrado.")
            if m == "PUT":
                cli.update({k: v for k, v in d.items() if v not in (None, "")})
            return self._ok(cli)
        if c == "/payments":
            if m == "GET":
                itens = [p for p in self.cobrancas.values() if not p["deleted"] and (not q.get("customer") or p["customer"] == q["customer"])
                         and (not q.get("externalReference") or p["externalReference"] == q["externalReference"])]
                return self._lista(itens, q)
            return self._criar(d)
        mm = re.fullmatch(r"/payments/([\w-]+)(/restore|/identificationField)?", c)
        if mm:
            p = self.cobrancas.get(mm.group(1))
            if not p:
                raise _Erro(404, "not_found", "Cobrança não encontrada.")
            if mm.group(2) == "/identificationField":
                return self._ok({"identificationField": "00190.00009 01234.567890 12345.678901 1 99990000010000", "nossoNumero": p["nossoNumero"], "barCode": "0" * 44})
            if mm.group(2) == "/restore":
                p["deleted"] = False
                return self._ok(p)
            if m == "PUT":
                if p["status"] not in ("PENDING", "OVERDUE"):
                    raise _Erro(400, "invalid_action", "Não é possível atualizar uma cobrança com este status.")
                p["value"], p["dueDate"] = d["value"], d["dueDate"]
                p["description"] = d.get("description", p["description"])
                for k in ("discount", "interest", "fine"):
                    p[k] = d.get(k)
            if m == "DELETE":
                if p["status"] in ("RECEIVED", "CONFIRMED", "RECEIVED_IN_CASH"):
                    raise _Erro(400, "invalid_action", "Não é possível excluir uma cobrança já paga.")
                p["deleted"] = True
                return self._ok({"deleted": True, "id": p["id"]})
            return self._ok(p)
        mm = re.fullmatch(r"/installments/([\w-]+)(/payments|/paymentBook)?", c)
        if mm:
            ins = self.parcelamentos.get(mm.group(1))
            if not ins:
                raise _Erro(404, "not_found", "Parcelamento não encontrado.")
            if mm.group(2) == "/paymentBook":
                return 200, {}, b"%PDF-1.4 carne"
            if mm.group(2) == "/payments":
                return self._lista([p for p in self.cobrancas.values() if p["installment"] == ins["id"]], q)
            return self._ok(ins)
        if c == "/webhooks":
            if m == "GET":
                return self._lista(self.webhooks, q)
            w = {**d, "id": self.novo_id("wh")}
            self.webhooks.append(w)
            return self._ok(w)
        mm = re.fullmatch(r"/webhooks/([\w-]+)", c)
        if mm and m == "PUT":
            w = next(x for x in self.webhooks if x["id"] == mm.group(1))
            w.update(d)
            return self._ok(w)
        raise _Erro(404, "not_found", f"Rota inexistente: {m} {c}")

    def _criar(self, d):
        cli = self.clientes.get(d.get("customer"))
        if not cli:
            raise _Erro(400, "invalid_customer", "Cliente inválido ou não encontrado.")
        n = d.get("installmentCount")
        valor = d.get("value") or d.get("installmentValue") or (d.get("totalValue", 0) / n if n else 0)
        if not valor or valor <= 0:
            raise _Erro(400, "invalid_value", "Informe um valor válido.")
        if date.fromisoformat(d["dueDate"]) < date.today():
            raise _Erro(400, "invalid_dueDate", "A data de vencimento não pode ser anterior à data atual.")
        extras = {k: d[k] for k in ("discount", "interest", "fine") if k in d}
        base = dict(billingType=d.get("billingType", "BOLETO"), dueDate=d["dueDate"], originalDueDate=d["dueDate"], description=d.get("description"),
                    externalReference=d.get("externalReference"), **extras)
        if n:
            ins = {"object": "installment", "id": self.novo_id("ins"), "installmentCount": n, "value": round(valor, 2), "totalValue": round(valor * n, 2),
                   "billingType": base["billingType"], "dateCreated": "2026-12-01"}
            self.parcelamentos[ins["id"]] = ins
            primeira = None
            for i in range(n):
                venc = _mais_meses(d["dueDate"], i)
                p = self.add_cobranca(cli["id"], round(valor, 2), venc, installment=ins["id"], installmentNumber=i + 1,
                                      **{**base, "dueDate": venc, "originalDueDate": venc})
                primeira = primeira or p
        else:
            primeira = self.add_cobranca(cli["id"], round(valor, 2), d["dueDate"], **base)
        if self.perder_resposta_ao_criar:
            self.perder_resposta_ao_criar = False
            raise AsaasIndisponivel("resposta perdida (timeout)")
        return self._ok(primeira)


def _mais_meses(iso: str, n: int) -> str:
    a = date.fromisoformat(iso)
    m = a.month - 1 + n
    return date(a.year + m // 12, m % 12 + 1, min(a.day, 28)).isoformat()


class _Erro(Exception):
    def __init__(self, status, code, msg):
        self.status, self.code, self.msg = status, code, msg


class ContasFake:
    """Várias contas do Asaas simuladas atrás de UM transporte: a chave do cabeçalho decide em qual conta a chamada cai
    (chave desconhecida = 401, como o Asaas). Use `ac.usar_transporte(contas)` para os clientes montados a partir de asaas_contas."""

    def __init__(self, **por_nome: "FakeAsaas"):
        self.nomes = por_nome
        self.por_chave = {f.chave: f for f in por_nome.values()}
        self.chaves_vistas: list[str] = []  # toda chave usada em alguma chamada (para provar qual conta foi tocada)

    def __getitem__(self, nome: str) -> "FakeAsaas":
        return self.nomes[nome]

    def __call__(self, metodo, url, headers, corpo, timeout):
        chave = headers.get("access_token")
        if chave is not None:
            self.chaves_vistas.append(chave)
        alvo = self.por_chave.get(chave)
        if alvo is None:
            if urlparse(url).hostname == "sandbox.asaas.com":  # PDF do boleto não usa a chave
                return 200, {}, b"%PDF-1.4 boleto"
            return 401, {}, json.dumps({"errors": [{"code": "invalid_access_token", "description": "A chave de API informada não pertence a esta conta."}]}).encode()
        return alvo(metodo, url, headers, corpo, timeout)


@pytest.fixture(autouse=True)
def segredo_app(monkeypatch):
    """APP_SECRET_KEY de teste (as chaves do Asaas são cifradas com ela). Os testes que a importam a recebem automaticamente."""
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "app_secret_key", "k" * 16 + "teste-segredo-mestre-do-app" + "z" * 8)


def gravar_conta(engine, sindicato_id=1, chave=CHAVE, ambiente="sandbox", token=None, email=None, minutos=30) -> str:
    """Cria a conta Asaas (cifrada) do sindicato, como o PUT /api/sindicatos/{id}/asaas faria. Devolve o webhook_id."""
    from app.modules.sindicatos import contas
    with engine.begin() as db:
        contas.gravar_conta(db, sindicato_id, api_key=chave, ambiente=ambiente, webhook_token=token, webhook_email=email, sync_auto_minutos=minutos)
        return db.execute(text("SELECT webhook_id FROM asaas_contas WHERE sindicato_id = :s"), {"s": sindicato_id}).scalar_one()
