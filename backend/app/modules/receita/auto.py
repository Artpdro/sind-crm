"""Verificação AUTOMÁTICA na Receita em segundo plano: toda empresa cadastrada ou importada (ou com CNPJ alterado) entra
como 'pendente' e tem a situação cadastral e o porte consultados sozinhos, sem travar o cadastro nem a importação.

Ritmo moderado (RECEITA_INTERVALO, padrão 1,5 s entre consultas) porque os serviços gratuitos limitam o uso; se todos
estiverem fora ou no limite, espera alguns minutos antes de tentar de novo (as empresas continuam na fila)."""
import logging
import threading

from app.config import get_settings
from app.db import get_engine
from app.modules.receita import service as svc
from app.modules.receita.client import ConsultaReceita, get_consulta

log = logging.getLogger("receita")
LOTE = 10
ESPERA_SERVICO_FORA = 300.0
ESPERA_ERRO = 60.0


class VerificacaoAutomatica:
    def __init__(self):
        self._acordar = threading.Event()
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        self.intervalo_vazio = 15.0
        self.intervalo_consulta = 1.5
        self.espera_extra = 0.0
        self._consulta: ConsultaReceita | None = None

    @property
    def ativo(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def iniciar(self, consulta: ConsultaReceita | None = None) -> None:
        if self.ativo:
            return
        s = get_settings()
        self.intervalo_consulta = s.receita_intervalo
        self._consulta = consulta
        self._parar.clear()
        self._acordar.set()  # já começa pela fila (empresas importadas antes, por exemplo)
        self._thread = threading.Thread(target=self._loop, name="receita-automatica", daemon=True)
        self._thread.start()

    def acordar(self) -> None:
        """Chamado depois de gravar empresa nova/importada. Sem custo se a verificação automática estiver desligada."""
        self._acordar.set()

    def parar(self) -> None:
        self._parar.set()
        self._acordar.set()
        if self._thread:
            self._thread.join(timeout=15)
        self._thread = None

    def rodada(self, esperar=None) -> int:
        """Processa até LOTE pendentes. Retorna quantas foram resolvidas. Para no primeiro 'serviço indisponível'."""
        esperar = esperar or self._parar.wait
        consulta = self._consulta or get_consulta()
        feitas = 0
        with get_engine().connect() as db:
            lista = svc.pendentes(db, LOTE)
            for i, (eid, sid, cnpj) in enumerate(lista):
                if self._parar.is_set():
                    break
                if i and cnpj:
                    esperar(self.intervalo_consulta)
                r = svc.verificar(db, sid, consulta, eid, cnpj)
                db.commit()
                if r == "indisponivel":
                    self.espera_extra = ESPERA_SERVICO_FORA
                    log.warning("consulta à Receita indisponível; nova tentativa em %.0f s", ESPERA_SERVICO_FORA)
                    break
                feitas += 1
        return feitas

    def _loop(self) -> None:
        while not self._parar.is_set():
            n, espera = 0, None
            try:
                n = self.rodada()
            except Exception:  # nosec B110 - a thread nunca pode morrer; o erro vai para o log do servidor
                log.exception("falha inesperada na verificação automática da Receita")
                espera = ESPERA_ERRO
            if self._parar.is_set():
                break
            if espera or self.espera_extra:
                self._parar.wait(espera or self.espera_extra)
                self.espera_extra = 0.0
            elif n == 0:
                self._acordar.wait(self.intervalo_vazio)
                self._acordar.clear()
            else:
                self._parar.wait(self.intervalo_consulta)


auto_receita = VerificacaoAutomatica()
