import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, apiUpload, ApiError, baixar } from "../api";
import { ehAdmin, podeEscrever, useAuth } from "../auth";
import CalculadoraJuros from "../components/CalculadoraJuros";
import Financeiro from "../components/Financeiro";
import RelatorioDebitos from "../components/RelatorioDebitos";
import ReceitaBadge, { portePorExtenso } from "../components/ReceitaBadge";
import { GEO_STATUS, PRECISAO, TIPOS_INTERACAO, fmtCnpj, fmtData, type Anexo, type Empresa, type Interacao, type Opcao } from "../types";

const V = ({ v }: { v: string | number | null | undefined }) => <>{v === null || v === undefined || v === "" ? "—" : v}</>;

export default function EmpresaPerfil() {
  const { id } = useParams(); const nav = useNavigate(); const { user } = useAuth();
  const [sp, setSp] = useSearchParams(); const aba = sp.get("aba") === "financeiro" ? "financeiro" : sp.get("aba") === "debitos" ? "debitos" : "cadastro";
  const [e, setE] = useState<Empresa | null>(null); const [hist, setHist] = useState<Interacao[]>([]); const [err, setErr] = useState("");
  const [sits, setSits] = useState<Opcao[]>([]);
  const [tipo, setTipo] = useState("visita"); const [desc, setDesc] = useState(""); const [obs, setObs] = useState(""); const [sit, setSit] = useState("");
  const escreve = podeEscrever(user); const admin = ehAdmin(user);
  // Todo usuário logado registra visitas/observações (com foto opcional); só quem edita cadastro muda a situação da empresa.
  const [exportandoResumo, setExportandoResumo] = useState(false);
  async function exportarResumo() {
    setExportandoResumo(true); setErr("");
    try { await baixar(`/api/exportar/empresas/${id}/resumo.pdf`, `resumo-empresa-${id}.pdf`); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Não foi possível gerar o PDF."); }
    finally { setExportandoResumo(false); }
  }
  const [arqs, setArqs] = useState<File[]>([]); const [inputKey, setInputKey] = useState(0);
  const ACEITA = "image/*,.heic,.heif,.pdf,.docx,.xlsx";

  const carregar = useCallback(async () => {
    try {
      setE(await api<Empresa>(`/api/empresas/${id}`));
      setHist((await api<{ itens: Interacao[] }>(`/api/empresas/${id}/interacoes?page_size=100`)).itens);
    } catch (x) { setErr((x as Error).message); }
  }, [id]);
  useEffect(() => { void carregar(); api<Opcao[]>("/api/cadastros/situacoes").then(setSits).catch(() => {}); }, [carregar]);

  useEffect(() => {  // verificação na Receita na fila: atualiza sozinho até sair o resultado (por até ~3 min)
    if (e?.receita_status !== "pendente") return;
    let n = 0;
    const t = setInterval(() => { if (++n > 36) clearInterval(t); else api<Empresa>(`/api/empresas/${id}`).then(setE).catch(() => {}); }, 5000);
    return () => clearInterval(t);
  }, [e?.receita_status, id]);
  const [verificando, setVerificando] = useState(false); const [msgRf, setMsgRf] = useState("");
  async function verificarReceita() {
    setVerificando(true); setMsgRf("");
    try { setE(await api<Empresa>(`/api/receita/empresas/${id}/verificar`, { method: "POST" })); }
    catch (x) { setMsgRf(x instanceof ApiError ? x.message : "Falha de conexão."); }
    finally { setVerificando(false); }
  }

  useEffect(() => {  // localização na fila: atualiza sozinho até ficar pronta (por até ~3 min)
    if (e?.geocode_status !== "pendente") return;
    let n = 0;
    const t = setInterval(() => { if (++n > 45) clearInterval(t); else void carregar(); }, 4000);
    return () => clearInterval(t);
  }, [e?.geocode_status, carregar]);

  const [salvandoInt, setSalvandoInt] = useState(false); const enviando = useRef(false);  // ref: bloqueia o 2º clique antes de re-renderizar
  async function registrar(ev: FormEvent) {
    ev.preventDefault(); if (enviando.current) return; enviando.current = true; setErr(""); setSalvandoInt(true);
    try {
      const nova = await api<{ id: number }>(`/api/empresas/${id}/interacoes`, { method: "POST", body: { tipo, descricao: desc, observacoes: obs.trim() || null, situacao_resultante_id: sit ? +sit : null } });
      const falhas: string[] = [];
      for (const f of arqs) {  // anexos são opcionais; se algum falhar, a interação já está registrada
        try { const fd = new FormData(); fd.append("arquivo", f); await apiUpload(`/api/empresas/${id}/interacoes/${nova.id}/anexos`, fd); }
        catch (x) { falhas.push(`${f.name}: ${(x as Error).message}`); }
      }
      setDesc(""); setObs(""); setSit(""); setArqs([]); setInputKey((k) => k + 1); await carregar();
      if (falhas.length) setErr(`Interação registrada, mas não foi possível anexar: ${falhas.join(" | ")}`);
    } catch (x) { setErr(x instanceof ApiError ? x.message : "Falha de conexão."); }
    finally { enviando.current = false; setSalvandoInt(false); }
  }
  async function anexarDepois(iid: number, f: File | undefined) {
    if (!f) return; setErr("");
    try { const fd = new FormData(); fd.append("arquivo", f); await apiUpload(`/api/empresas/${id}/interacoes/${iid}/anexos`, fd); await carregar(); }
    catch (x) { setErr((x as Error).message); }
  }
  async function removerAnexo(a: Anexo) {
    if (!confirm(`Remover o anexo "${a.nome}"?`)) return;
    try { await api(`/api/empresas/${id}/anexos/${a.id}`, { method: "DELETE" }); await carregar(); } catch (x) { setErr((x as Error).message); }
  }
  async function excluir() {
    if (!confirm("Excluir esta empresa? O histórico de interações será preservado no banco.")) return;
    try { await api(`/api/empresas/${id}`, { method: "DELETE" }); nav("/empresas"); } catch (x) { setErr((x as Error).message); }
  }
  const [la, setLa] = useState(""); const [lo, setLo] = useState(""); const [msgLoc, setMsgLoc] = useState("");
  async function corrigirLocal(ev: FormEvent) {
    ev.preventDefault(); setMsgLoc(""); setErr("");
    const lat = Number(la.replace(",", ".")), lon = Number(lo.replace(",", "."));
    if (!la.trim() || !lo.trim() || !isFinite(lat) || !isFinite(lon)) return setErr("Informe latitude e longitude como números (ex.: -7.9407 e -34.8728).");
    try { await api(`/api/empresas/${id}/localizacao`, { method: "PUT", body: { latitude: lat, longitude: lon } }); setMsgLoc("Localização salva."); setLa(""); setLo(""); await carregar(); }
    catch (x) { setErr(x instanceof ApiError ? x.message : "Falha de conexão."); }
  }
  async function novaGeo() {
    try { await api(`/api/empresas/${id}/geocodificar`, { method: "POST" }); setMsgLoc("Marcada para nova geocodificação (acontece no próximo lote em Localização). A localização atual foi mantida."); await carregar(); }
    catch (x) { setErr((x as Error).message); }
  }
  async function revisada() {
    try { setE(await api<Empresa>(`/api/empresas/${id}/revisado`, { method: "POST" })); } catch (x) { setErr((x as Error).message); }
  }
  if (err && !e) return <p role="alert" className="error">{err}</p>;
  if (!e) return <p className="muted">Carregando…</p>;

  return (
    <section>
      <div className="row"><h1>{e.nome}</h1>
        <div className="row"><button type="button" className="btn btn-outline" disabled={exportandoResumo} onClick={() => void exportarResumo()}>{exportandoResumo ? "Gerando PDF…" : "Exportar resumo em PDF"}</button>{escreve && <Link className="btn btn-primary" to={`/empresas/${e.id}/editar`}>Editar</Link>}
          {ehAdmin(user) && <button className="btn btn-danger" onClick={excluir}>Excluir</button>}</div></div>
      <div className="abas" role="tablist">
        <button role="tab" aria-selected={aba === "cadastro"} className={aba === "cadastro" ? "ativa" : ""} onClick={() => setSp({}, { replace: true })}>Cadastro</button>
        <button role="tab" aria-selected={aba === "financeiro"} className={aba === "financeiro" ? "ativa" : ""} onClick={() => setSp({ aba: "financeiro" }, { replace: true })}>
          Financeiro{e.asaas_vinculada ? <span className="badge" style={{ background: "#2f6b3f", marginLeft: 6 }}>{admin ? "Asaas" : "ativo"}</span> : null}</button>
        <button role="tab" aria-selected={aba === "debitos"} className={aba === "debitos" ? "ativa" : ""} onClick={() => setSp({ aba: "debitos" }, { replace: true })}>Débitos</button>
      </div>
      {aba === "debitos" ? <RelatorioDebitos empresaId={e.id} /> : aba === "financeiro" ? <Financeiro empresaId={e.id} escreve={escreve} admin={admin} temCnpj={!!e.cnpj} /> : (<>
      {e.precisa_revisao && (
        <div className="card aviso-box" role="status"><h2>Precisa de revisão</h2>
          <ul>{e.motivos_revisao.map((m, i) => <li key={i}>{m}</li>)}</ul>
          {e.cnpj_original && <p><strong>CNPJ como veio na planilha:</strong> {e.cnpj_original}</p>}
          {escreve && <button className="btn btn-primary" onClick={revisada}>Marcar como revisada</button>}</div>)}
      <div className="grid2">
        <article className="card"><h2>Dados da empresa</h2><dl>
          <dt>Nome Fantasia</dt><dd><V v={e.nome_fantasia} /></dd><dt>CNPJ</dt><dd>{fmtCnpj(e.cnpj)}</dd>
          <dt>Porte</dt><dd><V v={e.porte_nome} /></dd><dt>Tipo</dt><dd><V v={e.tipo_nome} /></dd>
          <dt>Grupos</dt><dd>{e.categorias.length ? e.categorias.map((c) => c.nome).join(", ") : "—"}</dd>
          <dt>Situação</dt><dd>{e.situacao_nome ? <span className="badge" style={{ background: e.situacao_cor ?? "#6b7280" }}>{e.situacao_nome}</span> : "—"}</dd></dl></article>
        <article className="card"><h2>Receita Federal</h2><dl>
          <dt>Situação cadastral</dt><dd><ReceitaBadge e={e} /></dd>
          {e.receita_status === "ok" && (<>
            <dt>Porte na Receita</dt><dd><V v={portePorExtenso(e)} /></dd>
            <dt>Data da situação</dt><dd>{e.receita_data_situacao ? e.receita_data_situacao.split("-").reverse().join("/") : "—"}</dd>
            {e.receita_motivo && (<><dt>Motivo</dt><dd>{e.receita_motivo}</dd></>)}
            <dt>Razão social na Receita</dt><dd><V v={e.receita_razao_social} /></dd>
            <dt>Verificado em</dt><dd>{e.receita_consultado_em ? fmtData(e.receita_consultado_em) : "—"}{e.receita_fonte ? ` · via ${e.receita_fonte}` : ""}</dd></>)}
          {e.receita_status === "nao_encontrado" && (<><dt>Resultado</dt><dd>O CNPJ não consta na base da Receita Federal. Confira se está correto.</dd></>)}
          {e.receita_status === "erro" && e.receita_erro && (<><dt>Último erro</dt><dd>{e.receita_erro}</dd></>)}
          {e.receita_status === "pendente" && (<><dt>Andamento</dt><dd>Aguardando a verificação automática (esta tela atualiza sozinha). Use “Verificar agora” para consultar na hora.</dd></>)}
        </dl>
          {escreve && e.cnpj && <button className="btn btn-outline" onClick={verificarReceita} disabled={verificando}>{verificando ? "Consultando…" : "Verificar agora"}</button>}
          {msgRf && <p role="alert" className="error">{msgRf}</p>}</article>
        <article className="card"><h2>Contatos</h2><dl>
          <dt>Email</dt><dd><V v={e.email} /></dd><dt>Emails adicionais</dt><dd>{e.emails_adicionais.length ? e.emails_adicionais.join(", ") : "—"}</dd>
          <dt>Celular</dt><dd><V v={e.celular} /></dd><dt>Fone</dt><dd><V v={e.fone} /></dd></dl></article>
        <article className="card"><h2>Endereço</h2><dl>
          <dt>Rua</dt><dd><V v={e.rua} /></dd><dt>Número</dt><dd><V v={e.numero} /></dd><dt>Complemento</dt><dd><V v={e.complemento} /></dd>
          <dt>Bairro</dt><dd><V v={e.bairro} /></dd><dt>Cidade / UF</dt><dd><V v={[e.cidade, e.estado].filter(Boolean).join(" - ")} /></dd><dt>CEP</dt><dd><V v={e.cep} /></dd>
          <dt>Latitude / Longitude</dt><dd>{e.latitude !== null ? `${e.latitude}, ${e.longitude}` : "—"}</dd>
          <dt>Localização</dt><dd>{GEO_STATUS[e.geocode_status]}{e.geocode_desatualizada ? " (endereço alterado; aguardando nova geocodificação)" : ""}</dd></dl></article>
        <article className="card"><h2>Localização no mapa</h2>
          <p><strong>{GEO_STATUS[e.geocode_status]}</strong>{e.geocode_precisao && <span className="muted"> · {PRECISAO[e.geocode_precisao] ?? e.geocode_precisao}</span>}</p>
          {e.geocode_status === "pendente" && !e.geocode_desatualizada && <p className="muted" role="status">Na fila para ser localizada no mapa automaticamente…</p>}
          {e.geocode_desatualizada && <p className="aviso">O endereço mudou: a localização abaixo é a anterior e será atualizada na próxima geocodificação.</p>}
          {e.geocode_erro && <p className="muted">{e.geocode_erro}</p>}
          {e.latitude !== null && <p><Link to={`/mapa?empresa=${e.id}`}>Ver no mapa</Link> · <a href={`https://www.openstreetmap.org/?mlat=${e.latitude}&mlon=${e.longitude}#map=18/${e.latitude}/${e.longitude}`} target="_blank" rel="noopener noreferrer">Abrir no OpenStreetMap</a></p>}
          {escreve && (<>
            <button className="btn btn-outline" onClick={novaGeo}>Pedir nova geocodificação</button>
            <form onSubmit={corrigirLocal} className="form-grid" style={{ marginTop: 12 }}>
              <label>Latitude<input value={la} onChange={(x) => setLa(x.target.value)} inputMode="decimal" placeholder="-7.9407" /></label>
              <label>Longitude<input value={lo} onChange={(x) => setLo(x.target.value)} inputMode="decimal" placeholder="-34.8728" /></label>
              <div className="full"><button className="btn btn-primary">Corrigir localização manualmente</button></div></form></>)}
          {msgLoc && <p role="status" className="muted">{msgLoc}</p>}</article>
        <article className="card"><h2>Informações adicionais</h2><p className="pre"><V v={e.informacoes_adicionais} /></p>
          {e.campos?.map((c) => <p key={c.chave}><strong>{c.rotulo}:</strong> {c.valor === null ? "—" : c.valor === true ? "Sim" : c.valor === false ? "Não" : String(c.valor)}</p>)}</article>
      </div>
      <article className="card"><h2>Histórico de Interações</h2>
        <p className="muted">Registre aqui visitas, ligações e observações sobre a empresa. A foto ou o arquivo é opcional; para uma anotação avulsa, escolha o tipo “Observação / outro”.</p>
        {(
          <form onSubmit={registrar} className="form-grid">
            <label>Tipo<select value={tipo} onChange={(x) => setTipo(x.target.value)}>{Object.entries(TIPOS_INTERACAO).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
            {escreve && <label>Situação resultante<select value={sit} onChange={(x) => setSit(x.target.value)}><option value="">Manter</option>{sits.map((s) => <option key={s.id} value={s.id}>{s.nome}</option>)}</select></label>}
            <label className="full">Descrição *<textarea rows={3} required maxLength={5000} value={desc} onChange={(x) => setDesc(x.target.value)} /></label>
            <label className="full">Observações<input value={obs} onChange={(x) => setObs(x.target.value)} maxLength={5000} /></label>
            <label className="full">Foto ou arquivo (opcional) — ex.: comprovante da visita
              <input key={inputKey} type="file" multiple accept={ACEITA} onChange={(x) => setArqs(Array.from(x.target.files ?? []))} />
              <span className="muted">Foto, PDF, Word ou Excel, até 15 MB cada. Pode registrar sem anexar nada.</span></label>
            {err && <p role="alert" className="error full">{err}</p>}
            <div className="full"><button className="btn btn-primary" disabled={!desc.trim() || salvandoInt}>{salvandoInt ? "Registrando…" : "Registrar interação"}</button></div>
          </form>)}
        {hist.length === 0 ? <p className="muted">Nenhuma interação registrada.</p> : (
          <ol className="timeline">{hist.map((h) => (
            <li key={h.id}><strong>{fmtData(h.data_interacao)}</strong> · {TIPOS_INTERACAO[h.tipo]} · {h.usuario}
              <p className="pre">{h.descricao}</p>{h.observacoes && <p className="muted pre">{h.observacoes}</p>}
              {h.anexos?.length > 0 && <ul className="anexos">{h.anexos.map((a) => (
                <li key={a.id}>{a.imagem && <a href={`/api/empresas/${id}/anexos/${a.id}`} target="_blank" rel="noopener noreferrer"><img src={`/api/empresas/${id}/anexos/${a.id}`} alt={a.nome} loading="lazy" /></a>}
                  <a href={`/api/empresas/${id}/anexos/${a.id}?baixar=1`}>{a.nome}</a> <span className="muted">({Math.max(1, Math.round(a.tamanho / 1024))} KB)</span>
                  {admin && <button type="button" className="btn-link" onClick={() => void removerAnexo(a)}>remover</button>}</li>))}</ul>}
              {(escreve || h.usuario === user?.username) && <label className="anexar-depois">Anexar foto/arquivo<input key={`${h.id}-${inputKey}`} type="file" accept={ACEITA} onChange={(x) => void anexarDepois(h.id, x.target.files?.[0])} /></label>}
              {h.situacao_resultante && <span className="badge" style={{ background: "#34312c" }}>Situação: {h.situacao_resultante}</span>}</li>))}</ol>)}
      </article>
      </>)}
      {admin && <CalculadoraJuros key={e.id} />}
    </section>
  );
}
