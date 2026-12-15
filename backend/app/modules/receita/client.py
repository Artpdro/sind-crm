"""Situação cadastral do CNPJ na Receita Federal (Ministério da Fazenda).

O site oficial da Receita (Comprovante de Inscrição e de Situação Cadastral) exige captcha e não tem API pública
gratuita, então a consulta usa serviços públicos que espelham os DADOS ABERTOS DO CNPJ publicados pela própria Receita
(BrasilAPI → ReceitaWS → CNPJ.ws, nesta ordem: se um falhar ou estiver no limite de uso, tenta o próximo).

Proteções (mesmo padrão do geocodificador):
- destinos FIXOS no código; o CNPJ só entra no caminho depois de normalizado para 14 dígitos (nunca forma host/caminho livre);
- só https; bloqueia localhost/redes internas/metadados; SEM seguir redirecionamentos (SSRF);
- timeout curto, resposta limitada em tamanho, User-Agent identificado;
- cache curto em memória (os serviços gratuitos têm limite de consultas por minuto).

Classificação mostrada no sistema:
- ATIVA → "ativa"
- INAPTA → "inapta"
- BAIXADA, SUSPENSA, NULA → "inativa" (a situação oficial também é devolvida, para exibir exatamente o que a Receita diz).
"""
import json
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass

from app.modules.geocoding.client import GeocoderConfigInvalida, GeocoderIndisponivel, _SemRedirect, validar_destino

MAX_RESPOSTA = 512 * 1024
UA = "TavaresDeMeloEmpresas/1.0 (uso interno de Tavares de Melo Advogados; consulta de situacao cadastral)"

# código da situação nos dados abertos da Receita → nome oficial
CODIGOS = {1: "NULA", 2: "ATIVA", 3: "SUSPENSA", 4: "INAPTA", 8: "BAIXADA"}
INATIVAS = {"BAIXADA", "SUSPENSA", "NULA"}


class ReceitaIndisponivel(Exception):
    """Nenhum serviço respondeu (rede, limite de uso, erro 5xx...). NÃO significa 'CNPJ inexistente'."""


class CnpjNaoEncontrado(Exception):
    """O serviço respondeu e o CNPJ não consta na base da Receita."""


@dataclass
class Situacao:
    cnpj: str
    classificacao: str  # ativa | inapta | inativa | desconhecida
    situacao: str  # nome oficial em maiúsculas: ATIVA, INAPTA, BAIXADA, SUSPENSA, NULA
    data_situacao: str | None  # AAAA-MM-DD
    motivo_situacao: str | None
    situacao_especial: str | None
    razao_social: str | None
    nome_fantasia: str | None
    municipio: str | None
    uf: str | None
    data_abertura: str | None
    porte: str | None  # Microempresa | Empresa de Pequeno Porte | Demais (classificação da Receita)
    mei: bool | None  # optante pelo MEI (SIMEI)
    fonte: str
    consultado_em: float

    def to_dict(self) -> dict:
        return asdict(self)


def _sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def classificar(situacao: str | None) -> tuple[str, str]:
    """Devolve (nome oficial, classificação). Aceita 'Ativa', 'ATIVA', 'Baixada', '02'..."""
    s = _sem_acento(str(situacao or "")).strip().upper()
    if s.isdigit():
        s = CODIGOS.get(int(s), s)
    if s == "ATIVA":
        return s, "ativa"
    if s == "INAPTA":
        return s, "inapta"
    if s in INATIVAS:
        return s, "inativa"
    return s or "DESCONHECIDA", "desconhecida"


PORTES = {"ME": "Microempresa", "MICROEMPRESA": "Microempresa", "MICRO EMPRESA": "Microempresa", "01": "Microempresa", "1": "Microempresa",
          "EPP": "Empresa de Pequeno Porte", "EMPRESA DE PEQUENO PORTE": "Empresa de Pequeno Porte", "03": "Empresa de Pequeno Porte",
          "3": "Empresa de Pequeno Porte", "DEMAIS": "Demais", "05": "Demais", "5": "Demais"}


def porte(v) -> str | None:
    """'MICRO EMPRESA', 'Micro Empresa', 'ME', '01' → 'Microempresa'; 'NÃO INFORMADO'/vazio → None."""
    s = " ".join(_sem_acento(str(v or "")).upper().split())
    return PORTES.get(s)


def _sim(v) -> bool | None:
    if isinstance(v, bool):
        return v
    s = _sem_acento(str(v or "")).strip().upper()
    return True if s in ("S", "SIM", "TRUE") else False if s in ("N", "NAO", "FALSE") else None


def _txt(v) -> str | None:
    if v is None:
        return None
    v = str(v).strip()
    return v[:300] or None


def _data(v) -> str | None:
    """'2005-11-03', '03/11/2005' → '2005-11-03'. Qualquer outra coisa → None."""
    v = _txt(v)
    if not v:
        return None
    if len(v) >= 10 and v[4] == "-" and v[7] == "-":
        return v[:10]
    if len(v) == 10 and v[2] == "/" and v[5] == "/":
        return f"{v[6:]}-{v[3:5]}-{v[:2]}"
    return None


# ───────── Adaptadores de cada serviço ─────────
def _brasilapi(cnpj: str, d: dict) -> Situacao:
    nome, cls = classificar(d.get("descricao_situacao_cadastral") or d.get("situacao_cadastral"))
    return Situacao(cnpj, cls, nome, _data(d.get("data_situacao_cadastral")), _txt(d.get("descricao_motivo_situacao_cadastral")),
                    _txt(d.get("situacao_especial")), _txt(d.get("razao_social")), _txt(d.get("nome_fantasia")),
                    _txt(d.get("municipio")), _txt(d.get("uf")), _data(d.get("data_inicio_atividade")),
                    porte(d.get("porte")) or porte(d.get("codigo_porte")), _sim(d.get("opcao_pelo_mei")), "BrasilAPI", 0)


def _receitaws(cnpj: str, d: dict) -> Situacao:
    if str(d.get("status", "")).upper() == "ERROR":
        msg = _sem_acento(str(d.get("message", ""))).lower()
        if "invalido" in msg or "nao encontrado" in msg or "rejeitado" in msg:
            raise CnpjNaoEncontrado()
        raise ReceitaIndisponivel("ReceitaWS: " + str(d.get("message", "erro"))[:100])
    nome, cls = classificar(d.get("situacao"))
    return Situacao(cnpj, cls, nome, _data(d.get("data_situacao")), _txt(d.get("motivo_situacao")),
                    _txt(d.get("situacao_especial")), _txt(d.get("nome")), _txt(d.get("fantasia")),
                    _txt(d.get("municipio")), _txt(d.get("uf")), _data(d.get("abertura")), porte(d.get("porte")),
                    _sim(simei.get("optante")) if isinstance(simei := d.get("simei"), dict) else None, "ReceitaWS", 0)


def _cnpjws(cnpj: str, d: dict) -> Situacao:
    e = d.get("estabelecimento") if isinstance(d.get("estabelecimento"), dict) else {}
    motivo = e.get("motivo_situacao_cadastral")
    cidade, estado = e.get("cidade"), e.get("estado")
    p, simples = d.get("porte"), d.get("simples")
    nome, cls = classificar(e.get("situacao_cadastral"))
    return Situacao(cnpj, cls, nome, _data(e.get("data_situacao_cadastral")),
                    _txt(motivo.get("descricao") if isinstance(motivo, dict) else motivo), _txt(e.get("situacao_especial")),
                    _txt(d.get("razao_social")), _txt(e.get("nome_fantasia")),
                    _txt(cidade.get("nome") if isinstance(cidade, dict) else cidade),
                    _txt(estado.get("sigla") if isinstance(estado, dict) else estado), _data(e.get("data_inicio_atividade")),
                    porte(p.get("id") or p.get("descricao")) if isinstance(p, dict) else porte(p),
                    _sim(simples.get("mei")) if isinstance(simples, dict) else None, "CNPJ.ws", 0)


PROVEDORES = {
    "brasilapi": ("https://brasilapi.com.br/api/cnpj/v1/{cnpj}", _brasilapi),
    "receitaws": ("https://receitaws.com.br/v1/cnpj/{cnpj}", _receitaws),
    "cnpjws": ("https://publica.cnpj.ws/cnpj/{cnpj}", _cnpjws),
}


class ConsultaReceita:
    def __init__(self, provedores: list[str] | None = None, timeout: float = 8.0, cache_segundos: float = 600.0,
                 abrir=None, relogio=time.time):
        self.provedores = [p for p in (provedores or list(PROVEDORES)) if p in PROVEDORES]
        self.timeout = timeout
        self.cache_segundos = cache_segundos
        self._abrir = abrir or urllib.request.build_opener(_SemRedirect).open
        self._clock = relogio
        # cache por CNPJ da situação cadastral na Receita: dado PÚBLICO (mesma resposta para qualquer sindicato), sem sindicato na chave de propósito
        self._cache: dict[str, Situacao] = {}
        self._lock = threading.Lock()

    def _baixar(self, url: str) -> dict:
        try:
            validar_destino(url)
        except (GeocoderConfigInvalida, GeocoderIndisponivel) as e:
            raise ReceitaIndisponivel(str(e))
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        try:
            with self._abrir(req, timeout=self.timeout) as r:
                corpo = r.read(MAX_RESPOSTA + 1)
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):  # o serviço afirma que o CNPJ não existe na base
                raise CnpjNaoEncontrado()
            raise ReceitaIndisponivel(f"erro {e.code}")
        except (urllib.error.URLError, TimeoutError, OSError):
            raise ReceitaIndisponivel("sem conexão")
        if len(corpo) > MAX_RESPOSTA:
            raise ReceitaIndisponivel("resposta grande demais")
        try:
            dados = json.loads(corpo)
        except ValueError:
            raise ReceitaIndisponivel("resposta inválida")
        if not isinstance(dados, dict):
            raise ReceitaIndisponivel("resposta inesperada")
        return dados

    def consultar(self, cnpj: str, usar_cache: bool = True) -> Situacao:
        """`cnpj` precisa estar normalizado (14 dígitos, DV válido) — o router garante isso."""
        if not (len(cnpj) == 14 and cnpj.isdigit()):
            raise ValueError("CNPJ deve estar normalizado.")
        agora = self._clock()
        if usar_cache:
            with self._lock:
                c = self._cache.get(cnpj)
                if c and agora - c.consultado_em < self.cache_segundos:
                    return c
        nao_encontrado = 0
        for nome in self.provedores:
            modelo, adaptar = PROVEDORES[nome]
            try:
                s = adaptar(cnpj, self._baixar(modelo.format(cnpj=cnpj)))
            except CnpjNaoEncontrado:
                nao_encontrado += 1
                continue
            except ReceitaIndisponivel:
                continue
            except (AttributeError, TypeError, ValueError, KeyError):
                continue  # formato inesperado de um serviço: tenta o próximo
            if s.classificacao == "desconhecida" and s.situacao == "DESCONHECIDA":
                continue  # resposta sem a situação: não serve
            s.consultado_em = agora
            with self._lock:
                if len(self._cache) > 2000:
                    self._cache.clear()
                self._cache[cnpj] = s
            return s
        if nao_encontrado:
            raise CnpjNaoEncontrado()
        raise ReceitaIndisponivel("Nenhum serviço de consulta respondeu.")


_instancia: ConsultaReceita | None = None


def get_consulta() -> ConsultaReceita:
    global _instancia
    if _instancia is None:
        from app.config import get_settings
        s = get_settings()
        _instancia = ConsultaReceita([p.strip().lower() for p in s.receita_provedores.split(",") if p.strip()],
                                     cache_segundos=s.receita_cache_segundos)
    return _instancia
