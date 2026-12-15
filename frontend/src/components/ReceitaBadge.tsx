import type { Empresa } from "../types";

const CLS: Record<string, [string, string]> = {
  ativa: ["Ativa", "sit-ativa"], inapta: ["Inapta", "sit-inapta"], inativa: ["Inativa", "sit-inativa"], desconhecida: ["Não informada", "sit-desconhecida"],
};
const STATUS: Record<string, string> = { pendente: "Verificando…", nao_encontrado: "Não consta na Receita", sem_cnpj: "Sem CNPJ", erro: "Falha na consulta" };

/** Situação na Receita Federal gravada na empresa (verificada automaticamente no cadastro/importação). */
export default function ReceitaBadge({ e }: { e: Pick<Empresa, "receita_status" | "receita_classificacao" | "receita_situacao"> }) {
  if (e.receita_status === "ok" && e.receita_classificacao) {
    const [rot, css] = CLS[e.receita_classificacao] ?? CLS.desconhecida;
    const oficial = e.receita_situacao && e.receita_situacao.toLowerCase() !== rot.toLowerCase() ? ` (${e.receita_situacao.toLowerCase()})` : "";
    return <span className={`badge ${css}`} title={`Situação cadastral na Receita: ${e.receita_situacao ?? rot}`}>{rot}{oficial}</span>;
  }
  return <span className="muted small">{STATUS[e.receita_status] ?? "—"}</span>;
}

export const portePorExtenso = (e: Pick<Empresa, "receita_porte" | "receita_mei">) =>
  e.receita_porte ? e.receita_porte + (e.receita_mei ? " (MEI)" : "") : null;
