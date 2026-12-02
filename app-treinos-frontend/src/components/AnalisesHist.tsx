// Histórico → Análises: tudo o que a IA já escreveu, por tipo, das mais novas para as mais antigas.
import { useEffect, useState } from "react";
import { rotas, mensagemDeErro } from "../lib/api";
import { fmtDateLong, ITEMS } from "../lib/dominio";
import { fmtUsd, NOME_MODELO, NOME_TIPO_IA, type Analise, type TipoIA } from "../lib/saude";
import { useStore } from "../lib/storeContext";
import { TextoIA } from "./IA";

const FILTROS: (TipoIA | null)[] = [null, "prontidao", "pos", "treino", "semana", "musculacao", "cardio", "sono"];

export default function AnalisesHist() {
  const { S } = useStore();
  const [tipo, setTipo] = useState<TipoIA | null>(null);
  const [lista, setLista] = useState<Analise[]>([]);
  const [fim, setFim] = useState(false);
  const [carregando, setCarregando] = useState(true);
  const [erro, setErro] = useState("");

  useEffect(() => {
    let vivo = true;
    rotas.historicoIA(tipo, null)
      .then((r) => { if (vivo) { setLista(r); setFim(r.length < 20); setErro(""); } })
      .catch((e) => { if (vivo) setErro(mensagemDeErro(e, "Não foi possível carregar as análises.")); })
      .finally(() => { if (vivo) setCarregando(false); });
    return () => { vivo = false; };
  }, [tipo]);

  const mais = async () => {
    setCarregando(true);
    try {
      const r = await rotas.historicoIA(tipo, lista[lista.length - 1]?.criado_em || null);
      setLista((l) => [...l, ...r]);
      setFim(r.length < 20);
    } catch (e) { setErro(mensagemDeErro(e, "Não foi possível carregar mais.")); }
    setCarregando(false);
  };

  const titulo = (a: Analise) => {
    if (a.tipo === "treino") {
      const s = S.sessoes.find((x) => x.id === a.chave);
      return s ? `${ITEMS[s.item].nome} · ${fmtDateLong(s.data)}` : "Treino (apagado)";
    }
    if (a.tipo === "semana") return `Semana de ${fmtDateLong(a.chave)}`;
    return fmtDateLong(a.chave);
  };

  return (
    <>
      <div className="row" role="group" aria-label="Tipo de análise" style={{ gap: 6, marginBottom: 14 }}>
        {FILTROS.map((t) => (
          <button key={t || "todas"} type="button" className={"btn small" + (tipo === t ? " primary" : "")} aria-pressed={tipo === t}
            onClick={() => { if (t !== tipo) { setCarregando(true); setLista([]); setTipo(t); } }}>{t ? NOME_TIPO_IA[t] : "Todas"}</button>
        ))}
      </div>
      {erro && <div className="msg warn">{erro}</div>}
      {!carregando && !erro && !lista.length && <div className="empty">Nenhuma análise {tipo ? "deste tipo " : ""}ainda.</div>}
      <div className="analises">
        {lista.map((a) => (
          <details key={a.tipo + a.chave} className="card ia-hist">
            <summary>
              <span className="tag">{NOME_TIPO_IA[a.tipo]}</span>
              <b>{titulo(a)}</b>
              <span className="sub">{a.texto.replace(/\*\*/g, "").split("\n").find((l) => l.trim())?.slice(0, 140)}</span>
            </summary>
            <TextoIA texto={a.texto} />
            <span className="sub ia-meta">{NOME_MODELO[a.modelo] || a.modelo} · gerada em {new Date(a.criado_em).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })} · {fmtUsd(a.custo_usd)}</span>
          </details>
        ))}
      </div>
      {carregando && <span className="sub">Carregando…</span>}
      {!carregando && !fim && lista.length > 0 && <button className="btn small" type="button" onClick={mais}>Carregar mais</button>}
    </>
  );
}
