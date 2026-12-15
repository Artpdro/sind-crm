"""Inicia o sistema para uso local (chamado pelo INICIAR.bat; também funciona em Linux/Mac: python -m scripts.iniciar).

1. cria o .env com configuração local na primeira vez (nunca altera um .env existente);
2. cria/atualiza o banco (nunca apaga dados);
3. se não houver administrador, pede para criar um;
4. sobe o servidor e abre o navegador em http://localhost:PORTA (as telas são servidas pelo próprio servidor).

Variáveis opcionais no .env: PORTA (padrão 8000), ACESSO_REDE=true (deixa outros computadores da rede acessarem),
ABRIR_NAVEGADOR=false."""
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
DIST = BACKEND.parent / "frontend" / "dist"

ENV_LOCAL = """# Configuração para uso LOCAL (gerada pelo INICIAR na primeira execução; pode editar).
# Modelo completo com todas as opções: .env.example
APP_ENV=development
DATABASE_URL=sqlite:///./data/sindnorte.db
# o sistema roda em http://localhost (sem HTTPS), então o cookie não pode exigir HTTPS
COOKIE_SECURE=false
ALLOWED_ORIGINS=http://localhost:{porta},http://127.0.0.1:{porta}
FRONTEND_BASE_URL=http://localhost:{porta}
PORTA={porta}
# true = outros computadores da mesma rede podem acessar pelo IP desta máquina
ACESSO_REDE=false
ABRIR_NAVEGADOR=true
# e-mail de contato exigido pelo OpenStreetMap para localizar endereços no mapa (recomendado preencher)
GEOCODER_EMAIL=
"""


def _ler_env(caminho: Path) -> dict:
    vals = {}
    if caminho.exists():
        for linha in caminho.read_text(encoding="utf-8", errors="replace").splitlines():
            linha = linha.strip()
            if linha and not linha.startswith("#") and "=" in linha:
                k, v = linha.split("=", 1)
                v = v.split(" #", 1)[0].strip().strip('"').strip("'")
                vals[k.strip().upper()] = v
    return vals


def _sim(v: str | None, padrao: bool) -> bool:
    return padrao if v in (None, "") else v.strip().lower() in ("1", "true", "sim", "s", "yes")


def _porta_livre(host: str, porta: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, porta))
            return True
        except OSError:
            return False


def _ja_rodando(porta: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{porta}/api/health", timeout=2) as r:  # nosec B310 - localhost fixo
            return r.status == 200
    except Exception:  # nosec B110
        return False


def _ip_da_rede() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # não envia nada; só descobre a interface de saída
            return s.getsockname()[0]
    except OSError:
        return None


def _abrir_quando_pronto(url: str, porta: int) -> None:
    for _ in range(120):
        if _ja_rodando(porta):
            webbrowser.open(url)
            return
        time.sleep(0.5)


def main() -> None:
    os.chdir(BACKEND)  # .env, data/ e caminhos relativos são sempre da pasta backend
    env = BACKEND / ".env"
    if not env.exists():
        env.write_text(ENV_LOCAL.format(porta=8000), encoding="utf-8")
        print("Arquivo de configuração criado: backend\\.env")
    cfg = _ler_env(env)
    try:
        porta = int(cfg.get("PORTA") or 8000)
    except ValueError:
        sys.exit("PORTA no .env deve ser um número (ex.: 8000).")
    rede = _sim(cfg.get("ACESSO_REDE"), False)
    host = "0.0.0.0" if rede else "127.0.0.1"  # nosec B104 - só com ACESSO_REDE=true, escolha explícita do usuário
    url = f"http://localhost:{porta}"

    if not (DIST / "index.html").exists():
        print("AVISO: as telas (frontend/dist) não foram encontradas. Gere com 'npm run build' na pasta frontend.")

    if _ja_rodando(porta):
        print(f"O sistema já está rodando. Abrindo {url}")
        webbrowser.open(url)
        return
    if not _porta_livre(host, porta):
        sys.exit(f"A porta {porta} está ocupada por outro programa. Mude PORTA no arquivo backend\\.env (ex.: PORTA=8010).")

    if rede:
        ip = _ip_da_rede()
        origens = {o.strip() for o in (cfg.get("ALLOWED_ORIGINS") or "").split(",") if o.strip()}
        if ip:
            origens.add(f"http://{ip}:{porta}")
        os.environ["ALLOWED_ORIGINS"] = ",".join(sorted(origens))

    from app.db import get_engine
    from app.schema import init_db
    init_db(get_engine())
    from scripts.usuarios import primeiro_admin
    primeiro_admin()

    print("=" * 70)
    print(f"  Sistema Tavares de Melo rodando em  {url}")
    if rede and (ip := _ip_da_rede()):
        print(f"  Outros computadores da rede:  http://{ip}:{porta}")
    print("  Para DESLIGAR: feche esta janela (ou aperte Ctrl+C).")
    print("  Usuários: use o USUARIOS.bat (com o sistema ligado ou desligado).")
    print("=" * 70)
    if _sim(cfg.get("ABRIR_NAVEGADOR"), True):
        threading.Thread(target=_abrir_quando_pronto, args=(url, porta), daemon=True).start()

    import uvicorn
    uvicorn.run("app.main:app", host=host, port=porta, log_level="warning", proxy_headers=False)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nSistema desligado.")
