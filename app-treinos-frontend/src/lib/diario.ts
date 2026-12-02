import type { DiaDiario } from "./saude";
import { useStore } from "./storeContext";

const vazio = (data: string): DiaDiario => ({ data, texto: "", dores: {}, falta: null });

/** O diário de um dia (ou um vazio, se não há nada anotado). */
export function useDiario(data: string): DiaDiario {
  const { S } = useStore();
  return S.diario?.find((d) => d.data === data) || vazio(data);
}
