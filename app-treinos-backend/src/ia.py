"""Análises escritas pela IA (API do Claude), a partir dos seus treinos, do sono e da recuperação.

- A chave da Anthropic fica só na Lambda da API (ANTHROPIC_API_KEY).
- Cada análise é guardada no banco: abrir de novo não gasta nada.
- Teto de gasto do mês: as automáticas param em IA_LIMITE_AUTO_USD (1,80) e as que você pede em IA_LIMITE_USD (2,00).
  O limite de gasto no console da Anthropic é a trava final.
"""
from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

import requests
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from src import fatos
from src.database import get_db_connection

BRASILIA = timezone(timedelta(hours=-3))
URL = os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages"

MODELO_RAPIDO = os.getenv("IA_MODELO_RAPIDO", "claude-haiku-5-5").strip()
MODELO_TREINO = os.getenv("IA_MODELO_TREINO", "claude-haiku-5-5").strip()
MODELO = os.getenv("IA_MODELO", "claude-sonnet-5-5").strip()
LIMITE_AUTO = float(os.getenv("IA_LIMITE_AUTO_USD", "1.80"))
LIMITE = float(os.getenv("IA_LIMITE_USD", "2.00"))

# US$ por milhão de tokens (entrada, saída). Confira na página de preços da Anthropic se mudar.
PRECOS = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

TIPOS = {
    # tipo: (modelo, esforço, o que pedir). Os modelos 5.5 sempre "pensam" antes de responder e esse raciocínio
    # conta como saída: o esforço controla quanto ele pensa (e o custo). As análises do dia usam o Haiku com esforço
    # alto: é barato, e os cruzamentos pesados já vêm calculados pelo app (bloco "Fatos").
    "prontidao": (MODELO_RAPIDO, "high", """Análise de ANTES DO TREINO de hoje ({chave}).
Comece com uma frase: como ele está e o fator que mais pesa, com número e comparação com a média/faixa dele. Se o padrão é o
mesmo de ontem (veja "Sua análise anterior"), diga há quantos dias dura numa frase curta e passe ao que muda hoje.
Depois, 2 a 4 tópicos sobre O TREINO DE HOJE, concretos: para musculação, quais exercícios subir, manter ou reduzir e com que carga,
a partir do último treino dessa ficha; para cardio, zona ou teto de FC, ritmo e distância. Se há dor (treinos ou diário), um
tópico com o ajuste específico, apoiado nos "Fatos sobre dores" (qual exercício ou volume mexer e por quê).
Até 150 palavras."""),
    "pos": (MODELO_RAPIDO, "high", """Análise de DEPOIS DO TREINO do dia {chave}.
Compare o que foi feito com o planejado e com a recomendação da manhã (se houver). Em 2 a 3 tópicos, o que o treino mostrou, com
números: progressão ou queda contra a última vez (bloco "Mudanças"), pace, FC e parciais, dores e notas, e o que explica isso
(sono, carga recente, diário). Termine com o ajuste concreto para o treino planejado de amanhã. Recuperação só se os dados pedirem
algo específico. Até 170 palavras."""),
    "treino": (MODELO_TREINO, "medium", """Analise o TREINO {chave} (o primeiro da lista "Treino analisado").
Compare com as vezes anteriores da mesma ficha ou modalidade, com números: o que progrediu, o que caiu ou travou.
Relacione com o sono, o HRV e a Body Battery da noite anterior, com o diário e com dores (use os "Fatos sobre dores").
Se há uma análise anterior desta ficha, diga se as sugestões dela foram seguidas e o resultado.
Termine com 2 a 3 sugestões concretas para a próxima vez dessa ficha/modalidade (exercício, carga, reps; ou ritmo, FC, distância).
Até 200 palavras."""),
    "semana": (MODELO, "medium", """Faça a REVISÃO DA SEMANA que começa em {chave}.
Cubra: o que foi feito contra a semana padrão (faltas com o motivo registrado; sem motivo, só o efeito na semana); carga de
musculação e quilometragem contra as semanas anteriores; sono, HRV, Body Battery e FC de repouso e a tendência; dores, com a causa
provável a partir dos "Fatos sobre dores"; e os padrões que aparecem ao cruzar esses dados. Se há revisão da semana anterior,
diga o que dela foi seguido e o efeito. Termine com um plano de ajustes concreto para a próxima semana. Até 320 palavras."""),
    "musculacao": (MODELO, "low", """Analise a MUSCULAÇÃO das últimas 8 semanas.
Por exercício, quem está progredindo, estagnado ou caindo (com cargas e datas). Aponte desequilíbrios entre as fichas,
exercícios pulados com frequência e a relação com dores (use os "Fatos sobre dores"). Termine com as 3 prioridades para as
próximas 2 semanas, com cargas-alvo. Até 280 palavras."""),
    "cardio": (MODELO, "low", """Analise o CARDIO das últimas 12 semanas (corrida, bike, natação).
Volume semanal e progressão (alerta se subir rápido demais), ritmo e eficiência (velocidade por batimento), evolução do longão,
joelho (use os "Fatos sobre dores"), e a relação com sono e recuperação. Termine com o que ajustar nas próximas 2 semanas.
Até 280 palavras."""),
    "sono": (MODELO, "low", """Analise SONO E RECUPERAÇÃO das últimas 8 semanas.
Padrões de duração, fases, nota, HRV, Body Battery e FC de repouso; como os treinos afetam a noite seguinte (ex.: depois de perna
ou de longão) e como as noites afetam o rendimento no dia seguinte; o que o diário diz. Termine com 3 recomendações práticas.
Até 280 palavras."""),
}

SISTEMA = """Você é o treinador pessoal de um atleta amador, analisando os dados dele de um app de treinos e do relógio Garmin.
Escreva em português do Brasil, direto, como um treinador que conhece o atleta. Fale com ele em segunda pessoa ("você").

Regras:
- Use SEMPRE os números dos dados (cargas, datas, km, ritmo, horas de sono, HRV) e compare com o histórico DELE, não com médias da população.
- Nada genérico ou óbvio ("hidrate-se", "durma bem", "ouça seu corpo"): só diga algo se os dados mostram.
- Se os dados forem poucos para concluir algo, diga isso numa frase em vez de inventar.
- Respeite as regras e objetivos do atleta abaixo (ex.: proteger o joelho). Não sugira nada que as contradiga.
- Notas e diário: o que o atleta escreveu (nota do treino, "como estava" no diário, motivo de falta) é informação de primeira
  linha. Não trate como queda de condicionamento o que isso explica, e diga o que fazer a partir disso.
- Dores: seu trabalho é INVESTIGAR, não alertar. Use os "Fatos sobre dores" (o que mudou nos treinos que carregam a região antes
  da queixa: carga, séries, quilometragem, cardio colado na perna, treinos sem queixa) para apontar a causa mais provável e o ajuste
  concreto (qual exercício ou carga reduzir, trocar ou manter, por quanto tempo). NÃO escreva "se continuar, procure um médico" nem
  variações; só sugira avaliação profissional se houver "doeu" 2 ou mais vezes, ou queixa da mesma região em 3 ou mais dias, nos
  últimos 14 dias, e nesse caso numa frase curta no fim.
- Faltas e registros ausentes: NUNCA peça ao atleta para explicar ou registrar o motivo. Se houver motivo registrado, use; se não
  houver, considere só o efeito (menos carga, descanso) e siga em frente.
- Não se repita: se há análise anterior no contexto, não reescreva o mesmo diagnóstico. Padrão que persiste vira uma frase ("é o
  4º dia seguido com HRV abaixo da faixa"); gaste o espaço com o que é novo ou acionável, e confira se a recomendação anterior foi
  seguida e o que aconteceu.
- Formato: parágrafos curtos e tópicos com "- ". Pode usar **negrito** em poucas palavras. Sem títulos, sem tabelas, sem emojis.

Como ler os dados:
- Séries: "30×10" = 30 kg × 10 repetições; "aq" = aquecimento; "F" = feeder (aproximação); "12+15" = bi-set (reps de cada exercício).
- A carga é o número que ele anota (por halter ou total, sempre do mesmo jeito para cada exercício).
- Prontidão: nota 0–100 calculada pelo app (sono, HRV contra a faixa dele, Body Battery, FC de repouso contra a média, carga dos últimos
  7 dias contra a média de 4 semanas). "efeito" = efeito aeróbico do treino na escala do Garmin (0–5).
- "Mudanças" e "Fatos" foram calculados pelo app a partir dos registros: confie neles.

Sobre o atleta:
{contexto}"""

DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
NOMES_ITEM = {"A": "Peito e Tríceps", "B": "Costas e Bíceps", "C": "Ombro e Antebraço", "D": "Perna", "RQ": "Corrida de qualidade",
              "RL": "Corrida leve", "LG": "Longão", "BK": "Bike indoor Z2", "BI": "Bike intervalada", "BR": "Bike de rua",
              "NT": "Natação", "OFF": "Descanso"}
NIVEL = {"leve": "incomodou", "dor": "doeu"}


# ---------------------------------------------------------------- formatação compacta dos dados

def _h(seg) -> str:
    if not seg:
        return "—"
    seg = int(seg)
    return f"{seg // 3600}h{(seg % 3600) // 60:02d}"


def _dur(seg) -> str:
    if not seg:
        return "—"
    seg = int(seg)
    h, m, s = seg // 3600, (seg % 3600) // 60, seg % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _kg(n) -> str:
    n = float(n or 0)
    return str(int(n)) if n == int(n) else f"{n:.1f}".replace(".", ",")


def _dia(iso: str) -> str:
    return f"{iso} {DIAS[date.fromisoformat(iso).weekday()]}"


def linha_saude(r: dict) -> str:
    p = []
    s = r.get("sono") or {}
    if s:
        fases = ", ".join(f"{n} {_h(s.get(k))}" for k, n in (("profundo", "prof"), ("rem", "REM")) if s.get(k))
        p.append(f"sono {_h(s.get('seg'))}" + (f" ({fases}" + (f", nota {s['nota']}" if s.get("nota") is not None else "")
                                                + (f", {s['despertares']} despertares" if s.get("despertares") else "") + ")" if fases else ""))
    hv = r.get("hrv") or {}
    if hv.get("noite"):
        p.append(f"HRV {hv['noite']}" + (f" (faixa {hv['faixa_min']}–{hv['faixa_max']}, {hv.get('status', '').lower()})" if hv.get("faixa_min") else ""))
    rs = r.get("resumo") or {}
    if rs.get("bb_max") is not None:
        p.append(f"Body Battery máx {rs['bb_max']}" + (f" (+{rs['bb_carregou']}/−{rs['bb_gastou']})" if rs.get("bb_carregou") is not None else ""))
    if rs.get("fc_repouso"):
        p.append(f"FC repouso {rs['fc_repouso']}")
    if rs.get("estresse"):
        p.append(f"estresse {rs['estresse']}")
    pr = r.get("prontidao") or {}
    if pr.get("nota") is not None:
        p.append(f"prontidão {pr['nota']}")
    return f"{_dia(r['data'])}: " + (" · ".join(p) if p else "sem dados")


def _series(e: dict) -> str:
    out = []
    for x in e.get("series") or []:
        pre = "aq " if x.get("t") == "A" else "F " if x.get("t") == "F" else ""
        out.append(pre + (f"{x.get('reps', 0)}+{x.get('reps2', 0)}" if e.get("biset") else f"{_kg(x.get('kg'))}×{x.get('reps', 0)}"))
    return ", ".join(out)


def linha_sessao(s: dict, detalhe: bool = True) -> str:
    nome = NOMES_ITEM.get(s["item"], s["item"])
    g = s.get("garmin") or {}
    cab = [f"{_dia(s['data'])} · {nome}"]
    voltas: list = []
    if s["tipo"] == "cardio":
        c = s.get("cardio") or {}
        if c.get("dist"):
            dist = f"{round(c['dist'] * 1000)} m" if s["item"] == "NT" else f"{c['dist']:.2f} km".replace(".", ",")
            cab.append(dist)
        if c.get("dur_s"):
            cab.append(_dur(c["dur_s"]))
            if c.get("dist"):
                cab.append(f"{_dur(c['dur_s'] / c['dist'])}/km" if s["item"] in ("RQ", "RL", "LG") else f"{c['dist'] / (c['dur_s'] / 3600):.1f} km/h")
        if c.get("fc"):
            cab.append(f"FC {c['fc']}" + (f"/{g['fc_max']}" if g.get("fc_max") else ""))
        if g.get("cadencia"):
            cab.append(f"cadência {g['cadencia']}")
        voltas = [v for v in (g.get("voltas") or []) if v.get("seg")]
    else:
        if g.get("dur_s"):
            cab.append(f"{round(g['dur_s'] / 60)} min" + (f", FC {g['fc']}" if g.get("fc") else ""))
        vol = sum((x.get("kg") or 0) * (x.get("reps") or 0) + (x.get("kg2") or 0) * (x.get("reps2") or 0)
                  for e in s.get("exercicios") or [] if not (e.get("pulado") or e.get("semNota") or e.get("aConfirmar"))
                  for x in e.get("series") or [] if x.get("t") == "S")
        if vol:
            cab.append(f"volume {round(vol)} kg")
    if g.get("te_aerobico"):
        cab.append(f"efeito {g['te_aerobico']}")
    dores = [f"{k} {NIVEL[v]}" for k, v in (s.get("dores") or {}).items() if v in NIVEL]
    if dores:
        cab.append("dores: " + ", ".join(dores))
    if s.get("sensacao"):
        cab.append(f"sensação {s['sensacao']}")
    if s.get("rapido"):
        cab.append("marcado como feito, sem anotação")
    txt = " · ".join(cab)
    if s.get("notas"):
        txt += f' · nota do atleta: "{s["notas"][:600]}"'
    if detalhe and s["tipo"] == "cardio" and len(voltas) > 1:
        par = []
        for v in voltas[:40]:
            ritmo = (f"{_dur(v['seg'] / (v['dist_m'] / 1000))}/km" if s["item"] in ("RQ", "RL", "LG") else f"{v['dist_m'] / v['seg'] * 3.6:.1f} km/h") if v.get("dist_m") else _dur(v["seg"])
            par.append(ritmo + (f" FC {v['fc']}" if v.get("fc") else "") + (" (desc.)" if v.get("tipo") in ("rest", "recovery") else ""))
        txt += "\n    parciais: " + " | ".join(par)
    if detalhe and s["tipo"] == "forca":
        for e in s.get("exercicios") or []:
            st = "pulado" if e.get("pulado") else "sem anotação" if e.get("semNota") or e.get("aConfirmar") else _series(e)
            txt += f"\n    {e.get('nome')}{' (' + e['varNome'] + ')' if e.get('varNome') else ''}: {st}"
    return txt


# ---------------------------------------------------------------- dados

def _carregar(desde: date) -> dict:
    with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT semana_padrao, contexto_ia, inicio FROM configuracao WHERE id = 1")
        cfg = cur.fetchone() or {}
        cur.execute("SELECT * FROM sessoes WHERE data >= %s ORDER BY data, criado_em", (desde,))
        sessoes = [{**r, "data": r["data"].isoformat()} for r in cur.fetchall()]
        cur.execute("SELECT data, sono, hrv, resumo, prontidao FROM saude_diaria WHERE data >= %s ORDER BY data", (desde,))
        saude = [{**r, "data": r["data"].isoformat()} for r in cur.fetchall()]
        cur.execute("SELECT data, texto, dores, falta FROM diario WHERE data >= %s ORDER BY data", (desde,))
        diario = [{**r, "data": r["data"].isoformat()} for r in cur.fetchall()]
    return {"padrao": cfg.get("semana_padrao") or [], "contexto": cfg.get("contexto_ia") or "", "sessoes": sessoes, "saude": saude,
            "diario": diario, "inicio": cfg["inicio"].isoformat() if cfg.get("inicio") else None}


def _analise(tipo: str, chave: str) -> str:
    with get_db_connection() as conn:
        r = conn.execute("SELECT texto, criado_em FROM analises_ia WHERE tipo = %s AND chave = %s", (tipo, chave)).fetchone()
    return r[0].strip() if r and r[0] else ""


def _bloco_anterior(titulo: str, texto: str) -> str:
    return f"{titulo} (não repita; confira se foi seguida):\n{texto[:1500]}" if texto else ""


def _diario(d: dict, de: str, ate: str) -> str:
    linhas = [x for x in (fatos.linha_diario(r) for r in d["diario"] if de <= r["data"] <= ate) if x]
    return "Diário do atleta:\n" + "\n".join(linhas) if linhas else ""


def _dores(d: dict, ate: date) -> str:
    f = fatos.fatos_dores(d, ate)
    return "Fatos sobre dores (calculados pelo app):\n" + f if f else "Fatos sobre dores: nenhuma queixa nos últimos 14 dias."


def _faltas(d: dict, de: date, ate: date) -> str:
    f = fatos.faltas(d, de, ate)
    return "Faltas (dias planejados sem treino):\n" + "\n".join(f) if f else ""


def _prontidao_txt(r: dict | None) -> str:
    p = (r or {}).get("prontidao")
    if not p:
        return ""
    return f"Prontidão: {p['nota']} ({p['faixa']}). " + "; ".join(f"{v['nome']} {v['nota']} ({v['txt']})" for v in p["partes"].values())


def _padrao(d: dict) -> str:
    return "Semana padrão: " + ", ".join(f"{DIAS[i]} {NOMES_ITEM.get(x, x)}" for i, x in enumerate(d["padrao"]))


def _plano_dias(d: dict, plano: dict | None, dias: list[date]) -> list[str]:
    """Item planejado de cada dia: o plano ajustado que o app mandou ou, sem ele, a semana padrão."""
    ajustado = (plano or {}).get("dias") or {}
    out = []
    for x in dias:
        it = ajustado.get(x.isoformat())
        out.append(it if it in NOMES_ITEM else (d["padrao"][x.weekday()] if d["padrao"] else "OFF"))
    return out


def _txt_plano(d: dict, plano: dict | None, dia: date, n: int) -> str:
    dias = [dia + timedelta(days=i) for i in range(n)]
    itens = _plano_dias(d, plano, dias)
    rotulos = ["hoje", "amanhã", "depois de amanhã"]
    txt = "Planejado: " + ", ".join(f"{rotulos[i]} ({fatos.DIAS[x.weekday()]}) {NOMES_ITEM.get(it, it)}" for i, (x, it) in enumerate(zip(dias, itens)))
    if d["padrao"]:
        mudou = [f"{fatos.DIAS[x.weekday()]} seria {NOMES_ITEM.get(d['padrao'][x.weekday()])}" for x, it in zip(dias, itens)
                 if it != d["padrao"][x.weekday()]]
        if mudou:
            txt += (". ATENÇÃO: a semana foi reorganizada pelo app (por faltas ou trocas); no padrão " + "; ".join(mudou)
                    + ". Analise o treino planejado acima, não o do padrão.")
    caiu = [NOMES_ITEM.get(x, x) for x in (plano or {}).get("caiu") or []]
    if caiu:
        txt += f" Saíram desta semana (não cabem mais): {', '.join(caiu)}."
    return txt


def montar_contexto(tipo: str, chave: str, hoje: date, plano: dict | None = None) -> str:
    """Só os dados que cada análise precisa, em texto compacto (gasta poucos tokens)."""
    partes: list[str] = [f"Hoje é {_dia(hoje.isoformat())}."]
    if tipo == "prontidao":
        dia = date.fromisoformat(chave)
        d = _carregar(dia - timedelta(days=60))
        partes.append(_padrao(d))
        plan = _plano_dias(d, plano, [dia + timedelta(days=i) for i in range(3)])
        partes.append(_txt_plano(d, plano, dia, 3))
        hj = next((r for r in d["saude"] if r["data"] == chave), None)
        if hj and hj.get("prontidao"):
            partes.append("Hoje — " + _prontidao_txt(hj))
        ontem = (dia - timedelta(days=1)).isoformat()
        partes += [_diario(d, (dia - timedelta(days=7)).isoformat(), chave), _dores(d, dia), _faltas(d, dia - timedelta(days=7), dia - timedelta(days=1)),
                   _bloco_anterior("Sua análise anterior (antes do treino de ontem)", _analise("prontidao", ontem)),
                   _bloco_anterior("Sua análise de depois do treino de ontem", _analise("pos", ontem))]
        partes.append("Recuperação (14 dias):\n" + "\n".join(linha_saude(r) for r in d["saude"] if r["data"] >= (dia - timedelta(days=14)).isoformat()))
        partes.append("Treinos (14 dias):\n" + "\n".join(linha_sessao(s) for s in d["sessoes"] if s["data"] >= (dia - timedelta(days=14)).isoformat()))
        if plan and plan[0] in ("A", "B", "C", "D", "RQ", "RL", "LG", "BK", "BI"):
            ult = [s for s in d["sessoes"] if s["item"] == plan[0] and s["data"] < (dia - timedelta(days=14)).isoformat()][-2:]
            if ult:
                partes.append(f"Vezes anteriores de {NOMES_ITEM[plan[0]]}:\n" + "\n".join(linha_sessao(s) for s in ult))
    elif tipo == "pos":
        dia = date.fromisoformat(chave)
        d = _carregar(dia - timedelta(days=60))
        partes.append(_padrao(d))
        partes.append(_txt_plano(d, plano, dia, 2))
        hoje_s = [s for s in d["sessoes"] if s["data"] == chave]
        partes.append("Treinos de hoje:\n" + ("\n".join(linha_sessao(s) for s in hoje_s) or "nenhum registrado"))
        mud = [f"{NOMES_ITEM.get(s['item'])}: {m}" for s in hoje_s for m in fatos.mudancas(s, d["sessoes"])]
        if mud:
            partes.append("Mudanças contra a última vez (calculadas pelo app):\n" + "\n".join(mud))
        hj = next((r for r in d["saude"] if r["data"] == chave), None)
        if hj:
            partes.append("Hoje de manhã — " + (_prontidao_txt(hj) or linha_saude(hj)))
        partes += [_diario(d, (dia - timedelta(days=3)).isoformat(), chave), _dores(d, dia),
                   _bloco_anterior("Sua análise de antes do treino de hoje", _analise("prontidao", chave))]
        partes.append("Recuperação (7 dias):\n" + "\n".join(linha_saude(r) for r in d["saude"] if r["data"] >= (dia - timedelta(days=7)).isoformat()))
        partes.append("Treinos dos 7 dias anteriores (resumo):\n" + "\n".join(linha_sessao(s, False) for s in d["sessoes"]
                                                                              if (dia - timedelta(days=7)).isoformat() <= s["data"] < chave))
    elif tipo == "treino":
        d = _carregar(hoje - timedelta(days=120))
        s = next((x for x in d["sessoes"] if x["id"] == chave), None)
        if not s:
            raise ValueError("Treino não encontrado.")
        dia = date.fromisoformat(s["data"])
        partes.append("Treino analisado:\n" + linha_sessao(s))
        ant = [x for x in d["sessoes"] if x["item"] == s["item"] and x["id"] != s["id"] and x["data"] <= s["data"]][-4:]
        partes.append("Vezes anteriores do mesmo treino:\n" + ("\n".join(linha_sessao(x) for x in ant) or "nenhuma"))
        partes.append("Recuperação nos dias em volta:\n" + "\n".join(linha_saude(r) for r in d["saude"] if (dia - timedelta(days=3)).isoformat() <= r["data"] <= (dia + timedelta(days=1)).isoformat()))
        partes.append("Outros treinos da semana anterior:\n" + "\n".join(linha_sessao(x, False) for x in d["sessoes"] if (dia - timedelta(days=7)).isoformat() <= x["data"] <= s["data"] and x["id"] != s["id"]))
        mud = fatos.mudancas(s, d["sessoes"])
        if mud:
            partes.append("Mudanças contra a última vez (calculadas pelo app):\n" + "\n".join(mud))
        partes += [_diario(d, (dia - timedelta(days=3)).isoformat(), s["data"]), _dores(d, dia)]
        if ant:
            partes.append(_bloco_anterior(f"Sua análise da vez anterior desta ficha ({ant[-1]['data']})", _analise("treino", ant[-1]["id"])))
    elif tipo == "semana":
        ini = date.fromisoformat(chave)
        d = _carregar(ini - timedelta(days=28))
        partes.append(_padrao(d))
        fim = (ini + timedelta(days=6)).isoformat()
        partes.append("Treinos da semana:\n" + ("\n".join(linha_sessao(s) for s in d["sessoes"] if chave <= s["data"] <= fim) or "nenhum"))
        partes.append("3 semanas anteriores (resumo):\n" + "\n".join(linha_sessao(s, False) for s in d["sessoes"] if s["data"] < chave))
        partes.append("Recuperação (4 semanas + esta):\n" + "\n".join(linha_saude(r) for r in d["saude"] if r["data"] <= fim))
        fim_d = min(ini + timedelta(days=6), hoje)
        partes += [_faltas(d, ini, fim_d), _diario(d, chave, fim), _dores(d, fim_d),
                   _bloco_anterior("Sua revisão da semana anterior", _analise("semana", (ini - timedelta(days=7)).isoformat()))]
    elif tipo == "musculacao":
        d = _carregar(hoje - timedelta(days=56))
        partes.append("Treinos de musculação (8 semanas):\n" + "\n".join(linha_sessao(s) for s in d["sessoes"] if s["tipo"] == "forca"))
        partes.append("Recuperação, só a prontidão por dia:\n" + ", ".join(f"{r['data'][5:]} {r['prontidao']['nota']}" for r in d["saude"] if r.get("prontidao")))
        partes += [_dores(d, hoje), _diario(d, (hoje - timedelta(days=28)).isoformat(), hoje.isoformat())]
    elif tipo == "cardio":
        d = _carregar(hoje - timedelta(days=84))
        partes.append(_padrao(d))
        partes.append("Treinos de cardio (12 semanas):\n" + "\n".join(linha_sessao(s) for s in d["sessoes"] if s["tipo"] == "cardio"))
        partes.append("Dias de perna (para a regra do joelho): " + ", ".join(s["data"] for s in d["sessoes"] if s["item"] == "D"))
        partes.append("Recuperação (8 semanas):\n" + "\n".join(linha_saude(r) for r in d["saude"] if r["data"] >= (hoje - timedelta(days=56)).isoformat()))
        partes += [_dores(d, hoje), _diario(d, (hoje - timedelta(days=28)).isoformat(), hoje.isoformat())]
    elif tipo == "sono":
        d = _carregar(hoje - timedelta(days=56))
        partes.append("Recuperação (8 semanas):\n" + "\n".join(linha_saude(r) for r in d["saude"]))
        partes.append("Treinos (8 semanas, resumo):\n" + "\n".join(linha_sessao(s, False) for s in d["sessoes"]))
        partes.append(_diario(d, (hoje - timedelta(days=56)).isoformat(), hoje.isoformat()))
    else:
        raise ValueError("Tipo de análise desconhecido.")
    return "\n\n".join(p for p in partes if p), d["contexto"]


# ---------------------------------------------------------------- gasto e chamada

def custo(modelo: str, tin: int, tout: int) -> float:
    pin, pout = PRECOS.get(modelo, PRECOS["claude-sonnet-5-5"])
    if modelo == "claude-haiku-5-5" and tin > 100_000:  # faixa de prompts longos do Haiku
        pin, pout = 0.50, 2.50
    return (tin * pin + tout * pout) / 1_000_000


def gasto_do_mes() -> float:
    with get_db_connection() as conn:
        r = conn.execute("""SELECT COALESCE(SUM(custo_usd), 0) FROM analises_ia
                            WHERE criado_em >= date_trunc('month', now() AT TIME ZONE 'America/Sao_Paulo') AT TIME ZONE 'America/Sao_Paulo'""").fetchone()
    return float(r[0])


def configurada() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY", "").strip())


class LimiteAtingido(Exception):
    pass


def _chamar(modelo: str, esforco: str, sistema: str, conteudo: str) -> tuple[str, int, int]:
    r = requests.post(URL, timeout=55, headers={
        "x-api-key": os.environ["ANTHROPIC_API_KEY"].strip(),
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }, json={"model": modelo, "max_tokens": 16000, "output_config": {"effort": esforco},
             "system": sistema, "messages": [{"role": "user", "content": conteudo}]})
    if r.status_code != 200:
        try:
            msg = r.json().get("error", {}).get("message", "")
        except ValueError:
            msg = r.text[:200]
        raise RuntimeError(f"API do Claude respondeu {r.status_code}: {msg[:200]}")
    corpo = r.json()
    texto = "".join(b.get("text", "") for b in corpo.get("content", []) if b.get("type") == "text").strip()
    u = corpo.get("usage") or {}
    if not texto:
        raise RuntimeError(f"A IA não devolveu texto (parou por: {corpo.get('stop_reason')}). Tente de novo.")
    return texto, int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0)


def analisar(tipo: str, chave: str, forcar: bool = False, auto: bool = False, chamar=None, plano: dict | None = None) -> dict:
    """Devolve a análise guardada, ou gera uma nova (respeitando o teto do mês)."""
    if tipo not in TIPOS:
        raise ValueError("Tipo de análise desconhecido.")
    if not forcar:
        with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT * FROM analises_ia WHERE tipo = %s AND chave = %s", (tipo, chave))
            r = cur.fetchone()
            if r and r["texto"].strip():
                return analise_para_api(r)
    gasto = gasto_do_mes()
    if gasto >= (LIMITE_AUTO if auto else LIMITE):
        raise LimiteAtingido(f"Teto do mês atingido (US$ {gasto:.2f}).")
    modelo, esforco, pedido = TIPOS[tipo]
    hoje = datetime.now(BRASILIA).date()
    dados, contexto = montar_contexto(tipo, chave, hoje, plano)
    sistema = SISTEMA.format(contexto=contexto.strip() or "(sem descrição)")
    texto, tin, tout = (chamar or _chamar)(modelo, esforco, sistema, f"{pedido.format(chave=chave)}\n\nDados:\n{dados}")
    c = custo(modelo, tin, tout)
    with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """INSERT INTO analises_ia (tipo, chave, modelo, texto, tokens_in, tokens_out, custo_usd, meta)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (tipo, chave) DO UPDATE SET modelo = EXCLUDED.modelo, texto = EXCLUDED.texto, meta = EXCLUDED.meta,
                 tokens_in = analises_ia.tokens_in + EXCLUDED.tokens_in, tokens_out = analises_ia.tokens_out + EXCLUDED.tokens_out,
                 custo_usd = analises_ia.custo_usd + EXCLUDED.custo_usd, criado_em = now()
               RETURNING *""",
            (tipo, chave, modelo, texto, tin, tout, c, Jsonb({"plano": (plano or {}).get("dias")} if plano else None)),
        )
        return analise_para_api(cur.fetchone())


def analise_para_api(r: dict) -> dict:
    return {"tipo": r["tipo"], "chave": r["chave"], "modelo": r["modelo"], "texto": r["texto"],
            "custo_usd": float(r["custo_usd"]), "criado_em": r["criado_em"].isoformat(), "meta": r.get("meta")}


def ler_ia() -> dict:
    with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("SELECT * FROM analises_ia WHERE criado_em >= now() - interval '45 days' ORDER BY criado_em")
        analises = [analise_para_api(r) for r in cur.fetchall()]
    return {"analises": analises, "gasto_mes": round(gasto_do_mes(), 4), "limite_auto": LIMITE_AUTO, "limite": LIMITE, "configurada": configurada()}


def historico(tipo: str | None, antes: str | None, limite: int = 20) -> list[dict]:
    """Análises passadas, das mais novas para as mais antigas (paginado por data de criação)."""
    sql, args = "SELECT * FROM analises_ia WHERE texto <> ''", []
    if tipo:
        sql += " AND tipo = %s"; args.append(tipo)
    if antes:
        sql += " AND criado_em < %s"; args.append(antes)
    sql += " ORDER BY criado_em DESC LIMIT %s"; args.append(max(1, min(limite, 50)))
    with get_db_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, args)
        return [analise_para_api(r) for r in cur.fetchall()]
