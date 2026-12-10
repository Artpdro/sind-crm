import { useState, type ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { useAuth, podeEscrever, ROTULO_PERFIL } from "./auth";
import logo from "./assets/logo.png";
import logoBranca from "./assets/logo-branca.png";



export default function Layout({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  return (
    <div className="shell">
      <header className={user ? "topbar" : "topbar sem-menu"}>
        <div className="container topbar-in">
          <Link to="/" className="brand" aria-label="Tavares de Melo — início">
            <img src={logo} alt="Tavares de Melo Advogados Associados" width={212} height={54} />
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
                {podeEscrever(user) && <NavLink to="/empresas/nova" end={false} onClick={() => setOpen(false)}>Cadastrar</NavLink>}
                {podeEscrever(user) && <NavLink to="/localizacao" end={false} onClick={() => setOpen(false)}>Localização</NavLink>}
                {user.role === "admin" && <NavLink to="/importar" end={false} onClick={() => setOpen(false)}>Importar</NavLink>}
                {user.role === "admin" && <NavLink to="/asaas" end={false} onClick={() => setOpen(false)}>Asaas</NavLink>}
                {user.role === "admin" && <NavLink to="/usuarios" end={false} onClick={() => setOpen(false)}>Usuários</NavLink>}
                {user.role === "admin" && <NavLink to="/cadastros" end={false} onClick={() => setOpen(false)}>Cadastros</NavLink>}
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
          <div><img src={logoBranca} alt="Tavares de Melo Advogados Associados" width={236} height={60} /></div>
          <div className="footer-id">
            <strong>Tavares de Melo Advogados Associados - 40.683.169/0001-08</strong>
            <span>Feito por Arthur Pedro, CNPJ: 64.720.529/0001-62</span>
          </div>
        </div>
      </footer>
    </div>
  );
}
