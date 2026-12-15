"use client";

import { useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type Bloco = {
  chave: string;
  nome: string;
  ocupadas: number | null;
  livres: number | null;
  capacidade: number;
  taxa: number | null;
  status: string;
};

type Dados = {
  blocos: Bloco[];
  total_capacidade: number;
  total_ocupadas: number;
  total_livres: number;
};

const corBarra = (taxa: number): string => {
  if (taxa >= 0.9) return "#dc2626"; // vermelho - lotado
  if (taxa >= 0.5) return "#f59e0b"; // laranja - ocupado
  return "#16a34a";                  // verde - livre
};

const badgeStatus = (taxa: number | null): { texto: string; cor: string } => {
  if (taxa === null) return { texto: "SEM DADOS", cor: "#6b7280" };
  if (taxa >= 0.9) return { texto: "LOTADO", cor: "#dc2626" };
  if (taxa >= 0.5) return { texto: "OCUPADO", cor: "#f59e0b" };
  return { texto: "LIVRE", cor: "#16a34a" };
};

export default function Home() {
  const [dados, setDados] = useState<Dados | null>(null);
  const [tick, setTick] = useState(Date.now());

  useEffect(() => {
    const carregar = () =>
      fetch(`${API}/ocupacao`)
        .then((r) => r.json())
        .then(setDados)
        .catch(() => {});
    carregar();
    const i = setInterval(carregar, 2000);
    const j = setInterval(() => setTick(Date.now()), 1500);
    return () => { clearInterval(i); clearInterval(j); };
  }, []);

  if (!dados) {
    return (
      <div style={{ padding: 40, fontFamily: "sans-serif", color: "#94a3b8", background: "#0f172a", minHeight: "100vh" }}>
        Carregando dados…
      </div>
    );
  }

  const taxaGeral = dados.total_capacidade > 0 ? dados.total_ocupadas / dados.total_capacidade : 0;
  const pctGeral = Math.round(taxaGeral * 100);

  // Blocos com mais de 50% de ocupação
  const alertas = dados.blocos.filter((b) => (b.taxa ?? 0) >= 0.5);

  return (
    <main style={{ fontFamily: "system-ui, sans-serif", background: "#0f172a", color: "#e2e8f0", minHeight: "100vh", padding: 24 }}>
      {/* HEADER */}
      <header style={{ marginBottom: 24 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <div style={{ width: 40, height: 40, borderRadius: 10, background: "#2563eb", display: "flex", alignItems: "center", justifyContent: "center", fontSize: 22 }}>🅿️</div>
          <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700 }}>IntelPark</h1>
        </div>
        <p style={{ margin: "10px 0 0", color: "#94a3b8", fontSize: 14 }}>
          {dados.total_livres} vagas livres de {dados.total_capacidade} ({pctGeral}% ocupado)
        </p>
        <div style={{ marginTop: 16, background: "#1e293b", borderRadius: 10, overflow: "hidden", height: 30, position: "relative", border: "1px solid #334155" }}>
          <div style={{ width: `${Math.max(pctGeral, 1)}%`, background: corBarra(taxaGeral), height: "100%", transition: "width 0.6s ease, background 0.6s ease" }} />
          <span style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center", fontSize: 13, fontWeight: 700, color: "#fff", textShadow: "0 1px 2px rgba(0,0,0,0.6)" }}>
            {pctGeral}% ocupado
          </span>
        </div>
      </header>

      {/* ALERTA DE OCUPAÇÃO ALTA */}
      {alertas.length > 0 && (
        <div style={{ marginBottom: 24, background: "rgba(245,158,11,0.12)", border: "1px solid #f59e0b", borderRadius: 12, padding: 18 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12 }}>
            <span style={{ fontSize: 20 }}>⚠️</span>
            <strong style={{ fontSize: 16, color: "#fbbf24" }}>
              {alertas.length === 1 ? "1 bloco acima de 50% de ocupação" : `${alertas.length} blocos acima de 50% de ocupação`}
            </strong>
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
            {alertas.map((b) => (
              <div key={b.chave} style={{ background: "#1e293b", border: `1px solid ${corBarra(b.taxa ?? 0)}`, borderRadius: 8, padding: "8px 14px", fontSize: 13 }}>
                <strong style={{ color: "#f8fafc" }}>{b.nome}</strong>
                <span style={{ color: "#94a3b8" }}> — {Math.round((b.taxa ?? 0) * 100)}% ocupado · {b.livres} livres</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* GRID DE BLOCOS */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(340px, 1fr))", gap: 20 }}>
        {dados.blocos.map((b) => {
          const taxa = b.capacidade > 0 && b.ocupadas !== null ? b.ocupadas / b.capacidade : 0;
          const pct = Math.round(taxa * 100);
          const st = badgeStatus(taxa);
          return (
            <section key={b.chave} style={{ background: "#1e293b", borderRadius: 14, overflow: "hidden", border: "1px solid #334155", boxShadow: "0 4px 12px rgba(0,0,0,0.3)" }}>
              <div style={{ padding: "14px 18px", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <h2 style={{ margin: 0, fontSize: 18, fontWeight: 600 }}>{b.nome}</h2>
                <span style={{ background: st.cor, color: "#fff", padding: "4px 12px", borderRadius: 999, fontSize: 11, fontWeight: 700, letterSpacing: 0.5 }}>{st.texto}</span>
              </div>

              <div style={{ background: "#000", aspectRatio: "16/9", position: "relative" }}>
                <img src={`${API}/camera/${b.chave}?t=${tick}`} alt={`Câmera ${b.nome}`} style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }} onError={(e) => { (e.currentTarget as HTMLImageElement).style.opacity = "0.3"; }} />
              </div>

              <div style={{ padding: "14px 18px 0" }}>
                <div style={{ background: "#0f172a", borderRadius: 6, overflow: "hidden", height: 22, position: "relative", border: "1px solid #334155" }}>
                  <div style={{ width: `${Math.max(pct, 1)}%`, background: corBarra(taxa), height: "100%", transition: "width 0.6s ease, background 0.6s ease" }} />
                  <span style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center", fontSize: 11, fontWeight: 700, color: "#fff", textShadow: "0 1px 2px rgba(0,0,0,0.6)" }}>{pct}%</span>
                </div>
              </div>

              <div style={{ padding: 18, display: "flex", gap: 24, fontSize: 14 }}>
                <div><strong style={{ fontSize: 24, color: "#f8fafc", display: "block" }}>{b.ocupadas ?? 0}</strong><span style={{ color: "#94a3b8", fontSize: 12 }}>ocupadas</span></div>
                <div><strong style={{ fontSize: 24, color: "#22c55e", display: "block" }}>{b.livres ?? b.capacidade}</strong><span style={{ color: "#94a3b8", fontSize: 12 }}>livres</span></div>
                <div><strong style={{ fontSize: 24, color: "#f8fafc", display: "block" }}>{b.capacidade}</strong><span style={{ color: "#94a3b8", fontSize: 12 }}>total</span></div>
              </div>
            </section>
          );
        })}
      </div>

      <footer style={{ marginTop: 28, color: "#64748b", fontSize: 13, textAlign: "center" }}>
        IntelPark © 2026 — Projeto Aplicado IV
      </footer>
    </main>
  );
}