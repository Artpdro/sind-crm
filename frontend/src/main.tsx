import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import Layout from "./Layout";
import Cadastros from "./pages/Cadastros";
import Usuarios from "./pages/Usuarios";
import ChangePassword from "./pages/ChangePassword";
import Consultar from "./pages/Consultar";
import EmpresaForm from "./pages/EmpresaForm";
import EmpresaPerfil from "./pages/EmpresaPerfil";
import Empresas from "./pages/Empresas";
import Grupos from "./pages/Grupos";
import Asaas from "./pages/Asaas";
import Home from "./pages/Home";
import Importar from "./pages/Importar";
import Localizacao from "./pages/Localizacao";
import Mapa from "./pages/Mapa";
import Relatorios from "./pages/Relatorios";
import Login from "./pages/Login";
import Sindicatos from "./pages/Sindicatos";
import { ForgotPassword, ResetPassword } from "./pages/Reset";
import "@fontsource-variable/montserrat";
import "@fontsource/cinzel/500.css";
import "@fontsource/cinzel/600.css";
import "leaflet/dist/leaflet.css";
import "leaflet.markercluster/dist/MarkerCluster.css";
import "leaflet.markercluster/dist/MarkerCluster.Default.css";
import "./styles.css";

// A proteção real é no backend; isto só evita mostrar telas que a API recusaria.
function Protected({ children }: { children: React.ReactElement }) {
  const { user, loading } = useAuth();
  if (loading) return <p className="muted">Carregando…</p>;
  if (!user) return <Navigate to="/login" replace />;
  if (user.must_change_password) return <Navigate to="/trocar-senha" replace />;
  return children;
}
// Telas só para quem pode escrever / para admin (o backend valida de qualquer forma).
function Role({ roles, children }: { roles: string[]; children: React.ReactElement }) {
  const { user } = useAuth();
  // "admin" vale também para o superadmin; "superadmin" é só dele.
  const ok = !!user && (roles.includes(user.role) || (user.role === "superadmin" && roles.includes("admin")));
  return ok ? children : <Navigate to="/" replace />;
}
// Telas de dados do sindicato: o superadmin precisa ter escolhido um sindicato (senão a API responderia 409).
function ComSindicato({ children }: { children: React.ReactElement }) {
  const { user } = useAuth();
  return user?.role === "superadmin" && !user.sindicato ? <Navigate to="/sindicatos" replace /> : children;
}
function NeedsSession({ children }: { children: React.ReactElement }) {
  const { user, loading } = useAuth();
  if (loading) return <p className="muted">Carregando…</p>;
  return user ? children : <Navigate to="/login" replace />;
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <Layout>
          <Routes>
            <Route path="/login" element={<Login />} />
            <Route path="/esqueci-senha" element={<ForgotPassword />} />
            <Route path="/redefinir-senha" element={<ResetPassword />} />
            <Route path="/trocar-senha" element={<NeedsSession><ChangePassword /></NeedsSession>} />
            <Route path="/" element={<Protected><ComSindicato><Home /></ComSindicato></Protected>} />
            <Route path="/empresas" element={<Protected><ComSindicato><Empresas /></ComSindicato></Protected>} />
            <Route path="/empresas/nova" element={<Protected><ComSindicato><Role roles={["admin"]}><EmpresaForm /></Role></ComSindicato></Protected>} />
            <Route path="/empresas/:id" element={<Protected><ComSindicato><EmpresaPerfil /></ComSindicato></Protected>} />
            <Route path="/empresas/:id/editar" element={<Protected><ComSindicato><Role roles={["admin"]}><EmpresaForm /></Role></ComSindicato></Protected>} />
            <Route path="/consultar" element={<Protected><ComSindicato><Consultar /></ComSindicato></Protected>} />
            <Route path="/importar" element={<Protected><ComSindicato><Role roles={["admin"]}><Importar /></Role></ComSindicato></Protected>} />
            <Route path="/mapa" element={<Protected><ComSindicato><Mapa /></ComSindicato></Protected>} />
            <Route path="/grupos" element={<Protected><ComSindicato><Grupos /></ComSindicato></Protected>} />
            <Route path="/relatorios" element={<Protected><ComSindicato><Relatorios /></ComSindicato></Protected>} />
            <Route path="/localizacao" element={<Protected><ComSindicato><Role roles={["admin"]}><Localizacao /></Role></ComSindicato></Protected>} />
            <Route path="/sindicatos" element={<Protected><Role roles={["superadmin"]}><Sindicatos /></Role></Protected>} />
            <Route path="/usuarios" element={<Protected><Role roles={["admin"]}><Usuarios /></Role></Protected>} />
            <Route path="/cadastros" element={<Protected><ComSindicato><Role roles={["admin"]}><Cadastros /></Role></ComSindicato></Protected>} />
            <Route path="/asaas" element={<Protected><ComSindicato><Role roles={["admin"]}><Asaas /></Role></ComSindicato></Protected>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Layout>
      </AuthProvider>
    </BrowserRouter>
  </React.StrictMode>,
);
