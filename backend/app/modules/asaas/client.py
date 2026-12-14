"""Cliente da API v3 do Asaas (https://docs.asaas.com). Toda comunicação financeira passa por aqui, no BACKEND.

Proteções:
- a chave (uma por sindicato, cifrada em asaas_contas) só existe no servidor e só vai no cabeçalho `access_token`; nunca é devolvida nem registrada;
- URL base FIXA por ambiente (sandbox/produção); identificadores validados antes de entrar no caminho (sem SSRF);
- timeout, resposta limitada em tamanho, SEM seguir redirecionamentos, User-Agent identificado (exigido pelo Asaas);
- repetição automática (com espera crescente e respeito ao Retry-After) só para operações seguras (GET/PUT/DELETE);
  POST que cria coisas NÃO é repetido às cegas: quem chama confere antes (evita cobrança duplicada).
"""
import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Iterator

from app.config import get_settings

BASES = {"sandbox": "https://api-sandbox.asaas.com/v3", "producao": "https://api.asaas.com/v3"}
UA = "TavaresDeMeloEmpresas/1.0 (integracao Asaas; uso interno de Tavares de Melo Advogados)"
MAX_RESPOSTA = 20 * 1024 * 1024  # carnê em PDF pode ser grande
PAGINA = 100  # máximo permitido pela API
ID_OK = re.compile(r"^[A-Za-z0-9_\-]{3,64}$")
HOST_DOC = re.compile(r"^(?:[a-z0-9-]+\.)*asaas\.com$")  # links de boleto/fatura (PDF) ficam nesses domínios


class AsaasNaoConfigurado(Exception):
    """O sindicato não tem conta Asaas ativa (ou a chave não pôde ser aberta)."""


class AsaasIndisponivel(Exception):
    """Sem resposta confiável (rede, timeout, limite de uso, 5xx). NÃO diz se a operação chegou a ser feita."""


class AsaasErro(Exception):
    """O Asaas respondeu e recusou (dados inválidos, regra de negócio, não encontrado...)."""

    def __init__(self, status: int, mensagem: str, codigos: list[str] | None = None):
        super().__init__(mensagem)
        self.status, self.mensagem, self.codigos = status, mensagem, codigos or []


class _SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


Transporte = Callable[[str, str, dict, bytes | None, float], tuple[int, dict, bytes]]


def _transporte_http(metodo: str, url: str, headers: dict, corpo: bytes | None, timeout: float) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=corpo, headers=headers, method=metodo)
    opener = urllib.request.build_opener(_SemRedirect)
    try:
        with opener.open(req, timeout=timeout) as r:  # nosec B310 - destino fixo (https) montado em BASES
            return r.status, dict(r.headers), r.read(MAX_RESPOSTA + 1)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read(MAX_RESPOSTA + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise AsaasIndisponivel(f"Sem conexão com o Asaas ({type(e).__name__}).") from e


def validar_id(valor: str, nome: str = "identificador") -> str:
    if not isinstance(valor, str) or not ID_OK.match(valor):
        raise AsaasErro(422, f"{nome} inválido.")
    return valor


def mensagem_de(corpo: bytes, status: int) -> tuple[str, list[str]]:
    try:
        erros = json.loads(corpo.decode("utf-8", "replace")).get("errors") or []
        textos = [str(e.get("description") or e.get("code") or "").strip() for e in erros if isinstance(e, dict)]
        codigos = [str(e.get("code")) for e in erros if isinstance(e, dict) and e.get("code")]
        if any(textos):
            return " ".join(t for t in textos if t)[:500], codigos
    except (ValueError, AttributeError):
        pass
    return {401: "Chave de API do Asaas inválida ou sem permissão.", 403: "Operação não permitida para esta chave de API.",
            404: "Registro não encontrado no Asaas.", 429: "Limite de requisições do Asaas atingido."}.get(status, f"O Asaas recusou a operação (HTTP {status}).") , []


class AsaasClient:
    def __init__(self, api_key: str, ambiente: str = "sandbox", transporte: Transporte | None = None, timeout: float = 20.0,
                 espera: Callable[[float], None] = time.sleep, tentativas: int = 3):
        if not api_key:
            raise AsaasNaoConfigurado("Chave de API do Asaas não configurada.")
        self._chave, self.ambiente = api_key, ambiente
        self._base = BASES[ambiente]
        self._transporte = transporte or _transporte_http
        self._timeout, self._espera, self._tentativas = timeout, espera, tentativas

    # ───────── núcleo ─────────
    def _chamar(self, metodo: str, caminho: str, params: dict | None = None, corpo: Any = None, repetir: bool = True,
                aceitar: str = "application/json") -> tuple[int, dict, bytes]:
        url = self._base + caminho
        if params:
            url += "?" + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        headers = {"access_token": self._chave, "User-Agent": UA, "Accept": aceitar}
        dados = None
        if corpo is not None:
            dados = json.dumps(corpo).encode()
            headers["Content-Type"] = "application/json"
        tent = self._tentativas if repetir else 1
        ultimo: Exception | None = None
        for n in range(tent):
            try:
                status, cab, resp = self._transporte(metodo, url, headers, dados, self._timeout)
            except AsaasIndisponivel as e:
                ultimo = e
            else:
                if len(resp) > MAX_RESPOSTA:
                    raise AsaasIndisponivel("Resposta do Asaas grande demais.")
                if status == 429 or status >= 500:
                    ultimo = AsaasIndisponivel(f"Asaas indisponível ou no limite de uso (HTTP {status}).")
                    try:
                        pausa = float({k.lower(): v for k, v in cab.items()}.get("retry-after", ""))
                    except ValueError:
                        pausa = 0.0
                    if n + 1 < tent:
                        self._espera(min(max(pausa, 2.0 ** n), 30.0))
                        continue
                elif status >= 400:
                    msg, cods = mensagem_de(resp, status)
                    raise AsaasErro(status, msg, cods)
                else:
                    return status, cab, resp
            if n + 1 < tent:
                self._espera(2.0 ** n)
        raise ultimo or AsaasIndisponivel("Falha ao falar com o Asaas.")

    def _json(self, metodo: str, caminho: str, params: dict | None = None, corpo: Any = None, repetir: bool = True) -> dict:
        _, _, resp = self._chamar(metodo, caminho, params, corpo, repetir)
        try:
            d = json.loads(resp.decode("utf-8"))
        except ValueError as e:
            raise AsaasIndisponivel("Resposta inválida do Asaas.") from e
        if not isinstance(d, dict):
            raise AsaasIndisponivel("Resposta inesperada do Asaas.")
        return d

    def _paginar(self, caminho: str, filtros: dict | None = None) -> Iterator[list[dict]]:
        """Percorre TODAS as páginas (offset/limit) até `hasMore` ser falso."""
        offset = 0
        while True:
            d = self._json("GET", caminho, {**(filtros or {}), "offset": offset, "limit": PAGINA})
            itens = d.get("data") or []
            yield [i for i in itens if isinstance(i, dict)]
            if not d.get("hasMore") or not itens:
                return
            offset += len(itens)

    # ───────── clientes ─────────
    def listar_clientes(self, **filtros) -> Iterator[list[dict]]:
        return self._paginar("/customers", filtros)

    def obter_cliente(self, cid: str) -> dict:
        return self._json("GET", f"/customers/{validar_id(cid, 'Cliente')}")

    def criar_cliente(self, dados: dict) -> dict:
        return self._json("POST", "/customers", corpo=dados, repetir=False)

    def atualizar_cliente(self, cid: str, dados: dict) -> dict:
        return self._json("PUT", f"/customers/{validar_id(cid, 'Cliente')}", corpo=dados)

    # ───────── cobranças ─────────
    def listar_cobrancas(self, **filtros) -> Iterator[list[dict]]:
        return self._paginar("/payments", filtros)

    def obter_cobranca(self, pid: str) -> dict:
        return self._json("GET", f"/payments/{validar_id(pid, 'Cobrança')}")

    def criar_cobranca(self, dados: dict) -> dict:
        return self._json("POST", "/payments", corpo=dados, repetir=False)

    def atualizar_cobranca(self, pid: str, dados: dict) -> dict:
        return self._json("PUT", f"/payments/{validar_id(pid, 'Cobrança')}", corpo=dados)

    def excluir_cobranca(self, pid: str) -> dict:
        return self._json("DELETE", f"/payments/{validar_id(pid, 'Cobrança')}")

    def restaurar_cobranca(self, pid: str) -> dict:
        return self._json("POST", f"/payments/{validar_id(pid, 'Cobrança')}/restore", corpo={}, repetir=False)

    def linha_digitavel(self, pid: str) -> dict:
        return self._json("GET", f"/payments/{validar_id(pid, 'Cobrança')}/identificationField")

    # ───────── parcelamentos ─────────
    def obter_parcelamento(self, iid: str) -> dict:
        return self._json("GET", f"/installments/{validar_id(iid, 'Parcelamento')}")

    def cobrancas_do_parcelamento(self, iid: str) -> Iterator[list[dict]]:
        return self._paginar(f"/installments/{validar_id(iid, 'Parcelamento')}/payments")

    def carne_pdf(self, iid: str) -> bytes:
        _, _, resp = self._chamar("GET", f"/installments/{validar_id(iid, 'Parcelamento')}/paymentBook", aceitar="application/pdf")
        return resp

    # ───────── conta ─────────
    def saldo(self) -> dict:
        """Chamada leve e somente-leitura (GET /finance/balance): serve para validar a chave."""
        return self._json("GET", "/finance/balance", repetir=False)

    # ───────── webhook ─────────
    def listar_webhooks(self) -> list[dict]:
        return self._json("GET", "/webhooks").get("data") or []

    def criar_webhook(self, dados: dict) -> dict:
        return self._json("POST", "/webhooks", corpo=dados, repetir=False)

    def atualizar_webhook(self, wid: str, dados: dict) -> dict:
        return self._json("PUT", f"/webhooks/{validar_id(wid, 'Webhook')}", corpo=dados)

    # ───────── PDF do boleto (link devolvido pelo Asaas) ─────────
    def baixar_documento(self, url: str) -> bytes:
        """Baixa o PDF do boleto a partir do `bankSlipUrl` devolvido pelo Asaas. Só https em domínios do Asaas."""
        u = urllib.parse.urlparse(url or "")
        if u.scheme != "https" or not u.hostname or not HOST_DOC.match(u.hostname.lower()) or u.username or u.password:
            raise AsaasErro(422, "Link do boleto fora do domínio do Asaas.")
        return self._baixar(url)[2]

    def _baixar(self, url: str) -> tuple[int, dict, bytes]:
        status, cab, corpo = self._transporte("GET", url, {"User-Agent": UA, "Accept": "application/pdf"}, None, self._timeout)
        if status >= 400:
            raise AsaasErro(status, "Não foi possível baixar o boleto no Asaas.")
        return status, cab, corpo


# ───────── um cliente por sindicato ─────────
_cache: dict[int, tuple[str, AsaasClient]] = {}  # sindicato_id -> (impressão digital, cliente)
_cache_trava = threading.Lock()
_forcados: dict[int, AsaasClient] = {}  # só testes
_forcado_todos: AsaasClient | None = None  # só testes
_transporte_teste: Transporte | None = None  # só testes: transporte usado ao montar clientes a partir da conta do banco


def usar(cliente: AsaasClient | None, sindicato_id: int | None = None) -> None:
    """Para testes: injeta um cliente (ex.: Asaas simulado) para UM sindicato, ou para todos se `sindicato_id` for None.
    `usar(None)` limpa tudo; `usar(None, sid)` limpa só aquele sindicato."""
    global _forcado_todos
    if sindicato_id is None:
        _forcado_todos = cliente
        if cliente is None:
            _forcados.clear()
            with _cache_trava:
                _cache.clear()
    elif cliente is None:
        _forcados.pop(sindicato_id, None)
    else:
        _forcados[sindicato_id] = cliente


def usar_transporte(transporte: Transporte | None) -> None:
    """Para testes: troca só o transporte HTTP; as credenciais continuam vindo (cifradas) de asaas_contas."""
    global _transporte_teste
    _transporte_teste = transporte
    with _cache_trava:
        _cache.clear()


def novo_cliente(api_key: str, ambiente: str) -> AsaasClient:
    """Cliente para uma chave ainda não gravada (validação) ou recém-decifrada."""
    return AsaasClient(api_key, ambiente, transporte=_transporte_teste, timeout=get_settings().asaas_timeout)


def _impressao(api_key_cifrada: str, ambiente: str) -> str:
    """Impressão digital da credencial (hash do texto cifrado + ambiente): muda sempre que a chave ou o ambiente mudam,
    sem precisar decifrar a chave para comparar."""
    return hashlib.sha256(f"{ambiente}|{api_key_cifrada}".encode()).hexdigest()


def _conta_ativa(sindicato_id: int, db=None):
    """Credencial cifrada da conta ativa. Dentro de uma requisição passe a conexão dela (`db`): cada conexão abre transação de
    escrita (BEGIN IMMEDIATE), então uma segunda conexão ficaria travada."""
    from sqlalchemy import text

    from app.db import get_engine
    q = text("SELECT c.api_key_cifrada, c.ambiente FROM asaas_contas c JOIN sindicatos s ON s.id = c.sindicato_id "
             "WHERE c.sindicato_id = :s AND c.ativa = 1 AND s.ativo = 1")
    if db is not None:
        return db.execute(q, {"s": sindicato_id}).first()
    with get_engine().connect() as conn:
        return conn.execute(q, {"s": sindicato_id}).first()


def get_asaas(sindicato_id: int, db=None) -> AsaasClient:
    """Cliente da conta Asaas DO SINDICATO. A chave só é decifrada ao (re)criar o cliente, nunca a cada chamada."""
    if sindicato_id in _forcados:
        return _forcados[sindicato_id]
    if _forcado_todos is not None:
        return _forcado_todos
    conta = _conta_ativa(sindicato_id, db)
    if not conta:
        raise AsaasNaoConfigurado("Este sindicato ainda não tem conta do Asaas ativa. Peça ao superadministrador para configurá-la.")
    marca = _impressao(conta.api_key_cifrada, conta.ambiente)
    with _cache_trava:
        hit = _cache.get(sindicato_id)
        if hit and hit[0] == marca:
            return hit[1]
    from app.modules.sindicatos import contas
    from app.security import crypto
    try:
        chave = crypto.decifrar(conta.api_key_cifrada, contas.ctx_api_key(sindicato_id))
    except crypto.SegredoIndisponivel as e:
        raise AsaasNaoConfigurado("Não foi possível abrir a chave do Asaas deste sindicato (APP_SECRET_KEY). Cadastre a chave de novo.") from e
    novo = novo_cliente(chave, conta.ambiente)
    with _cache_trava:
        _cache[sindicato_id] = (marca, novo)
    return novo


def configurado(sindicato_id: int, db=None) -> bool:
    return sindicato_id in _forcados or _forcado_todos is not None or _conta_ativa(sindicato_id, db) is not None
