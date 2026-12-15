import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api";
import { useAuth, podeEscrever } from "../auth";
import { endereco, fmtCnpj, type Empresa, type Opcao } from "../types";

type Grupo = { id: number; nome: string; total: number };
type Pagina = { total: number; page: number; page_size: number; itens: Empresa[] };
const POR_PAGINA = 25;
const msg = (e: unknown) => (e instanceof ApiError ? e.message : "Falha de conexão.");

function Paginador({ page, total, ir }: { page: number; total: number; ir: (p: number) => void }) {
  const paginas = Math.max(1, Math.ceil(total / POR_PAGINA));
  if (paginas <= 1) return null;
  return (
    <div className="row pager">
      <button type="button" className="btn btn-outline" disabled={page <= 1} onClick={() => ir(page - 1)}>Anterior</button>
      <span>Página {page} de {paginas}</span>
      <button type="button" className="btn btn-outline" disabled={page >= paginas} onClick={() => ir(page + 1)}>Próxima</button>
    </div>
  );
}

export default function Grupos() {
  const { user } = useAuth();
  const escreve = podeEscrever(user);
  const [grupos, setGrupos] = useState<Grupo[]>([]); const [sel, setSel] = useState<number | null>(null);
  const [novo, setNovo] = useState(""); const [err, setErr] = useState(""); const [ok, setOk] = useState("");

  const carregarGrupos = useCallback(async () => {
    try { const gs = await api<Grupo[]>("/api/grupos"); setGrupos(gs); setSel((s) => (s && gs.some((g) => g.id === s) ? s : gs[0]?.id ?? null)); }
    catch (e) { setErr(msg(e)); }
  }, []);
  useEffect(() => { void carregarGrupos(); }, [carregarGrupos]);
  const grupo = grupos.find((g) => g.id === sel) ?? null;

  // ── membros do grupo ──
  const [mq, setMq] = useState(""); const [mPage, setMPage] = useState(1); const [membros, setMembros] = useState<Pagina | null>(null);
  const [marcadosM, setMarcadosM] = useState<number[]>([]);
  const carregarMembros = useCallback(async (p: number, q = mq) => {
    if (!sel) { setMembros(null); return; }
    const qs = new URLSearchParams({ page: String(p), page_size: String(POR_PAGINA) }); if (q.trim()) qs.set("q", q.trim());
    try { setMembros(await api<Pagina>(`/api/grupos/${sel}/empresas?${qs}`)); setMPage(p); setMarcadosM([]); } catch (e) { setErr(msg(e)); }
  }, [sel, mq]);
  useEffect(() => { setMq(""); void carregarMembros(1, ""); }, [sel]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── busca para adicionar ──
  const [bq, setBq] = useState(""); const [bCidade, setBCidade] = useState(""); const [bPorte, setBPorte] = useState(""); const [bSit, setBSit] = useState("");
  const [bPage, setBPage] = useState(1); const [busca, setBusca] = useState<Pagina | null>(null); const [marcadosB, setMarcadosB] = useState<number[]>([]);
  const [portes, setPortes] = useState<Opcao[]>([]); const [sits, setSits] = useState<Opcao[]>([]); const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<Opcao[]>("/api/cadastros/portes").then(setPortes).catch(() => {});
    api<Opcao[]>("/api/cadastros/situacoes").then(setSits).catch(() => {});
  }, []);
  const filtrosBusca = () => {
    const qs = new URLSearchParams();
    if (bq.trim()) qs.set("q", bq.trim()); if (bCidade.trim()) qs.set("cidade", bCidade.trim()); if (bSit) qs.set("situacao_id", bSit);
    if (bPorte === "sem") qs.set("sem_porte", "true"); else if (bPorte) qs.set("porte_id", bPorte);
    return qs;
  };
  const temFiltro = () => [...filtrosBusca().keys()].length > 0;
  const buscar = async (p: number) => {
    const qs = filtrosBusca(); qs.set("page", String(p)); qs.set("page_size", String(POR_PAGINA));
    try { setBusca(await api<Pagina>(`/api/empresas?${qs}`)); setBPage(p); setMarcadosB([]); } catch (e) { setErr(msg(e)); }
  };

  async function agir(fn: () => Promise<string | void>) {
    setBusy(true); setErr(""); setOk("");
    try { const m = await fn(); if (m) setOk(m); await carregarGrupos(); } catch (e) { setErr(msg(e)); } finally { setBusy(false); }
  }
  const criar = (ev: FormEvent) => { ev.preventDefault(); void agir(async () => {
    const g = await api<Grupo>("/api/grupos", { method: "POST", body: { nome: novo } }); setNovo(""); setSel(g.id); return `Grupo "${g.nome}" criado.`; }); };
  const renomear = () => { if (!grupo) return; const n = prompt("Novo nome do grupo:", grupo.nome);
    if (n && n.trim() && n.trim() !== grupo.nome) void agir(async () => { await api(`/api/grupos/${grupo.id}`, { method: "PATCH", body: { nome: n.trim() } }); return "Grupo renomeado."; }); };
  const apagar = () => { if (!grupo) return;
    if (!confirm(`Apagar o grupo "${grupo.nome}"?\n\nAs ${grupo.total} empresa(s) dele NÃO são apagadas: só deixam de fazer parte do grupo.`)) return;
    void agir(async () => { await api(`/api/grupos/${grupo.id}`, { method: "DELETE" }); setSel(null); return `Grupo "${grupo.nome}" apagado.`; }); };
  const incluir = (ids: number[]) => void agir(async () => {
    const r = await api<{ incluidas: number; ja_estavam: number }>(`/api/grupos/${sel}/empresas`, { method: "POST", body: { empresa_ids: ids } });
    await carregarMembros(1); await buscar(bPage);
    return `${r.incluidas} empresa(s) incluída(s) no grupo` + (r.ja_estavam ? ` (${r.ja_estavam} já estavam)` : "") + ".";
  });
  const incluirTodas = () => { if (!busca || !grupo) return;
    if (!confirm(`Incluir no grupo "${grupo.nome}" todas as ${busca.total} empresas desta busca?`)) return;
    void agir(async () => {
      const r = await api<{ incluidas: number }>(`/api/grupos/${sel}/incluir-busca?${filtrosBusca()}`, { method: "POST" });
      await carregarMembros(1); await buscar(bPage); return `${r.incluidas} empresa(s) incluída(s) no grupo.`;
    }); };
  const retirar = (ids: number[]) => { if (!grupo) return;
    if (ids.length > 1 && !confirm(`Retirar ${ids.length} empresas do grupo "${grupo.nome}"?`)) return;
    void agir(async () => {
      const r = await api<{ retiradas: number }>(`/api/grupos/${sel}/remover`, { method: "POST", body: { empresa_ids: ids } });
      await carregarMembros(mPage > 1 && membros && membros.itens.length === ids.length ? mPage - 1 : mPage); if (busca) await buscar(bPage);
      return `${r.retiradas} empresa(s) retirada(s) do grupo.`;
    }); };
  const marca = (lista: number[], set: (v: number[]) => void, id: number) => set(lista.includes(id) ? lista.filter((x) => x !== id) : [...lista, id]);
  const noGrupo = (e: Empresa) => !!sel && e.categorias.some((c) => c.id === sel);

  return (
    <section>
      <h1>Grupos</h1>
      <p className="muted">Organize as empresas em grupos (uma empresa pode estar em vários). Apagar um grupo não apaga as empresas. Para ver só as empresas de um grupo, use o filtro <strong>Grupo</strong> na aba <Link to="/empresas">Empresas</Link>.</p>
      {err && <p role="alert" className="error">{err}</p>}
      {ok && <p role="status" className="aviso ok">{ok}</p>}
      <div className="grupos-layout">
        <aside className="card">
          <h2>Grupos ({grupos.length})</h2>
          {escreve && <form className="grupo-novo" onSubmit={criar}><input value={novo} onChange={(e) => setNovo(e.target.value)} placeholder="Nome do novo grupo" maxLength={80} required aria-label="Nome do novo grupo" />
            <button className="btn btn-primary" disabled={busy}>Criar</button></form>}
          {grupos.length === 0 ? <p className="muted">Nenhum grupo ainda.{escreve ? " Crie o primeiro acima." : ""}</p> :
            <ul className="grupo-lista">{grupos.map((g) => (
              <li key={g.id}><button type="button" className={g.id === sel ? "on" : ""} aria-pressed={g.id === sel} onClick={() => setSel(g.id)}>
                <span>{g.nome}</span><small>{g.total}</small></button></li>))}</ul>}
        </aside>

        {grupo && (
          <div className="grupo-detalhe">
            <div className="card">
              <div className="row"><h2>{grupo.nome} <small className="muted">· {grupo.total} empresa(s)</small></h2>
                <div className="row" style={{ gap: 8 }}>
                  <Link className="btn btn-outline" to={`/empresas?grupo=${grupo.id}`}>Ver na aba Empresas</Link>
                  {escreve && <><button type="button" className="btn btn-outline" onClick={renomear} disabled={busy}>Renomear</button>
                    <button type="button" className="btn btn-danger" onClick={apagar} disabled={busy}>Apagar grupo</button></>}
                </div></div>
              <form className="filters" onSubmit={(e) => { e.preventDefault(); void carregarMembros(1); }}>
                <label>Buscar no grupo<input value={mq} onChange={(e) => setMq(e.target.value)} placeholder="Nome, fantasia ou CNPJ" maxLength={100} /></label>
                <button className="btn btn-outline">Buscar</button>
              </form>
              {membros && membros.itens.length === 0 ? <p className="muted">{mq ? "Nenhuma empresa do grupo corresponde à busca." : "O grupo ainda não tem empresas. Use a busca abaixo para incluir."}</p> : membros && (
                <div className="table-wrap"><table>
                  <thead><tr>{escreve && <th><input type="checkbox" aria-label="Marcar todas desta página" checked={membros.itens.length > 0 && marcadosM.length === membros.itens.length}
                    onChange={(e) => setMarcadosM(e.target.checked ? membros.itens.map((x) => x.id) : [])} /></th>}<th>Empresa</th><th>CNPJ</th><th>Cidade</th>{escreve && <th></th>}</tr></thead>
                  <tbody>{membros.itens.map((e) => (
                    <tr key={e.id}>{escreve && <td><input type="checkbox" aria-label={`Marcar ${e.nome}`} checked={marcadosM.includes(e.id)} onChange={() => marca(marcadosM, setMarcadosM, e.id)} /></td>}
                      <td><Link to={`/empresas/${e.id}`}>{e.nome}</Link>{e.nome_fantasia && <><br /><small className="muted">{e.nome_fantasia}</small></>}</td>
                      <td>{fmtCnpj(e.cnpj)}</td><td>{e.cidade ?? "—"}</td>
                      {escreve && <td><button type="button" className="btn btn-ghost" onClick={() => retirar([e.id])} disabled={busy}>Retirar</button></td>}</tr>))}</tbody>
                </table></div>)}
              {escreve && marcadosM.length > 0 && <button type="button" className="btn btn-danger" onClick={() => retirar(marcadosM)} disabled={busy}>Retirar {marcadosM.length} selecionada(s)</button>}
              {membros && <Paginador page={mPage} total={membros.total} ir={(p) => void carregarMembros(p)} />}
            </div>

            {escreve && (
              <div className="card">
                <h2>Incluir empresas no grupo</h2>
                <form className="filters filtros-busca" onSubmit={(e) => { e.preventDefault(); void buscar(1); }}>
                  <label>Nome, fantasia ou CNPJ<input value={bq} onChange={(e) => setBq(e.target.value)} maxLength={100} /></label>
                  <label>Cidade<input value={bCidade} onChange={(e) => setBCidade(e.target.value)} maxLength={150} /></label>
                  <label>Porte<select value={bPorte} onChange={(e) => setBPorte(e.target.value)}><option value="">Todos</option>{portes.map((p) => <option key={p.id} value={p.id}>{p.nome}</option>)}<option value="sem">Não informado</option></select></label>
                  <label>Situação<select value={bSit} onChange={(e) => setBSit(e.target.value)}><option value="">Todas</option>{sits.map((s) => <option key={s.id} value={s.id}>{s.nome}</option>)}</select></label>
                  <button className="btn btn-primary">Buscar empresas</button>
                </form>
                {busca && (<>
                  <div className="row"><p className="muted">{busca.total} empresa(s) encontrada(s)</p>
                    <div className="row" style={{ gap: 8 }}>
                      {marcadosB.length > 0 && <button type="button" className="btn btn-primary" onClick={() => incluir(marcadosB)} disabled={busy}>Incluir {marcadosB.length} selecionada(s)</button>}
                      {busca.total > 0 && temFiltro() && <button type="button" className="btn btn-outline" onClick={incluirTodas} disabled={busy}>Incluir todas as {busca.total} da busca</button>}
                    </div></div>
                  {busca.itens.length > 0 && <div className="table-wrap"><table>
                    <thead><tr><th><input type="checkbox" aria-label="Marcar todas desta página" checked={busca.itens.filter((x) => !noGrupo(x)).length > 0 && marcadosB.length === busca.itens.filter((x) => !noGrupo(x)).length}
                      onChange={(e) => setMarcadosB(e.target.checked ? busca.itens.filter((x) => !noGrupo(x)).map((x) => x.id) : [])} /></th><th>Empresa</th><th>CNPJ</th><th>Endereço</th><th></th></tr></thead>
                    <tbody>{busca.itens.map((e) => (
                      <tr key={e.id}><td>{!noGrupo(e) && <input type="checkbox" aria-label={`Marcar ${e.nome}`} checked={marcadosB.includes(e.id)} onChange={() => marca(marcadosB, setMarcadosB, e.id)} />}</td>
                        <td><Link to={`/empresas/${e.id}`}>{e.nome}</Link>{e.nome_fantasia && <><br /><small className="muted">{e.nome_fantasia}</small></>}</td>
                        <td>{fmtCnpj(e.cnpj)}</td><td>{endereco(e)}</td>
                        <td>{noGrupo(e) ? <small className="muted">já no grupo</small> : <button type="button" className="btn btn-ghost" onClick={() => incluir([e.id])} disabled={busy}>Incluir</button>}</td></tr>))}</tbody>
                  </table></div>}
                  <Paginador page={bPage} total={busca.total} ir={(p) => void buscar(p)} />
                </>)}
              </div>)}
          </div>)}
      </div>
    </section>
  );
}
