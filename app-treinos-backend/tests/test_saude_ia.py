"""Fase 3: sono/HRV/Body Battery, nota de prontidão e análises com IA (sem chamar a API de verdade)."""
import datetime as dt


def sono(seg=25200, nota=80):
    return {"calendarDate": "x", "sleepTimeSeconds": seg, "deepSleepSeconds": 5400, "lightSleepSeconds": 14000, "remSleepSeconds": 5800,
            "awakeSleepSeconds": 600, "awakeCount": 2, "avgHeartRate": 50.0, "averageRespirationValue": 14.2, "avgSleepStress": 12.0,
            "sleepScores": {"overall": {"value": nota, "qualifierKey": "GOOD"}}, "sleepNeed": {"actual": 480}}


class SaudeFalsa:
    def get_daily_sleep(self, d):
        return sono(21600 if d == dt.date.today() else 27000, 60 if d == dt.date.today() else 82)

    def get_daily_hrv(self, d):
        return {"hrvSummary": {"lastNightAvg": 44 if d == dt.date.today() else 55, "weeklyAvg": 54,
                               "baseline": {"balancedLow": 50, "balancedUpper": 62}, "status": "BALANCED"}}

    def get_daily_summaries(self, a, b):
        out, d = [], a
        while d <= b:
            out.append({"calendarDate": d.isoformat(), "bodyBattery": {"maxValue": 55 if d == dt.date.today() else 85, "minValue": 10,
                        "chargedValue": 50, "drainedValue": 60, "latestValue": 40},
                        "heartRate": {"restingValue": 56 if d == dt.date.today() else 50}, "stress": {"avgLevel": 30},
                        "intensityMinutes": {"moderate": 40, "vigorous": 10}})
            d += dt.timedelta(days=1)
        return {"data": out}


def test_extrair():
    from src.saude import extrair_hrv, extrair_resumos, extrair_sono
    assert extrair_sono(sono())["nota"] == 80 and extrair_sono({"dailySleepDTO": sono()})["rem"] == 5800
    assert extrair_sono({}) is None and extrair_hrv({}) is None
    assert extrair_hrv({"hrvSummary": {"lastNightAvg": 50, "baseline": {"balancedLow": 45, "balancedUpper": 60}}})["faixa_max"] == 60
    assert extrair_resumos({"data": [{"calendarDate": "2026-11-20", "bodyBattery": {"maxValue": 80}}]})["2026-11-20"]["bb_max"] == 80


def test_coletar_e_prontidao(cliente):
    from src import saude
    hoje = dt.date.today()
    n, erros = saude.coletar(SaudeFalsa(), hoje - dt.timedelta(days=20), hoje)
    assert n == 21 and not erros
    cliente.post("/api/v1/sessoes", json={"id": "c1", "data": (hoje - dt.timedelta(days=1)).isoformat(), "item": "LG",
                                          "cardio": {"dist": 16, "dur_s": 5700, "fc": 150}, "dores": {"joelho": "dor"}})
    saude.recalcular_prontidao([hoje - dt.timedelta(days=1), hoje])
    e = cliente.get("/api/v1/estado").json()
    dias = {r["data"]: r for r in e["saude"]}
    p_hoje, p_ontem = dias[hoje.isoformat()]["prontidao"], dias[(hoje - dt.timedelta(days=1)).isoformat()]["prontidao"]
    assert p_ontem["nota"] > p_hoje["nota"]                     # noite pior, HRV abaixo da faixa, FC de repouso subiu
    assert p_hoje["partes"]["hrv"]["nota"] < 75 and p_hoje["dor_recente"] == ["joelho"]
    assert set(p_hoje["partes"]) >= {"sono", "hrv", "bb", "fc"}
    assert e["contexto_ia"] and e["ia"]["gasto_mes"] == 0 and e["ia"]["configurada"] is False


def test_analises(cliente, monkeypatch):
    from src import ia, saude
    hoje = dt.date.today()
    saude.coletar(SaudeFalsa(), hoje - dt.timedelta(days=3), hoje)
    saude.recalcular_prontidao([hoje])
    cliente.post("/api/v1/sessoes", json={"id": "f1", "data": hoje.isoformat(), "item": "C", "garmin": {"atividade": "1", "dur_s": 3600, "fc": 118},
                                          "exercicios": [{"id": "x", "nome": "Desenvolvimento", "variante": 0,
                                                          "series": [{"t": "A", "kg": 10, "reps": 20}, {"t": "S", "kg": 30, "reps": 12}]}]})
    pedidos = []

    def falso(modelo, esforco, sistema, conteudo):
        pedidos.append((modelo, sistema, conteudo))
        return "Texto da análise.", 4000, 500

    monkeypatch.setattr(ia, "_chamar", falso)
    a = ia.analisar("prontidao", hoje.isoformat())
    assert a["modelo"] == "claude-haiku-5-5" and abs(a["custo_usd"] - (4000 * 0.10 + 500 * 0.50) / 1e6) < 1e-9
    assert "Hoje — Prontidão" in pedidos[0][2] and "Protejo o joelho" in pedidos[0][1]
    assert ia.analisar("prontidao", hoje.isoformat())["texto"] == "Texto da análise." and len(pedidos) == 1   # guardada
    cliente.post("/api/v1/sessoes", json={"id": "r1", "data": hoje.isoformat(), "item": "LG", "notas": "Parei cedo: estava passando mal.",
                                          "cardio": {"dist": 2.9, "dur_s": 1308}, "garmin": {"atividade": "9", "voltas": [
                                              {"dist_m": 1000, "seg": 450, "fc": 150}, {"dist_m": 1000, "seg": 470, "fc": 158}]}})
    ia.analisar("treino", "r1")
    assert 'nota do atleta: "Parei cedo' in pedidos[-1][2] and "parciais: 7:30/km FC 150 | 7:50/km FC 158" in pedidos[-1][2]
    assert "Notas e diário" in pedidos[-1][1]
    t = ia.analisar("treino", "f1")
    assert t["modelo"] == "claude-haiku-5-5" and "aq 10×20, 30×12" in pedidos[-1][2]
    ia.analisar("treino", "f1", forcar=True)                                                                  # refazer soma o custo
    assert ia.analisar("musculacao", "x")["modelo"] == "claude-sonnet-5-5"
    assert ia.gasto_do_mes() == round(4 * ia.custo("claude-haiku-5-5", 4000, 500) + ia.custo("claude-sonnet-5-5", 4000, 500), 6)

    monkeypatch.setattr(ia, "LIMITE_AUTO", 0.01)
    try:
        ia.analisar("semana", "2026-11-16", auto=True)
        raise AssertionError("deveria parar no teto automático")
    except ia.LimiteAtingido:
        pass
    assert ia.analisar("semana", "2026-11-16")["texto"]                                                       # pedida por você passa

    assert cliente.post("/api/v1/ia/sono", json={"chave": hoje.isoformat()}).status_code == 503              # sem chave configurada
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    r = cliente.post("/api/v1/ia/sono", json={"chave": hoje.isoformat()})
    assert r.status_code == 200 and r.json()["gasto_mes"] > 0
    assert cliente.post("/api/v1/ia/treino", json={"chave": "nao-existe"}).status_code == 404
    e = cliente.get("/api/v1/estado").json()["ia"]
    assert len(e["analises"]) == 6 and e["configurada"] is True
    assert cliente.put("/api/v1/configuracao", json={"contexto_ia": "Meta: meia maratona em abril."}).status_code == 204
    assert cliente.get("/api/v1/estado").json()["contexto_ia"] == "Meta: meia maratona em abril."


def test_diario_fatos_e_pos(cliente, monkeypatch):
    from src import fatos, ia, saude
    hoje = dt.date.today()
    d = lambda n: (hoje - dt.timedelta(days=n)).isoformat()  # noqa: E731
    cliente.put("/api/v1/configuracao", json={"inicio": d(20)})
    ex = lambda kg: [{"id": "lp", "nome": "Leg press", "variante": 0, "series": [{"t": "S", "kg": kg, "reps": 10}] * 3}]  # noqa: E731
    cliente.post("/api/v1/sessoes", json={"id": "p1", "data": d(9), "item": "D", "exercicios": ex(200)})
    cliente.post("/api/v1/sessoes", json={"id": "p2", "data": d(2), "item": "D", "exercicios": ex(240), "dores": {"joelho": "leve"}})
    cliente.post("/api/v1/sessoes", json={"id": "c1", "data": d(1), "item": "RL", "cardio": {"dist": 8, "dur_s": 2880}})
    assert cliente.put(f"/api/v1/diario/{hoje.isoformat()}", json={"texto": "Acordei com o quadril travado", "dores": {"quadril": "dor"}}).status_code == 204
    assert cliente.put(f"/api/v1/diario/{d(3)}", json={"falta": {"motivos": ["cansaco", "dor"], "nota": "dormi 4h"}}).status_code == 204
    assert cliente.put(f"/api/v1/diario/{d(4)}", json={"falta": {"motivo": "xx"}}).status_code == 422
    e = cliente.get("/api/v1/estado").json()
    assert {r["data"] for r in e["diario"]} == {hoje.isoformat(), d(3)}

    carga = ia._carregar(hoje - dt.timedelta(days=60))
    f = fatos.fatos_dores(carga, hoje)
    assert "Joelho:" in f and "Leg press: carga 200→240 kg (+20%)" in f and "Quadril:" in f and "diário (doeu)" in f
    assert "Cardio no dia seguinte à perna" in f
    falt = fatos.faltas(carga, hoje - dt.timedelta(days=6), hoje - dt.timedelta(days=1))
    assert any("motivo: cansaço + dor/lesão" in x for x in falt)
    assert cliente.put(f"/api/v1/diario/{d(5)}", json={"falta": {"motivo": "viagem"}}).status_code == 204   # formato antigo
    assert cliente.put(f"/api/v1/diario/{d(6)}", json={"falta": {"motivos": []}}).status_code == 422

    saude.coletar(type("S", (), {"get_daily_sleep": lambda s, x: {}, "get_daily_hrv": lambda s, x: {},
                                  "get_daily_summaries": lambda s, a, b: {"data": [{"calendarDate": hoje.isoformat(), "bodyBattery": {"maxValue": 70}}]}})(),
                  hoje, hoje)
    saude.recalcular_prontidao([hoje])
    assert "quadril" in next(r for r in cliente.get("/api/v1/estado").json()["saude"] if r["data"] == hoje.isoformat())["prontidao"]["dor_recente"]

    pedidos = []
    monkeypatch.setattr(ia, "_chamar", lambda m, e, si, c: (pedidos.append((m, e, si, c)) or "Análise.", 1000, 100))
    ia.analisar("prontidao", hoje.isoformat())
    a = ia.analisar("pos", hoje.isoformat())
    m, esforco, sistema, conteudo = pedidos[-1]
    assert a["tipo"] == "pos" and m == "claude-haiku-5-5" and esforco == "high"
    assert "Sua análise de antes do treino de hoje" in conteudo and "Acordei com o quadril travado" in conteudo
    assert "NUNCA peça ao atleta" in sistema and "INVESTIGAR" in sistema
    ia.analisar("treino", "p2")
    assert "Mudanças contra a última vez" in pedidos[-1][3] and "200→240" in pedidos[-1][3]
    ia.analisar("semana", (hoje - dt.timedelta(days=hoje.weekday())).isoformat())
    assert "Faltas" in pedidos[-1][3] or hoje.weekday() < 4
    h = cliente.get("/api/v1/ia/historico", params={"tipo": "pos"}).json()
    assert [x["tipo"] for x in h] == ["pos"]
    assert len(cliente.get("/api/v1/ia/historico", params={"limite": 2}).json()) == 2
    assert cliente.put(f"/api/v1/diario/{hoje.isoformat()}", json={}).status_code == 204   # vazio apaga
    assert hoje.isoformat() not in {r["data"] for r in cliente.get("/api/v1/estado").json()["diario"]}


def test_plano_ajustado(cliente, monkeypatch):
    from src import ia
    hoje = dt.date.today()
    pedidos = []
    monkeypatch.setattr(ia, "_chamar", lambda m, e, si, c: (pedidos.append(c) or "Análise.", 100, 10))
    padrao_hoje = ia._carregar(hoje)["padrao"][hoje.weekday()]
    outro = "D" if padrao_hoje != "D" else "A"
    plano = {"dias": {hoje.isoformat(): outro}, "caiu": ["BK"]}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "teste")
    r = cliente.post("/api/v1/ia/prontidao", json={"chave": hoje.isoformat(), "plano": plano}).json()
    assert f"hoje ({ia.fatos.DIAS[hoje.weekday()]}) {ia.NOMES_ITEM[outro]}" in pedidos[-1]
    assert "reorganizada" in pedidos[-1] and f"seria {ia.NOMES_ITEM[padrao_hoje]}" in pedidos[-1] and "Bike indoor Z2" in pedidos[-1]
    assert r["meta"] == {"plano": {hoje.isoformat(): outro}}
    ia.analisar("pos", hoje.isoformat())                                  # sem plano: vale o padrão, sem aviso
    assert "reorganizada" not in pedidos[-1]
