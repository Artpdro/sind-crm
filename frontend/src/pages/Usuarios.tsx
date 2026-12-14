import { useCallback, useEffect, useState, type FormEvent } from "react";
import { api, ApiError } from "../api";
import { ehSuper, ROTULO_PERFIL, useAuth } from "../auth";
import { dataBr } from "../lib-financeiro";

type U = { id: number; username: string; email: string | null; full_name: string | null; role: "superadmin" | "admin" | "comum"; sindicato_id: number | null; sindicato_nome: string | null; is_active: boolean; must_change_password: boolean; last_login_at: string | null };

export default function Usuarios() {
  const { user } = useAuth();
  const sou = ehSuper(user);
  const [sinds, setSinds] = useState<{ id: number; nome: string; ativo: boolean }[]>([]);
  useEffect(() => { if (sou) api<{ id: number; nome: string; ativo: boolean }[]>("/api/sindicatos").then(setSinds).catch(() => setSinds([])); }, [sou]);
  const [lista, setLista] = useState<U[]>([]); const [err, setErr] = useState(""); const [ok, setOk] = useState("");
  const [f, setF] = useState({ username: "", full_name: "", email: "", role: "comum", password: "", sindicato_id: "" });
  const carregar = useCallback(async () => { try { setLista(await api<U[]>("/api/users")); } catch (e) { setErr((e as Error).message); } }, []);
  useEffect(() => { void carregar(); }, [carregar]);
  async function agir(fn: () => Promise<unknown>, msg: string) {
    setErr(""); setOk("");
    try { await fn(); setOk(msg); await carregar(); } catch (e) { setErr(e instanceof ApiError ? e.message : "Falha de conexão."); }
  }
  const criar = (ev: FormEvent) => { ev.preventDefault(); void agir(async () => {
    await api("/api/users", { method: "POST", body: { username: f.username.trim(), full_name: f.full_name.trim() || undefined, email: f.email.trim() || undefined, role: f.role, password: f.password,
      ...(sou && f.role !== "superadmin" ? { sindicato_id: Number(f.sindicato_id) } : {}) } });
    setF({ username: "", full_name: "", email: "", role: "comum", password: "", sindicato_id: f.sindicato_id });
  }, "Usuário criado. Ele precisará trocar a senha no primeiro acesso."); };
  const perfil = (u: U, role: string) => void agir(() => api(`/api/users/${u.id}`, { method: "PATCH", body: { role } }), `Perfil de ${u.username} alterado.`);
  const mudarSindicato = (u: U, id: string) => void agir(() => api(`/api/users/${u.id}`, { method: "PATCH", body: { sindicato_id: Number(id) } }), `${u.username} agora pertence a outro sindicato (as sessões dele foram encerradas).`);
  const bloquear = (u: U) => void agir(() => api(`/api/users/${u.id}`, { method: "PATCH", body: { is_active: !u.is_active } }), u.is_active ? `${u.username} bloqueado.` : `${u.username} desbloqueado.`);
  const senha = (u: U) => { const s = prompt(`Senha provisória para ${u.username} (mín. 12 caracteres, com letras maiúsculas, minúsculas, número e símbolo). Ele terá de trocá-la ao entrar:`); if (s) void agir(() => api(`/api/users/${u.id}/senha`, { method: "POST", body: { password: s } }), `Senha provisória definida para ${u.username}.`); };
  const excluir = (u: U) => { if (confirm(`Excluir a conta "${u.username}"? Isto não pode ser desfeito. (Contas com histórico só podem ser bloqueadas.)`)) void agir(() => api(`/api/users/${u.id}`, { method: "DELETE" }), `${u.username} excluído.`); };

  return (
    <section>
      <h1>Usuários</h1>
      <p className="muted">{sou && <><strong>Superadministrador</strong>: gerencia todos os sindicatos, as contas do Asaas e os usuários de qualquer sindicato. </>}<strong>Administrador</strong>: acesso total ao <em>seu</em> sindicato. <strong>Usuário Comum</strong>: consulta, filtra, exporta e registra visitas e observações (com foto opcional); não altera o cadastro das empresas.</p>
      {!sou && user?.sindicato && <p className="muted">Você gerencia os usuários do sindicato <strong>{user.sindicato.nome}</strong>.</p>}
      {err && <p role="alert" className="error">{err}</p>}{ok && <p role="status" className="ok-msg">{ok}</p>}
      <article className="card"><h2>Novo usuário</h2>
        <form className="form-grid" onSubmit={criar}>
          <label>Usuário (login)<input value={f.username} onChange={(e) => setF({ ...f, username: e.target.value })} required minLength={3} maxLength={50} pattern="[A-Za-z0-9._-]+" autoComplete="off" /></label>
          <label>Nome<input value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} maxLength={150} /></label>
          <label>E-mail (opcional)<input type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} maxLength={320} /></label>
          <label>Perfil<select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}><option value="comum">Usuário Comum</option><option value="admin">Administrador</option>{sou && <option value="superadmin">Superadministrador</option>}</select></label>
          {sou && f.role !== "superadmin" && <label>Sindicato<select value={f.sindicato_id} onChange={(e) => setF({ ...f, sindicato_id: e.target.value })} required>
            <option value="">Escolha…</option>{sinds.filter((s) => s.ativo).map((s) => <option key={s.id} value={s.id}>{s.nome}</option>)}</select></label>}
          <label>Senha provisória<input type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} required autoComplete="new-password" /></label>
          <div className="full"><button className="btn btn-primary">Criar usuário</button></div>
        </form></article>
      <article className="card"><div className="table-wrap"><table className="tabela">
        <thead><tr><th>Usuário</th><th>Nome</th>{sou && <th>Sindicato</th>}<th>Perfil</th><th>Situação</th><th>Último acesso</th><th>Ações</th></tr></thead>
        <tbody>{lista.map((u) => (
          <tr key={u.id} className={u.is_active ? "" : "riscada"}>
            <td><strong>{u.username}</strong>{u.id === user?.id && <span className="muted"> (você)</span>}</td>
            <td>{u.full_name || "—"}</td>
            {sou && <td>{u.role === "superadmin" ? <span className="muted">todos</span> :
              <select aria-label={`Sindicato de ${u.username}`} value={u.sindicato_id ?? ""} disabled={u.id === user?.id} onChange={(e) => mudarSindicato(u, e.target.value)}>
                {sinds.map((s) => <option key={s.id} value={s.id} disabled={!s.ativo}>{s.nome}{s.ativo ? "" : " (inativo)"}</option>)}</select>}</td>}
            <td><select aria-label={`Perfil de ${u.username}`} value={u.role} disabled={u.id === user?.id} onChange={(e) => perfil(u, e.target.value)}>
              {Object.entries(ROTULO_PERFIL).filter(([k]) => sou || k !== "superadmin").map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></td>
            <td>{u.is_active ? (u.must_change_password ? "Ativo (troca de senha pendente)" : "Ativo") : "Bloqueado"}</td>
            <td>{u.last_login_at ? dataBr(u.last_login_at) : "nunca"}</td>
            <td className="acoes">
              {u.id !== user?.id && <button type="button" className="btn-link" onClick={() => bloquear(u)}>{u.is_active ? "Bloquear" : "Desbloquear"}</button>}
              <button type="button" className="btn-link" onClick={() => senha(u)}>Redefinir senha</button>
              {u.id !== user?.id && <button type="button" className="btn-link perigo" onClick={() => excluir(u)}>Excluir</button>}
            </td></tr>))}</tbody></table></div></article>
    </section>
  );
}
