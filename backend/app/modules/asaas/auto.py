"""Conferência AUTOMÁTICA com o Asaas em segundo plano: baixa clientes e cobranças pela API e reprocessa eventos de webhook
que falharam. É o que mantém os boletos atualizados mesmo quando o servidor não é alcançável pelo Asaas. O intervalo é o da conta
(`sync_auto_minutos`, 0 = desligado). Uma falha (chave inválida, Asaas fora do ar) NUNCA derruba a thread: o erro fica em
asaas_falhas e em asaas_contas.ultimo_erro, sem a chave."""
import logging
import threading
import time

from sqlalchemy import text

from app.db import get_engine
from app.modules.asaas import client as ac
from app.modules.asaas import conta as contas
from app.modules.asaas import service as svc

log = logging.getLogger("asaas")
MINIMO_MINUTOS = 5  # a cadência do laço nunca é menor que isso


class ConferenciaAutomatica:
    def __init__(self):
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self._ultima: float | None = None  # instante (monotônico) da última conferência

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
    def _minutos(engine) -> int | None:
        """Intervalo configurado da conta ativa (None = sem conta ativa ou conferência desligada)."""
        with engine.connect() as db:
            m = db.execute(text("SELECT sync_auto_minutos FROM asaas_contas WHERE id = 1 AND ativa = 1")).scalar_one_or_none()
        return m if m and m > 0 else None

    def intervalo_segundos(self, engine=None) -> float:
        """Cadência do laço: o intervalo da conta (com piso de 5 min); sem conta, confere a cada 5 min."""
        m = self._minutos(engine or get_engine())
        return max(m or MINIMO_MINUTOS, MINIMO_MINUTOS) * 60.0

    def rodar_uma_vez(self, engine=None, forcar: bool = False) -> str | None:
        """Uma passada. Devolve 'ok' | 'erro' | 'ocupada', ou None se não havia o que rodar (sem conta ativa, desligada ou fora do prazo)."""
        engine = engine or get_engine()
        minutos = self._minutos(engine)
        if minutos is None or self._parar.is_set():
            return None
        agora = time.monotonic()
        if not forcar and self._ultima is not None and agora - self._ultima < minutos * 60:
            return None
        self._ultima = agora
        return self._conta(engine)

    def _conta(self, engine) -> str:
        """Confere a conta; qualquer falha fica registrada nela e não sobe."""
        erro: str | None = None
        try:
            cli = ac.get_asaas()
            rid = svc.executar_sincronizacao(engine, cli, "completa", "automatica", None)
            if rid is None:
                return "ocupada"
            with engine.connect() as db:
                r = db.execute(text("SELECT situacao, erro FROM asaas_sincronizacoes WHERE id = :i"), {"i": rid}).first()
            if r and r[0] in ("erro", "parcial"):
                erro = r[1] or "falha na conferência automática"
        except ac.AsaasNaoConfigurado as e:
            erro = str(e)
            self._registrar_falha(engine, e)
        except Exception as e:  # nosec B110 - a thread nunca morre; o erro vai para o log (sem detalhes que possam conter segredo)
            log.exception("falha na conferência automática com o Asaas")
            erro = f"Falha inesperada ({type(e).__name__})."
            self._registrar_falha(engine, Exception(erro))
        try:
            with engine.begin() as db:
                contas.marcar_validacao(db, erro)
        except Exception:  # nosec B110
            log.exception("não foi possível gravar o resultado da conferência")
        return "erro" if erro else "ok"

    @staticmethod
    def _registrar_falha(engine, e: Exception) -> None:
        try:
            with engine.connect() as db:
                svc.falha(db, "sync_automatica", e)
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
