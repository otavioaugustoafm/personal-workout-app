"""Fatos pré-calculados para a IA: o app faz as contas e cruzamentos, o modelo só interpreta.

Isso deixa a análise barata (um modelo pequeno basta) e específica: em vez de "o joelho incomodou, se continuar
procure um médico", a IA recebe o que mudou antes da queixa (cargas, quilometragem, sequência de treinos).
"""
from __future__ import annotations

from datetime import date, timedelta

DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
NOMES = {"A": "Peito e Tríceps", "B": "Costas e Bíceps", "C": "Ombro e Antebraço", "D": "Perna", "RQ": "Corrida de qualidade",
         "RL": "Corrida leve", "LG": "Longão", "BK": "Bike indoor", "BI": "Bike intervalada", "BR": "Bike de rua",
         "NT": "Natação", "OFF": "Descanso"}
CORRIDA = ("RQ", "RL", "LG")
CARDIO_IMPACTO = ("RQ", "RL", "LG", "BK", "BI", "BR")
# treinos que costumam carregar cada articulação (para procurar a causa provável)
JUNTA_ITENS = {
    "joelho": ("D", "RQ", "RL", "LG", "BK", "BI", "BR"), "quadril": ("D", "RQ", "RL", "LG", "BK", "BR"),
    "tornozelo": ("D", "RQ", "RL", "LG"), "costas": ("B", "D"), "cotovelo": ("A", "B", "C"),
    "ombro": ("A", "C", "NT"), "punho": ("B", "C"),
}
JUNTA_NOME = {"joelho": "Joelho", "quadril": "Quadril", "tornozelo": "Tornozelo", "costas": "Costas/lombar",
              "cotovelo": "Cotovelo", "ombro": "Ombro", "punho": "Punho"}
MOTIVOS = {"cansaco": "cansaço", "dor": "dor/lesão", "doenca": "doente", "tempo": "sem tempo/trabalho",
           "viagem": "viagem", "descanso": "descanso planejado", "outro": "outro"}


def _d(iso: str) -> date:
    return date.fromisoformat(iso)


def _dia(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]} {DIAS[_d(iso).weekday()]}"


def _kg(n) -> str:
    n = float(n or 0)
    return str(int(n)) if n == int(n) else f"{n:.1f}".replace(".", ",")


def _feitos(s: dict) -> list[dict]:
    return [e for e in s.get("exercicios") or [] if not (e.get("pulado") or e.get("semNota") or e.get("aConfirmar")) and e.get("series")]


def _trab(e: dict) -> list[dict]:
    return [x for x in e.get("series") or [] if x.get("t", "S") == "S"]


def volume(s: dict) -> float:
    return sum((x.get("kg") or 0) * (x.get("reps") or 0) + (x.get("kg2") or 0) * (x.get("reps2") or 0) for e in _feitos(s) for x in _trab(e))


def pace(s: dict) -> float | None:
    c = s.get("cardio") or {}
    return c["dur_s"] / c["dist"] if c.get("dist") and c.get("dur_s") else None


def _fmt_pace(seg: float) -> str:
    seg = int(round(seg))
    return f"{seg // 60}:{seg % 60:02d}/km"


def anterior(s: dict, sessoes: list[dict]) -> dict | None:
    """A vez anterior do mesmo treino (com dados)."""
    ant = [x for x in sessoes if x["item"] == s["item"] and x["id"] != s["id"] and not x.get("rapido")
           and (x["data"], str(x.get("criado_em") or "")) < (s["data"], str(s.get("criado_em") or ""))]
    return ant[-1] if ant else None


def mudancas(s: dict, sessoes: list[dict]) -> list[str]:
    """O que mudou neste treino em relação à vez anterior do mesmo treino."""
    ant = anterior(s, sessoes)
    if not ant or s.get("rapido"):
        return []
    out: list[str] = []
    if s.get("tipo") == "forca":
        antes = {e["id"]: e for e in _feitos(ant)}
        for e in _feitos(s):
            a = antes.get(e["id"])
            t1 = max([x.get("kg") or 0 for x in _trab(e)] or [0])
            if not a:
                out.append(f"{e['nome']}: entrou (top {_kg(t1)} kg)")
                continue
            t0 = max([x.get("kg") or 0 for x in _trab(a)] or [0])
            s1 = len(_trab(e)); s0 = len(_trab(a))
            r1 = sum(x.get("reps") or 0 for x in _trab(e)); r0 = sum(x.get("reps") or 0 for x in _trab(a))
            p = []
            if t1 != t0:
                p.append(f"carga {_kg(t0)}→{_kg(t1)} kg ({'+' if t1 > t0 else ''}{(t1 - t0) / t0 * 100:.0f}%)" if t0 else f"carga {_kg(t0)}→{_kg(t1)} kg")
            if s1 != s0:
                p.append(f"séries {s0}→{s1}")
            if t1 == t0 and r0 and abs(r1 - r0) / r0 >= 0.15:
                p.append(f"reps {r0}→{r1}")
            if p:
                out.append(f"{e['nome']}: " + ", ".join(p))
        pulados = [e["nome"] for e in s.get("exercicios") or [] if e.get("pulado")]
        if pulados:
            out.append("pulou " + ", ".join(pulados))
        v1, v0 = volume(s), volume(ant)
        if v0 and abs(v1 - v0) / v0 >= 0.1:
            out.append(f"volume total {round(v0)}→{round(v1)} kg ({'+' if v1 > v0 else ''}{(v1 - v0) / v0 * 100:.0f}%)")
    else:
        c1, c0 = s.get("cardio") or {}, ant.get("cardio") or {}
        if c1.get("dist") and c0.get("dist") and abs(c1["dist"] - c0["dist"]) / c0["dist"] >= 0.1:
            out.append(f"distância {c0['dist']:.1f}→{c1['dist']:.1f} km".replace(".", ","))
        p1, p0 = pace(s), pace(ant)
        if p1 and p0 and s["item"] in CORRIDA and abs(p1 - p0) >= 10:
            out.append(f"pace {_fmt_pace(p0)}→{_fmt_pace(p1)}")
        if c1.get("fc") and c0.get("fc") and abs(c1["fc"] - c0["fc"]) >= 5:
            out.append(f"FC média {c0['fc']}→{c1['fc']}")
    return [f"vs {_dia(ant['data'])}: " + "; ".join(out)] if out else []


def km_corrida(sessoes: list[dict], de: date, ate: date) -> float:
    return sum((s.get("cardio") or {}).get("dist") or 0 for s in sessoes if s["item"] in CORRIDA and de.isoformat() <= s["data"] < ate.isoformat())


def _queixas(d: dict, de: date, ate: date) -> dict[str, list[tuple[str, str, str]]]:
    """articulação -> [(data, onde, nível)] com 'incomodou' ou 'doeu', vindas dos treinos e do diário."""
    out: dict[str, list] = {}
    for s in d["sessoes"]:
        if de.isoformat() <= s["data"] <= ate.isoformat():
            for k, v in (s.get("dores") or {}).items():
                if v in ("leve", "dor"):
                    out.setdefault(k, []).append((s["data"], NOMES.get(s["item"], s["item"]), v))
    for r in d.get("diario") or []:
        if de.isoformat() <= r["data"] <= ate.isoformat():
            for k, v in (r.get("dores") or {}).items():
                if v in ("leve", "dor"):
                    out.setdefault(k, []).append((r["data"], "diário", v))
    return out


def fatos_dores(d: dict, ate: date, janela: int = 14) -> str:
    """Para cada articulação com queixa recente: quando, em quê, e o que mudou nos treinos que a carregam antes da queixa."""
    q = _queixas(d, ate - timedelta(days=janela), ate)
    if not q:
        return ""
    blocos = []
    sess = [s for s in d["sessoes"] if s["item"] != "OFF"]
    for junta, ocorr in sorted(q.items(), key=lambda x: -len(x[1])):
        ocorr.sort()
        primeira = _d(ocorr[0][0])
        doeu = sum(1 for o in ocorr if o[2] == "dor")
        linhas = [f"{JUNTA_NOME.get(junta, junta)}: " + ", ".join(f"{_dia(o[0])} {o[1]} ({'doeu' if o[2] == 'dor' else 'incomodou'})" for o in ocorr)
                  + f" — {len(ocorr)} queixa(s) em {janela} dias, {doeu} 'doeu'."]
        itens = JUNTA_ITENS.get(junta, ())
        relac = [s for s in sess if s["item"] in itens and (primeira - timedelta(days=10)).isoformat() <= s["data"] <= ate.isoformat()]
        com = [s for s in relac if (s.get("dores") or {}).get(junta) in ("leve", "dor")]
        sem = [s for s in relac if s not in com and not s.get("rapido")]
        for s in relac:
            m = mudancas(s, sess)
            marca = " [com queixa]" if s in com else ""
            if m:
                linhas.append(f"  {_dia(s['data'])} {NOMES.get(s['item'])}{marca}: {m[0]}")
            elif s in com:
                linhas.append(f"  {_dia(s['data'])} {NOMES.get(s['item'])}{marca}: sem mudança de carga vs a vez anterior")
        if sem:
            linhas.append("  Treinos que carregam essa região SEM queixa no período: " + ", ".join(f"{_dia(s['data'])} {NOMES.get(s['item'])}" for s in sem))
        if junta in ("joelho", "quadril", "tornozelo"):
            k1 = km_corrida(sess, primeira - timedelta(days=7), primeira + timedelta(days=1))
            k0 = km_corrida(sess, primeira - timedelta(days=28), primeira - timedelta(days=7)) / 3
            if k1 or k0:
                linhas.append(f"  Corrida nos 7 dias até a 1ª queixa: {k1:.1f} km (média semanal das 3 semanas antes: {k0:.1f} km)".replace(".", ","))
            pernas = {s["data"] for s in sess if s["item"] == "D"}
            colados = [s for s in sess if s["item"] in CARDIO_IMPACTO and (_d(s["data"]) - timedelta(days=1)).isoformat() in pernas
                       and s["data"] >= (primeira - timedelta(days=14)).isoformat()]
            if colados:
                linhas.append("  Cardio no dia seguinte à perna: " + ", ".join(f"{_dia(s['data'])} {NOMES.get(s['item'])}" for s in colados))
        blocos.append("\n".join(linhas))
    return "\n".join(blocos)


def faltas(d: dict, de: date, ate: date) -> list[str]:
    """Dias com treino planejado e nenhum registro (desde que começou a usar o app), com o motivo quando anotado."""
    if not d.get("padrao"):
        return []
    inicio = d.get("inicio") or de.isoformat()
    com_treino = {s["data"] for s in d["sessoes"]}
    diario = {r["data"]: r for r in d.get("diario") or []}
    out, dia = [], de
    while dia <= ate:
        iso = dia.isoformat()
        plan = d["padrao"][dia.weekday()]
        falta = (diario.get(iso) or {}).get("falta")
        if iso >= inicio and plan != "OFF" and (iso not in com_treino or falta):
            txt = f"{_dia(iso)}: planejado {NOMES.get(plan, plan)}, " + ("não treinou" if iso not in com_treino else "registrou falta")
            if falta:
                txt += f" — motivo: {motivos_txt(falta)}" + (f" (\"{falta['nota'][:200]}\")" if falta.get("nota") else "")
            else:
                txt += " — sem motivo registrado"
            out.append(txt)
        dia += timedelta(days=1)
    return out


def motivos_txt(falta: dict) -> str:
    ms = falta.get("motivos") or ([falta["motivo"]] if falta.get("motivo") else [])
    return " + ".join(MOTIVOS.get(m, m) for m in ms) or "?"


def linha_diario(r: dict) -> str:
    p = []
    if (r.get("texto") or "").strip():
        p.append(f"como estava: \"{r['texto'].strip()[:500]}\"")
    dores = [f"{JUNTA_NOME.get(k, k).lower()} {'doeu' if v == 'dor' else 'incomodou'}" for k, v in (r.get("dores") or {}).items() if v in ("leve", "dor")]
    if dores:
        p.append("dores: " + ", ".join(dores))
    f = r.get("falta")
    if f:
        p.append(f"não treinou: {motivos_txt(f)}" + (f" (\"{f['nota'][:200]}\")" if f.get("nota") else ""))
    return f"{_dia(r['data'])}: " + " · ".join(p) if p else ""
