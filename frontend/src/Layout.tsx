import { useState, type ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { ehAdmin, ehSuper, podeEscrever, ROTULO_PERFIL, useAuth } from "./auth";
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
                {ehSuper(user) && <NavLink to="/configuracoes" end={false} onClick={() => setOpen(false)}>Configurações</NavLink>}
                {ehAdmin(user) && <NavLink to="/usuarios" end={false} onClick={() => setOpen(false)}>Usuários</NavLink>}
                {ehAdmin(user) && <NavLink to="/cadastros" end={false} onClick={() => setOpen(false)}>Cadastros</NavLink>}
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
