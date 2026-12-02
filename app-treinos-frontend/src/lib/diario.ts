import { MOTIVOS, type DiaDiario, type Falta, type MotivoFalta } from "./saude";
import { useStore } from "./storeContext";

const vazio = (data: string): DiaDiario => ({ data, texto: "", dores: {}, falta: null });

/** O diário de um dia (ou um vazio, se não há nada anotado). */
export function useDiario(data: string): DiaDiario {
  const { S } = useStore();
  return S.diario?.find((d) => d.data === data) || vazio(data);
}

/** Motivos de uma falta (aceita o formato antigo, de um motivo só). */
export const motivosDe = (f: Falta | null | undefined): MotivoFalta[] => (f ? f.motivos || (f.motivo ? [f.motivo] : []) : []);

/** "cansaço e dor/lesão" */
export function textoMotivos(f: Falta | null | undefined): string {
  const n = motivosDe(f).map((m) => (MOTIVOS.find(([k]) => k === m)?.[1] || m).toLowerCase());
  return n.length > 1 ? n.slice(0, -1).join(", ") + " e " + n[n.length - 1] : n[0] || "";
}
