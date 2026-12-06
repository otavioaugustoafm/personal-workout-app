"""Fase 2: traz as atividades do Garmin para o banco.

Roda numa Lambda separada (handler `src.garmin.handler`), de hora em hora pelo EventBridge Scheduler,
e também pelo botão "Sincronizar agora" do app. Só ESTA Lambda conhece a chave do Garmin.

O que ela faz: lista as atividades dos últimos dias, guarda as que ainda não estão no banco e, na
musculação, lê as séries do arquivo .FIT. Ela nunca mexe nas suas sessões: quem decide o que entra
é você, confirmando no app.
"""
from __future__ import annotations

import io
import os
import zipfile
from datetime import date, datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from src.database import get_db_connection

BRASILIA = timezone(timedelta(hours=-3))

# Tipos do Garmin que o app entende. O resto (caminhada, yoga...) é ignorado.
TIPOS = {
    "strength_training": "forca",
    "running": "corrida", "treadmill_running": "corrida", "trail_running": "corrida", "track_running": "corrida",
    "indoor_cycling": "bike", "virtual_ride": "bike",
    "cycling": "bikerua", "road_biking": "bikerua", "mountain_biking": "bikerua", "gravel_cycling": "bikerua",
    "lap_swimming": "natacao", "open_water_swimming": "natacao", "swimming": "natacao",
}


# ---------------------------------------------------------------- leitura do .FIT

def primeiro(v):
    """Alguns campos do FIT vêm como lista (ex.: ['shoulder_press']); fica com o primeiro valor."""
    if isinstance(v, (list, tuple)):
        return v[0] if v else None
    return v


def texto_limpo(v) -> str:
    """Textos do FIT às vezes vêm numa lista com lixo binário depois; pega o primeiro texto legível."""
    itens = v if isinstance(v, (list, tuple)) else [v]
    for item in itens:
        if isinstance(item, str) and item.strip() and item.isprintable():
            return item.strip()
    return ""


def ler_fit(arquivo_zip: bytes) -> dict:
    """Abre o ZIP que o Garmin entrega e decodifica o primeiro .FIT."""
    from garmin_fit_sdk import Decoder, Stream

    z = zipfile.ZipFile(io.BytesIO(arquivo_zip))
    for nome in z.namelist():
        if nome.lower().endswith(".fit"):
            mensagens, _erros = Decoder(Stream.from_byte_array(bytearray(z.read(nome)))).read()
            return mensagens
    raise ValueError("O arquivo da atividade não tem .FIT")


def montar_exercicios(mensagens: dict, passos_api: list | None = None) -> list[dict]:
    """Agrupa as séries ativas por exercício, na ordem em que foram feitas.

    Cada grupo: passo do treino, categoria, nome (da biblioteca do Garmin), descrição (que você escreve
    no passo do treino no Garmin Connect), séries (reps, kg) e se foi pulado (tudo zerado).
    Nenhuma série é descartada pela duração: você costuma marcar as séries em sequência no fim.
    """
    titulos: dict[tuple, str] = {}
    for t in mensagens.get("exercise_title_mesgs") or []:
        titulos[(str(t.get("exercise_category")), str(t.get("exercise_name")))] = texto_limpo(t.get("wkt_step_name"))
    passos = {p.get("message_index"): p for p in mensagens.get("workout_step_mesgs") or []}
    notas_api: dict[int, str] = {}
    for treino in passos_api or []:
        for i, st in enumerate((treino or {}).get("steps") or []):
            if st.get("notes"):
                notas_api[st.get("stepIndex") or i] = str(st["notes"]).strip()

    grupos: list[dict] = []
    for s in mensagens.get("set_mesgs") or []:
        if str(s.get("set_type")).lower() not in ("active", "1"):
            continue
        passo = s.get("wkt_step_index")
        cat, sub = primeiro(s.get("category")), primeiro(s.get("category_subtype"))
        chave = (passo, str(cat), str(sub))
        if not grupos or grupos[-1]["_chave"] != chave:
            grupos.append({"_chave": chave, "passo": passo, "categoria": str(cat) if cat is not None else "",
                           "nome": titulos.get((str(cat), str(sub))) or "", "series": []})
        peso = s.get("weight")
        grupos[-1]["series"].append({"reps": int(s.get("repetitions") or 0),
                                     "kg": round(float(peso), 1) if isinstance(peso, (int, float)) else 0.0})
    for g in grupos:
        g.pop("_chave")
        p = passos.get(g["passo"]) or {}
        g["descricao"] = texto_limpo(p.get("notes")) or notas_api.get(g["passo"], "")
        g["pulado"] = all(x["reps"] == 0 and x["kg"] == 0 for x in g["series"])
    return grupos


def voltas_do_fit(mensagens: dict) -> list[dict]:
    """Parciais (voltas) de uma atividade de cardio: normalmente 1 km cada, ou o que o treino/botão de volta marcou."""
    out = []
    for v in mensagens.get("lap_mesgs") or []:
        dist, seg = v.get("total_distance"), v.get("total_timer_time") or v.get("total_elapsed_time")
        if not seg:
            continue
        cad = v.get("avg_cadence")
        if cad and str(primeiro(v.get("sport"))).lower() == "running":   # no FIT a corrida vem em passadas por perna
            cad = (cad + (v.get("avg_fractional_cadence") or 0)) * 2
        out.append({
            "dist_m": round(dist) if isinstance(dist, (int, float)) else None,
            "seg": round(seg, 1),
            "fc": round(v["avg_heart_rate"]) if v.get("avg_heart_rate") else None,
            "fc_max": round(v["max_heart_rate"]) if v.get("max_heart_rate") else None,
            "cadencia": round(cad) if cad else None,
            "subida": round(v["total_ascent"]) if v.get("total_ascent") else None,
            "tipo": str(primeiro(v.get("intensity")) or "active").lower(),
        })
    return out


def resumo_da_lista(a: dict) -> dict:
    """Só o que o app usa, de um item da lista de atividades."""
    dist = a.get("distance") or 0

    def num(chave):
        v = a.get(chave)
        return round(float(v), 1) if isinstance(v, (int, float)) and v else None

    return {
        "nome": a.get("activityName") or "",
        "dist_km": round(dist / 1000, 2) if dist else None,
        "dur_s": round(a["duration"]) if a.get("duration") else None,
        "fc": round(a["averageHR"]) if a.get("averageHR") else None,
        "fc_max": round(a["maxHR"]) if a.get("maxHR") else None,
        "calorias": round(a["calories"]) if a.get("calories") else None,
        "te_aerobico": num("aerobicTrainingEffect"),
        "te_anaerobico": num("anaerobicTrainingEffect"),
        "cadencia": round(a["averageRunningCadenceInStepsPerMinute"]) if a.get("averageRunningCadenceInStepsPerMinute") else None,
        "elevacao_m": num("elevationGain"),
        "inicio": a.get("startTimeLocal") or "",
    }


# ---------------------------------------------------------------- sincronização

def _status_http(e: Exception) -> int | None:
    return getattr(e, "status_code", None)


def _token(chave: str) -> str:
    """Token de acesso do Garmin, reaproveitado pelo banco enquanto vale.

    O /tmp da Lambda some quando ela esfria; sem guardar no banco, quase toda execução pedia um token novo
    (umas 24 por dia) e o Garmin passou a recusar com erro 500. Agora é um pedido por dia, com até 3 tentativas.
    """
    import time

    from garmin_personal_api import PersonalApiAuthenticator

    with get_db_connection() as conn:
        r = conn.execute("SELECT token FROM garmin_estado WHERE id = 1 AND token IS NOT NULL "
                         "AND token_expira > now() + interval '30 minutes'").fetchone()
    if r:
        return r[0]
    ultimo: Exception | None = None
    for espera in (0, 5):
        time.sleep(espera)
        try:
            with PersonalApiAuthenticator(bearer_token_cache_file="/tmp/garmin-token.json") as auth:
                t = auth.obtain_token(chave)
            break
        except Exception as e:  # noqa: BLE001
            ultimo = e
            st = _status_http(e)
            if st is not None and st < 500:   # 4xx: chave errada ou revogada; não adianta repetir
                raise
    else:
        raise ultimo  # type: ignore[misc]
    with get_db_connection() as conn:
        conn.execute("UPDATE garmin_estado SET token = %s, token_expira = to_timestamp(%s) WHERE id = 1", (t.access_token, t.expires_at))
    return t.access_token


def _cliente(chave: str):
    from garmin_personal_api import GarminPersonalApiClient
    return GarminPersonalApiClient(_token(chave))


def _esquecer_token() -> None:
    with get_db_connection() as conn:
        conn.execute("UPDATE garmin_estado SET token = NULL, token_expira = NULL WHERE id = 1")


def resposta_do_garmin(e: Exception) -> str:
    """O texto que o Garmin mandou junto com o erro (ajuda a saber se é firewall, chave etc.)."""
    t = getattr(e, "response_text", None) or ""
    return " ".join(str(t).split())[:400]


def mensagem_de_erro(e: Exception) -> str:
    """O que o app mostra quando a sincronização falha."""
    st = _status_http(e)
    if st is not None and st >= 500:
        # o Garmin recusa a troca da chave quando o pedido sai da AWS: quem renova o token é o seu computador
        return ("O acesso ao Garmin venceu e só o seu computador consegue renová-lo. Ligue o computador "
                "(a tarefa agendada renova sozinha) ou rode scripts\\enviar_token_garmin.py; depois toque em Sincronizar agora.")
    if st in (401, 403):
        return f"O Garmin recusou o acesso (HTTP {st}). Confira se a chave pessoal ainda está ativa no Garmin Connect."
    return f"{type(e).__name__}: {e}"


def sincronizar(dias: int = 3, cliente=None) -> dict:
    """Busca as atividades dos últimos `dias` e guarda as novas. Devolve quantas entraram."""
    hoje = datetime.now(BRASILIA).date()
    inicio = hoje - timedelta(days=dias)
    if cliente is None:
        chave = os.getenv("GARMIN_PERSONAL_API_KEY", "").strip()
        if not chave:
            raise RuntimeError("GARMIN_PERSONAL_API_KEY não configurada nesta Lambda.")
        cliente = _cliente(chave)

    novas = 0
    with cliente as c:
        atividades: list[dict] = []
        pagina = 0
        while True:
            lote = c.search_activities(start=pagina * 100, limit=100, start_date=inicio, end_date=hoje) or []
            atividades += lote
            if len(lote) < 100:
                break
            pagina += 1
        atividades = [a for a in atividades if ((a.get("activityType") or {}).get("typeKey")) in TIPOS]
        if atividades:
            with get_db_connection() as conn:
                ids = [int(a["activityId"]) for a in atividades]
                ja = {r[0] for r in conn.execute("SELECT id FROM garmin_atividades WHERE id = ANY(%s)", (ids,)).fetchall()}
            for a in atividades:
                aid = int(a["activityId"])
                if aid in ja:
                    continue
                tipo = a["activityType"]["typeKey"]
                exercicios = None
                if TIPOS[tipo] == "forca":
                    try:
                        passos_api = c.get_activity_workouts(aid)
                    except Exception:  # noqa: BLE001 - o treino planejado é só para a descrição; sem ele, segue
                        passos_api = None
                    if isinstance(passos_api, dict):
                        passos_api = [passos_api]
                    # se o .FIT ainda não estiver pronto, não grava: tenta de novo na próxima hora
                    exercicios = montar_exercicios(ler_fit(c.download_activity(aid)), passos_api)
                voltas = None
                if TIPOS[tipo] != "forca":
                    try:
                        voltas = voltas_do_fit(ler_fit(c.download_activity(aid)))
                    except Exception:  # noqa: BLE001 - sem parciais a atividade entra mesmo assim; tenta de novo depois
                        voltas = None
                data = (a.get("startTimeLocal") or hoje.isoformat())[:10]
                with get_db_connection() as conn:
                    conn.execute(
                        """INSERT INTO garmin_atividades (id, data, tipo, resumo, exercicios, voltas)
                           VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING""",
                        (aid, data, tipo, Jsonb(resumo_da_lista(a)), Jsonb(exercicios) if exercicios is not None else None,
                         Jsonb(voltas) if voltas is not None else None),
                    )
                novas += 1
            # completa as parciais das atividades de cardio que entraram antes (e das sessões já confirmadas com elas)
            for a in atividades:
                aid = int(a["activityId"])
                if aid not in ja or TIPOS[a["activityType"]["typeKey"]] == "forca":
                    continue
                with get_db_connection() as conn:
                    falta = conn.execute("SELECT 1 FROM garmin_atividades WHERE id = %s AND voltas IS NULL", (aid,)).fetchone()
                if not falta:
                    continue
                try:
                    voltas = voltas_do_fit(ler_fit(c.download_activity(aid)))
                except Exception:  # noqa: BLE001
                    continue
                with get_db_connection() as conn:
                    conn.execute("UPDATE garmin_atividades SET voltas = %s WHERE id = %s", (Jsonb(voltas), aid))
                    conn.execute("""UPDATE sessoes SET garmin = garmin || jsonb_build_object('voltas', %s::jsonb)
                                    WHERE garmin->>'atividade' = %s""", (Jsonb(voltas), str(aid)))

        # sono, HRV, Body Battery: os mesmos dias (a primeira carga, com "dias", traz o histórico)
        # (de hora em hora só ontem e hoje: o sono de dias anteriores não muda mais)
        from src import saude
        inicio_saude = inicio if dias > 3 else hoje - timedelta(days=1)
        dias_saude, erros_saude = saude.coletar(c, inicio_saude, hoje)
    saude.recalcular_prontidao([inicio_saude + timedelta(days=i) for i in range((hoje - inicio_saude).days + 1)])
    resultado = {"novas": novas, "vistas": len(atividades), "dias_saude": dias_saude}
    if erros_saude:
        resultado["erros_saude"] = erros_saude[:10]
    return resultado


def _registrar(erro: str | None) -> None:
    expira = os.getenv("GARMIN_CHAVE_EXPIRA", "").strip() or None
    if expira:
        date.fromisoformat(expira)  # formato AAAA-MM-DD
    with get_db_connection() as conn:
        if erro is None:
            conn.execute("UPDATE garmin_estado SET ultima_sync = now(), ultimo_erro = NULL, chave_expira = %s WHERE id = 1", (expira,))
        else:
            conn.execute("UPDATE garmin_estado SET ultimo_erro = %s, chave_expira = %s WHERE id = 1", (erro[:300], expira))


def handler(event, context):
    """Ponto de entrada da Lambda de sincronização. Evento opcional: {"dias": 30} para buscar mais para trás."""
    dias = 3
    if isinstance(event, dict) and event.get("dias"):
        dias = max(1, min(int(event["dias"]), 90))
    try:
        resultado = sincronizar(dias)
    except Exception as e:  # noqa: BLE001
        # a mensagem do erro vai para o app; a chave nunca aparece nela
        print(f"Falha na sincronização: {type(e).__name__} {_status_http(e)} | resposta do Garmin: {resposta_do_garmin(e)!r}")
        if _status_http(e) in (401, 403):
            _esquecer_token()   # o token guardado pode ter sido invalidado; na próxima, pede outro
        _registrar(mensagem_de_erro(e).replace(os.getenv("GARMIN_PERSONAL_API_KEY", "") or "\0", "***"))
        if _status_http(e) is not None:
            raise RuntimeError(f"{mensagem_de_erro(e)} | resposta do Garmin: {resposta_do_garmin(e) or '(vazia)'}") from e
        raise
    _registrar(None)
    return resultado
