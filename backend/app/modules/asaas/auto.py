"""Conferência AUTOMÁTICA com o Asaas em segundo plano: percorre TODAS as contas ativas (uma por sindicato), uma de cada vez,
baixando clientes e cobranças pela API e reprocessando eventos de webhook que falharam. É o que mantém os boletos atualizados
mesmo quando o servidor não é alcançável pelo Asaas. Cada conta tem o seu intervalo (`sync_auto_minutos`, 0 = desligado) e uma
conta com problema (chave inválida, Asaas fora do ar) NUNCA impede as demais: o erro fica em asaas_falhas do sindicato e em
asaas_contas.ultimo_erro, sem a chave."""
import logging
import threading
import time

from sqlalchemy import text

from app.db import get_engine
from app.modules.asaas import client as ac
from app.modules.asaas import service as svc
from app.modules.sindicatos import contas

log = logging.getLogger("asaas")
MINIMO_MINUTOS = 5  # a cadência do laço nunca é menor que isso


class ConferenciaAutomatica:
    def __init__(self):
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self._ultima: dict[int, float] = {}  # sindicato_id -> instante (monotônico) da última conferência

    @property
    def ativo(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def iniciar(self) -> None:
        if self.ativo:
            return
        self._parar.clear()
        self._thread = threading.Thread(target=self._loop, name="asaas-automatico", daemon=True)
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()
        if self._thread:
            self._thread.join(timeout=15)
        self._thread = None

    @staticmethod
    def _contas_ativas(engine) -> list[tuple[int, int]]:
        with engine.connect() as db:
            return [(r[0], r[1]) for r in db.execute(text(
                "SELECT c.sindicato_id, c.sync_auto_minutos FROM asaas_contas c JOIN sindicatos s ON s.id = c.sindicato_id "
                "WHERE c.ativa = 1 AND s.ativo = 1 AND c.sync_auto_minutos > 0 ORDER BY c.sindicato_id"))]

    def intervalo_segundos(self, engine=None) -> float:
        """Cadência do laço: o MENOR intervalo configurado entre as contas (com piso de 5 min); sem contas, confere a cada 5 min."""
        mins = [m for _, m in self._contas_ativas(engine or get_engine())]
        return max(min(mins) if mins else MINIMO_MINUTOS, MINIMO_MINUTOS) * 60.0

    def rodar_uma_vez(self, engine=None, forcar: bool = False) -> dict[int, str]:
        """Uma passada por todas as contas ativas, em sequência. Devolve {sindicato_id: 'ok'|'erro'|'ocupada'} das que rodaram."""
        engine = engine or get_engine()
        resultado: dict[int, str] = {}
        for sid, minutos in self._contas_ativas(engine):
            if self._parar.is_set():
                break
            agora = time.monotonic()
            if not forcar and sid in self._ultima and agora - self._ultima[sid] < minutos * 60:
                continue
            self._ultima[sid] = agora
            resultado[sid] = self._conta(engine, sid)
        return resultado

    def _conta(self, engine, sid: int) -> str:
        """Confere UMA conta; qualquer falha fica registrada nela e não sobe."""
        erro: str | None = None
        try:
            cli = ac.get_asaas(sid)
            rid = svc.executar_sincronizacao(engine, sid, cli, "completa", "automatica", None)
            if rid is None:
                return "ocupada"
            with engine.connect() as db:
                r = db.execute(text("SELECT situacao, erro FROM asaas_sincronizacoes WHERE id = :i AND sindicato_id = :s"), {"i": rid, "s": sid}).first()
            if r and r[0] in ("erro", "parcial"):
                erro = r[1] or "falha na conferência automática"
        except ac.AsaasNaoConfigurado as e:
            erro = str(e)
            self._registrar_falha(engine, sid, e)
        except Exception as e:  # nosec B110 - a thread nunca morre; o erro vai para o log (sem detalhes que possam conter segredo)
            log.exception("falha na conferência automática com o Asaas (sindicato %s)", sid)
            erro = f"Falha inesperada ({type(e).__name__})."
            self._registrar_falha(engine, sid, Exception(erro))
        try:
            with engine.begin() as db:
                contas.marcar_validacao(db, sid, erro)
        except Exception:  # nosec B110
            log.exception("não foi possível gravar o resultado da conferência (sindicato %s)", sid)
        return "erro" if erro else "ok"

    @staticmethod
    def _registrar_falha(engine, sid: int, e: Exception) -> None:
        try:
            with engine.connect() as db:
                svc.falha(db, sid, "sync_automatica", e)
        except Exception:  # nosec B110
            pass

    def _loop(self) -> None:
        self._parar.wait(30)  # deixa o servidor terminar de subir
        while not self._parar.is_set():
            espera = float(MINIMO_MINUTOS * 60)
            try:
                self.rodar_uma_vez()
                espera = self.intervalo_segundos()
            except Exception:  # nosec B110 - a thread nunca morre
                log.exception("falha no laço de conferência automática com o Asaas")
            self._parar.wait(espera)


auto_asaas = ConferenciaAutomatica()
