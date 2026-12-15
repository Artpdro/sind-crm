import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { api } from "./api";
import { ehAdmin, ehSuper, podeEscrever, ROTULO_PERFIL, useAuth, type Sindicato } from "./auth";
import logo from "./assets/logo.png";
import logoBranca from "./assets/logo-branca.png";



/** Superadmin: escolhe em qual sindicato trabalha. Trocar recarrega a página inteira (nada do sindicato anterior fica na tela). */
function SeletorSindicato() {
  const { user } = useAuth();
  const [lista, setLista] = useState<Sindicato[]>([]); const [erro, setErro] = useState("");
  useEffect(() => { api<{ sindicatos: Sindicato[] }>("/api/sessao/sindicatos").then((r) => setLista(r.sindicatos)).catch(() => setLista([])); }, []);
  async function trocar(id: string) {
    setErro("");
    try { await api("/api/sessao/sindicato", { method: "POST", body: { sindicato_id: Number(id) } }); window.location.assign("/"); }
    catch { setErro("Não foi possível trocar de sindicato."); }
  }
  return (
    <label className="seletor-sindicato">Sindicato
      <select value={user?.sindicato?.id ?? ""} onChange={(e) => void trocar(e.target.value)} aria-label="Sindicato em que você está trabalhando">
        {!user?.sindicato && <option value="">Escolha um sindicato…</option>}
        {lista.map((s) => <option key={s.id} value={s.id}>{s.nome}</option>)}
      </select>{erro && <span className="error"> {erro}</span>}
    </label>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  return (
    <div className="shell">
      <header className={user ? "topbar" : "topbar sem-menu"}>
        <div className="container topbar-in">
          <Link to="/" className="brand" aria-label="Sindnorte PE — início">
            <img src={logo} alt="Sindnorte PE" width={198} height={50} />
          </Link>
          {user && (
            <>
              <button className="menu-btn" aria-expanded={open} aria-controls="menu" onClick={() => setOpen(!open)}>
                {open ? "Fechar" : "Menu"}
              </button>
              <nav id="menu" className={open ? "menu open" : "menu"}>
                <NavLink to="/" end={true} onClick={() => setOpen(false)}>Início</NavLink>
                <NavLink to="/empresas" end={true} onClick={() => setOpen(false)}>Empresas</NavLink>
                <NavLink to="/grupos" end={false} onClick={() => setOpen(false)}>Grupos</NavLink>
                <NavLink to="/mapa" end={false} onClick={() => setOpen(false)}>Mapa</NavLink>
                <NavLink to="/consultar" end={false} onClick={() => setOpen(false)}>Consultar</NavLink>
                <NavLink to="/relatorios" end={false} onClick={() => setOpen(false)}>Relatórios</NavLink>
                {podeEscrever(user) && <NavLink to="/localizacao" end={false} onClick={() => setOpen(false)}>Localização</NavLink>}
                {ehAdmin(user) && <NavLink to="/importar" end={false} onClick={() => setOpen(false)}>Importar</NavLink>}
                {ehAdmin(user) && <NavLink to="/asaas" end={false} onClick={() => setOpen(false)}>Asaas</NavLink>}
                {ehSuper(user) && <NavLink to="/sindicatos" end={false} onClick={() => setOpen(false)}>Sindicatos</NavLink>}
                {ehAdmin(user) && <NavLink to="/usuarios" end={false} onClick={() => setOpen(false)}>Usuários</NavLink>}
                {ehAdmin(user) && <NavLink to="/cadastros" end={false} onClick={() => setOpen(false)}>Cadastros</NavLink>}
                {ehSuper(user) ? <SeletorSindicato /> : user.sindicato && <span className="sindicato-ativo">{user.sindicato.nome}</span>}
                <span className="who"><strong>{user.username}</strong><br />{ROTULO_PERFIL[user.role]}</span>
                <button className="btn btn-ghost" onClick={async () => { await logout(); nav("/login"); }}>Sair</button>
              </nav>
            </>
          )}
        </div>
      </header>
      <main className="container main">{children}</main>
      <footer className="footer">
        <div className="container footer-in">
          <div><img src={logoBranca} alt="Sindnorte PE" width={236} height={60} /></div>
          <div className="footer-id">
            <strong>Sindnorte PE — Sindicato Empresarial do Sistema Comércio</strong>
            <span>CNC · Fecomércio · Sesc · Senac</span>
            <span>Feito por Arthur Pedro, CNPJ: 64.720.529/0001-62</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
