import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, baixar } from "../api";
import { useAuth, podeEscrever } from "../auth";
import { endereco, fmtCnpj, type Empresa, type SituacaoReceita } from "../types";

const CLASSE: Record<SituacaoReceita["classificacao"], { rotulo: string; css: string; explica: string }> = {
  ativa: { rotulo: "ATIVA", css: "sit-ativa", explica: "A empresa está regular perante a Receita Federal." },
  inapta: { rotulo: "INAPTA", css: "sit-inapta", explica: "Inscrição inapta: em geral por omissão de declarações ou endereço não localizado. A empresa pode regularizar." },
  inativa: { rotulo: "INATIVA", css: "sit-inativa", explica: "Inscrição baixada, suspensa ou nula: a empresa não está em atividade perante a Receita." },
  desconhecida: { rotulo: "NÃO INFORMADA", css: "sit-desconhecida", explica: "O serviço não informou a situação cadastral." },
};
const fmtDia = (d: string | null) => (d ? d.split("-").reverse().join("/") : "—");

export default function Consultar() {
  const { user } = useAuth();
  const [cnpj, setCnpj] = useState("");
  const [pesquisado, setPesquisado] = useState("");
  const [rf, setRf] = useState<SituacaoReceita | null>(null); const [rfErr, setRfErr] = useState(""); const [rfNaoAchou, setRfNaoAchou] = useState(false);
  const [emp, setEmp] = useState<Empresa | null>(null); const [naoCadastrada, setNaoCadastrada] = useState(false);
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const [exportando, setExportando] = useState(false); const [expErr, setExpErr] = useState("");

  async function consultarReceita(digitos: string, atualizar = false) {
    setRf(null); setRfErr(""); setRfNaoAchou(false);
    try { setRf(await api<SituacaoReceita>(`/api/receita/cnpj/${digitos}${atualizar ? "?atualizar=true" : ""}`)); }
    catch (x) {
      if (x instanceof ApiError && x.status === 404) setRfNaoAchou(true);
      else setRfErr(x instanceof ApiError ? x.message : "Falha de conexão.");
    }
  }

  async function consultarCadastro(digitos: string) {
    try { setEmp((await api<{ empresa: Empresa }>(`/api/empresas/cnpj/${digitos}`)).empresa); }
    catch (x) {
      if (x instanceof ApiError && x.status === 404) setNaoCadastrada(true);
      else if (x instanceof ApiError && x.status === 422) throw x;
      else setErr(x instanceof ApiError ? x.message : "Falha de conexão.");
    }
  }

  async function buscar(e: FormEvent) {
    e.preventDefault(); setEmp(null); setNaoCadastrada(false); setErr(""); setRf(null); setRfErr(""); setRfNaoAchou(false); setPesquisado(""); setExpErr("");
    const digitos = cnpj.replace(/\D/g, "");  // o servidor também normaliza e valida; aqui evitamos "/" na URL
    if (!digitos) return setErr("Informe o CNPJ.");
    if (digitos.length !== 14) return setErr("CNPJ deve ter 14 dígitos.");
    setBusy(true);
    try {
      await consultarCadastro(digitos);  // valida o CNPJ (422 se o dígito verificador estiver errado)
      setPesquisado(digitos);
      await consultarReceita(digitos);
    } catch (x) { setErr(x instanceof ApiError ? x.message : "Falha de conexão."); }
    finally { setBusy(false); }
  }

  async function atualizar() {
    if (!pesquisado) return;
    setBusy(true);
    try { await consultarReceita(pesquisado, true); } finally { setBusy(false); }
  }

  async function exportar() {
    if (!pesquisado) return;
    setExportando(true); setExpErr("");
    try { await baixar(`/api/relatorios/consulta.pdf?cnpj=${pesquisado}`, `consulta-${pesquisado}.pdf`); }
    catch (x) { setExpErr(x instanceof ApiError ? x.message : "Falha de conexão."); }
    finally { setExportando(false); }
  }

  const c = rf ? CLASSE[rf.classificacao] : null;
  const novaUrl = `/empresas/nova?cnpj=${pesquisado}` + (rf?.razao_social ? `&nome=${encodeURIComponent(rf.razao_social)}` : "")
    + (rf?.nome_fantasia ? `&nome_fantasia=${encodeURIComponent(rf.nome_fantasia)}` : "");

  return (
    <section>
      <h1>Consultar empresa</h1>
      <p className="muted">Informe o CNPJ para ver a situação cadastral na Receita Federal (ativa, inapta ou inativa) e o cadastro no sistema.</p>
      <form className="card filters" onSubmit={buscar}>
        <label>CNPJ<input value={cnpj} onChange={(e) => setCnpj(e.target.value)} placeholder="00.000.000/0000-00" inputMode="numeric" maxLength={30} /></label>
        <button className="btn btn-primary" disabled={busy}>{busy ? "Consultando…" : "Consultar"}</button>
      </form>
      {err && <p role="alert" className="error">{err}</p>}
      {pesquisado && !busy && (
        <div className="row exportar">
          <button type="button" className="btn btn-outline" onClick={exportar} disabled={exportando}>{exportando ? "Gerando PDF…" : "Exportar PDF"}</button>
          <span className="muted small">Ficha com a situação na Receita e o cadastro no sistema.</span>
          {expErr && <p role="alert" className="error">{expErr}</p>}
        </div>)}

      {pesquisado && (
        <div className="card receita" aria-live="polite">
          <div className="receita-topo">
            <h2>Situação na Receita Federal</h2>
            {(rf || rfErr) && <button type="button" className="btn btn-outline" onClick={atualizar} disabled={busy}>Consultar novamente</button>}
          </div>
          {busy && !rf && !rfErr && !rfNaoAchou && <p className="muted">Consultando a Receita Federal…</p>}
          {rfErr && <p role="alert" className="error">{rfErr}</p>}
          {rfNaoAchou && <p><strong>CNPJ {fmtCnpj(pesquisado)} não encontrado</strong> na base da Receita Federal.</p>}
          {rf && c && (<>
            <p className={`sit-badge ${c.css}`}>{c.rotulo}</p>
            <p className="muted small">{c.explica}</p>
            <dl className="receita-dados">
              <dt>CNPJ</dt><dd>{fmtCnpj(rf.cnpj)}</dd>
              <dt>Razão social</dt><dd>{rf.razao_social ?? "—"}</dd>
              {rf.nome_fantasia && (<><dt>Nome fantasia</dt><dd>{rf.nome_fantasia}</dd></>)}
              <dt>Situação cadastral</dt><dd>{rf.situacao}</dd>
              <dt>Porte</dt><dd>{rf.porte ? rf.porte + (rf.mei ? " (optante pelo MEI)" : "") : "Não informado"}</dd>
              <dt>Data da situação</dt><dd>{fmtDia(rf.data_situacao)}</dd>
              {rf.motivo_situacao && (<><dt>Motivo</dt><dd>{rf.motivo_situacao}</dd></>)}
              {rf.situacao_especial && (<><dt>Situação especial</dt><dd>{rf.situacao_especial}</dd></>)}
              <dt>Município</dt><dd>{[rf.municipio, rf.uf].filter(Boolean).join(" - ") || "—"}</dd>
              {rf.data_abertura && (<><dt>Abertura</dt><dd>{fmtDia(rf.data_abertura)}</dd></>)}
            </dl>
            <p className="muted small">Fonte: dados abertos da Receita Federal via {rf.fonte} · consultado em {new Date(rf.consultado_em * 1000).toLocaleString("pt-BR")}</p>
          </>)}
        </div>
      )}

      {naoCadastrada && pesquisado && (
        <div className="card"><h2>Não cadastrada no sistema</h2><p className="muted">Nenhuma empresa cadastrada com o CNPJ {fmtCnpj(pesquisado)}.</p>
          {podeEscrever(user) && <Link className="btn btn-primary" to={novaUrl}>Cadastrar nova empresa</Link>}</div>)}
      {emp && (
        <div className="card"><h2>Cadastro no sistema: {emp.nome}</h2>
          <p>{emp.nome_fantasia ?? ""}<br /><strong>CNPJ:</strong> {fmtCnpj(emp.cnpj)}<br /><strong>Endereço:</strong> {endereco(emp)}<br />
            <strong>Situação (sistema):</strong> {emp.situacao_nome ?? "—"} · <strong>Porte:</strong> {emp.porte_nome ?? "—"} · <strong>Tipo:</strong> {emp.tipo_nome ?? "—"}</p>
          <Link className="btn btn-primary" to={`/empresas/${emp.id}`}>Ver perfil completo</Link></div>)}
    </section>
  );
}
