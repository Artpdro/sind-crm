"""Conferência AUTOMÁTICA com o Asaas em segundo plano: baixa clientes e cobranças pela API a cada N minutos e reprocessa
eventos de webhook que falharam. É o que mantém os boletos atualizados mesmo quando o computador não é alcançável pelo
Asaas (webhook precisa de endereço público). Só roda com a chave configurada."""
import logging
import threading

from app.config import get_settings
from app.db import get_engine
from app.modules.asaas import client as ac
from app.modules.asaas import service as svc

log = logging.getLogger("asaas")


class ConferenciaAutomatica:
    def __init__(self):
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def ativo(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def iniciar(self) -> None:
        if self.ativo or get_settings().asaas_sync_auto_minutos <= 0:
            return
        self._parar.clear()
        self._thread = threading.Thread(target=self._loop, name="asaas-automatico", daemon=True)
        self._thread.start()

    def parar(self) -> None:
        self._parar.set()
        if self._thread:
            self._thread.join(timeout=15)
        self._thread = None

    def _loop(self) -> None:
        self._parar.wait(30)  # deixa o servidor terminar de subir
        while not self._parar.is_set():
            minutos = max(get_settings().asaas_sync_auto_minutos, 5)
            if ac.configurado():
                try:
                    svc.executar_sincronizacao(get_engine(), ac.get_asaas(), "completa", "automatica", None)
                except Exception:  # nosec B110 - a thread nunca morre; o erro vai para o log
                    log.exception("falha na conferência automática com o Asaas")
            self._parar.wait(minutos * 60)


auto_asaas = ConferenciaAutomatica()
