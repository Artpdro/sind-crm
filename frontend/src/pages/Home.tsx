import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useAuth, podeEscrever } from "../auth";
import { TIPOS_INTERACAO } from "../types";
import { brl, dataBr as dataIso, GRUPO_COR } from "../lib-financeiro";

type Dist = { id: number | null; nome: string; cor: string | null; total: number };
type Painel = {
  total: number; com_localizacao: number; sem_localizacao: number; para_revisao: number; interacoes_30_dias: number;
  geocode: { localizado: number; pendente: number; nao_encontrado: number; revisao: number };
  por_cidade: Dist[]; por_situacao: Dist[]; por_porte: Dist[]; por_tipo: Dist[]; por_categoria: Dist[];
  empresas_recentes: { id: number; nome: string; cidade: string | null; created_at: string; situacao_nome: string | null }[];
  interacoes_recentes: { id: number; empresa_id: number; empresa: string; tipo: string; descricao: string; data_interacao: string; usuario: string }[];
};
const dataBr = (s: string) => new Date(s.replace(" ", "T") + "Z").toLocaleString("pt-BR", { timeZone: "America/Recife", dateStyle: "short", timeStyle: "short" });

function Lista({ titulo, dados }: { titulo: string; dados: Dist[] }) {
  const max = Math.max(1, ...dados.map((d) => d.total));
  return (
    <div className="card"><h2>{titulo}</h2>
      {dados.length === 0 ? <p className="muted">Sem dados.</p> : <ul className="barras">{dados.map((d) => (
        <li key={d.nome}><span className="barra-rot" title={d.nome}>{d.cor && <i className="pontinho" style={{ background: d.cor }} />}{d.nome}</span>
          <span className="barra-trilho"><span className="barra-valor" style={{ width: `${(d.total / max) * 100}%`, background: d.cor ?? undefined }} /></span><strong>{d.total}</strong></li>))}</ul>}
    </div>
  );
}

type PainelAsaas = { configurado: boolean; ambiente: string; empresas_vinculadas: number; ultima_sincronizacao: string | null;
  totais: Record<"pendente" | "vencida" | "paga", { valor_centavos: number; quantidade: number }>;
  maiores_vencidos: { id: number; nome: string; quantidade: number; valor_centavos: number; mais_antiga: string }[] };

function FinanceiroAsaas({ admin }: { admin: boolean }) {
  const [a, setA] = useState<PainelAsaas | null>(null);
  useEffect(() => { api<PainelAsaas>("/api/asaas/painel").then(setA).catch(() => {}); }, []);
  if (!a) return null;
  if (!a.configurado || a.empresas_vinculadas === 0) return (
    <div className="card asaas-home"><h2>Financeiro</h2>
      <p className="muted">{admin ? (!a.configurado ? "A integração com o Asaas ainda não foi configurada." : "Nenhuma empresa sincronizada com o Asaas ainda.") : "O financeiro ainda não foi liberado. Avise o administrador."}</p>
      {admin && <Link className="btn btn-primary" to="/asaas">Configurar / sincronizar o Asaas</Link>}</div>);
  const itens = [["pendente", "A receber (pendente)"], ["vencida", "Vencido"], ["paga", "Recebido"]] as const;
  return (
    <div className="card asaas-home">
      <div className="row"><h2>Financeiro{admin && <> (Asaas) <span className="badge" style={{ background: a.ambiente === "producao" ? "#2f6b3f" : "#84662f" }}>{a.ambiente === "producao" ? "produção" : "testes"}</span></>}</h2>
        <Link to="/empresas?asaas=sim" className="muted">{a.empresas_vinculadas} empresa(s) com cobranças →</Link></div>
      <div className="fin-cards">{itens.map(([g, rot]) => (
        <Link key={g} to="/empresas?asaas=sim" className="fin-card" style={{ borderTopColor: GRUPO_COR[g] }}>
          <span className="muted">{rot}</span><strong style={{ color: GRUPO_COR[g] }}>{brl(a.totais[g].valor_centavos)}</strong><span className="muted">{a.totais[g].quantidade} cobrança(s)</span></Link>))}</div>
      {a.maiores_vencidos.length > 0 && (<><h3>Empresas com mais valores vencidos</h3>
        <ul className="lista">{a.maiores_vencidos.map((v) => (
          <li key={v.id} className="item-ativ"><Link to={`/empresas/${v.id}?aba=financeiro`}>{v.nome}</Link> — <strong style={{ color: GRUPO_COR.vencida }}>{brl(v.valor_centavos)}</strong>{" "}
            <small className="muted">({v.quantidade} cobrança(s) · a mais antiga venceu em {dataIso(v.mais_antiga)})</small></li>))}</ul></>)}
      {a.ultima_sincronizacao && <p className="muted">Valores atualizados em {dataIso(a.ultima_sincronizacao)}.</p>}
    </div>);
}

export default function Home() {
  const { user } = useAuth();
  const escreve = podeEscrever(user);
  const [p, setP] = useState<Painel | null>(null); const [err, setErr] = useState("");
  useEffect(() => { api<Painel>("/api/dashboard").then(setP).catch((e) => setErr(e.message)); }, []);
  return (
    <section>
      <div className="hero"><h1>Olá, {user?.username}</h1><p>Sistema de gestão e mapa de empresas · Tavares de Melo Advogados Associados.</p></div>
      {err && <p role="alert" className="error">{err}</p>}
      {p && (
        <>
          <div className="tiles">
            <div className="tile"><b>{p.total}</b><span>empresas cadastradas</span></div>
            <div className="tile"><b>{p.com_localizacao}</b><span>no mapa · {p.sem_localizacao} sem localização</span></div>
            <div className="tile"><b>{p.para_revisao}</b><span>cadastros para revisão</span></div>
            <div className="tile"><b>{p.interacoes_30_dias}</b><span>atividades nos últimos 30 dias</span></div>
          </div>
          {(p.geocode.pendente > 0 || p.geocode.revisao > 0 || p.geocode.nao_encontrado > 0) &&
            <p className="muted">Localização: {p.geocode.localizado} localizadas · {p.geocode.pendente} pendentes · {p.geocode.revisao} para revisão · {p.geocode.nao_encontrado} não encontradas. {escreve && <Link to="/localizacao">Abrir Localização</Link>}</p>}
          <FinanceiroAsaas admin={user?.role === "admin"} />
          <div className="grid2">
            <Lista titulo="Por situação" dados={p.por_situacao} />
            <Lista titulo="Por cidade" dados={p.por_cidade} />
            <Lista titulo="Por porte" dados={p.por_porte} />
            <Lista titulo="Por grupo" dados={p.por_categoria} />
            <div className="card"><h2>Cadastradas recentemente</h2>
              <ul className="lista">{p.empresas_recentes.map((e) => <li key={e.id} className="item-ativ"><Link to={`/empresas/${e.id}`}>{e.nome}</Link><br /><small className="muted">{[e.cidade, e.situacao_nome, dataBr(e.created_at)].filter(Boolean).join(" · ")}</small></li>)}</ul></div>
          </div>
          <div className="card"><h2>Atividades recentes <Link to="/relatorios" className="muted" style={{ fontSize: ".85rem", fontWeight: 400 }}>— relatório por data</Link></h2>
            {p.interacoes_recentes.length === 0 ? <p className="muted">Nenhuma atividade registrada ainda.</p> :
              <ul className="lista">{p.interacoes_recentes.map((i) => <li key={i.id} className="item-ativ"><strong>{dataBr(i.data_interacao)}</strong> · {TIPOS_INTERACAO[i.tipo] ?? i.tipo} · {i.usuario}<br />
                <Link to={`/empresas/${i.empresa_id}`}>{i.empresa}</Link> — {i.descricao}</li>)}</ul>}
          </div>
        </>)}
    </section>
  );
}
