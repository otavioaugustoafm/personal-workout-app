// Diário do dia (como você está, dores fora do treino) e o motivo de uma falta. Tudo vai para a IA.
import { useState } from "react";
import { DORES, ddmm } from "../lib/dominio";
import { useDiario } from "../lib/diario";
import { MOTIVOS, type MotivoFalta } from "../lib/saude";
import { useStore } from "../lib/storeContext";


/** Card "Como você está hoje?" na aba Hoje. */
export function DiarioHoje({ data }: { data: string }) {
  const store = useStore();
  const atual = useDiario(data);
  const [texto, setTexto] = useState(atual.texto);
  const [dores, setDores] = useState(atual.dores);
  const [salvando, setSalvando] = useState(false);
  const [aberto, setAberto] = useState(!!(atual.texto || Object.keys(atual.dores).length));
  if (!store.S.diario) return null;
  const mudou = texto !== atual.texto || JSON.stringify(dores) !== JSON.stringify(atual.dores);
  const ciclo = (k: string) => setDores((d) => {
    const n = { ...d }, v = d[k];
    if (v === "leve") n[k] = "dor"; else if (v === "dor") delete n[k]; else n[k] = "leve";
    return n;
  });
  const salvar = async () => {
    setSalvando(true);
    if (await store.salvarDiario({ ...atual, texto, dores })) store.aviso("Anotado: a análise de hoje passa a considerar isso");
    setSalvando(false);
  };
  const resumo = [atual.texto && `“${atual.texto.slice(0, 80)}${atual.texto.length > 80 ? "…" : ""}”`,
    Object.entries(atual.dores).map(([k, v]) => `${(DORES[k] || k).toLowerCase()} ${v === "dor" ? "doeu" : "incomodou"}`).join(", ")].filter(Boolean).join(" · ");
  return (
    <div className="card diario">
      <button className="diario-cab" type="button" aria-expanded={aberto} onClick={() => setAberto(!aberto)}>
        <b>Como você está hoje?</b>
        <span className="sub">{resumo || "Dores, cansaço, algo que a IA deve saber hoje"}</span>
        <span className="seta" aria-hidden="true">{aberto ? "▴" : "▾"}</span>
      </button>
      {aberto && (
        <>
          <textarea className="inp" rows={2} maxLength={2000} aria-label="Como você está hoje" value={texto}
            placeholder="Ex.: acordei com o quadril travado; dormi mal por causa do trabalho; perna ainda pesada do treino de ontem"
            onChange={(e) => setTexto(e.target.value)} />
          <div className="field">
            <span className="lbl">Dores agora <span style={{ color: "var(--faint)" }}>(um toque: incomoda; dois: dói)</span></span>
            <div className="dchips">
              {Object.keys(DORES).map((k) => (
                <button key={k} type="button" className={"dchip " + (dores[k] || "")} aria-pressed={!!dores[k]} onClick={() => ciclo(k)}>
                  {DORES[k]}{dores[k] === "leve" ? " · incomoda" : dores[k] === "dor" ? " · dói" : ""}
                </button>
              ))}
            </div>
          </div>
          <div className="row">
            <span className="sub" style={{ flex: 1 }}>Dor forte aqui reduz a prontidão dos próximos dias.</span>
            <button className="btn small fill" type="button" disabled={!mudou || salvando} onClick={salvar}>{salvando ? "Salvando…" : "Salvar"}</button>
          </div>
        </>
      )}
    </div>
  );
}

/** Escolher o motivo de não ter treinado num dia. */
export function MotivoFaltaForm({ data, aoTerminar, pular }: { data: string; aoTerminar: () => void; pular?: string }) {
  const store = useStore();
  const atual = useDiario(data);
  const [motivo, setMotivo] = useState<MotivoFalta | null>(atual.falta?.motivo || null);
  const [nota, setNota] = useState(atual.falta?.nota || "");
  const [salvando, setSalvando] = useState(false);
  const salvar = async () => {
    if (!motivo) { aoTerminar(); return; }
    setSalvando(true);
    if (await store.salvarDiario({ ...atual, falta: { motivo, nota } })) store.aviso(`Motivo de ${ddmm(data)} anotado`);
    setSalvando(false);
    aoTerminar();
  };
  return (
    <div className="motivo">
      <span className="lbl">Por que não treinou? <span style={{ color: "var(--faint)" }}>(opcional)</span></span>
      <div className="dchips">
        {MOTIVOS.map(([k, l]) => (
          <button key={k} type="button" className={"dchip " + (motivo === k ? "leve" : "")} aria-pressed={motivo === k} onClick={() => setMotivo(motivo === k ? null : k)}>{l}</button>
        ))}
      </div>
      {motivo && (
        <input className="inp" maxLength={1000} value={nota} placeholder="Detalhe, se quiser (ex.: dormi 4h)" aria-label="Detalhe do motivo"
          onChange={(e) => setNota(e.target.value)} />
      )}
      <div className="row">
        <button className="btn small fill" type="button" disabled={salvando} onClick={salvar}>{motivo ? (salvando ? "Salvando…" : "Salvar motivo") : (pular || "Pular")}</button>
        {motivo && <button className="btn small ghost" type="button" onClick={aoTerminar}>Cancelar</button>}
      </div>
    </div>
  );
}

/** Na aba Hoje, antes de treinar: avisar que hoje não vai dar (e por quê). */
export function NaoVouTreinar({ data }: { data: string }) {
  const store = useStore();
  const atual = useDiario(data);
  const [aberto, setAberto] = useState(false);
  const motivo = atual.falta ? MOTIVOS.find(([k]) => k === atual.falta!.motivo)?.[1] : null;
  if (aberto) return <div className="card askcard"><MotivoFaltaForm data={data} aoTerminar={() => setAberto(false)} pular="Fechar" /></div>;
  if (motivo) {
    return (
      <div className="card askcard">
        <span style={{ flex: 1, minWidth: 220 }}>Hoje você não vai treinar: <b>{motivo.toLowerCase()}</b>{atual.falta!.nota ? ` (“${atual.falta!.nota}”)` : ""}.</span>
        <div className="row">
          <button className="btn small ghost" type="button" onClick={() => setAberto(true)}>Mudar</button>
          <button className="btn small ghost" type="button" onClick={() => store.salvarDiario({ ...atual, falta: null })}>Vou treinar sim</button>
        </div>
      </div>
    );
  }
  return (
    <div className="row" style={{ justifyContent: "flex-end", marginBottom: 8 }}>
      <button className="btn small ghost" type="button" onClick={() => setAberto(true)}>Hoje não vou treinar</button>
    </div>
  );
}
