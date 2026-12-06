"""Pede o token do Garmin a partir do SEU computador e grava no banco, para a Lambda usar.

Por quê: o Garmin passou a recusar (HTTP 500) a troca da chave pelo token quando o pedido sai da AWS, mas aceita
da sua internet. O token vale ~24 h; a Lambda de sincronização já lê o token do banco antes de tentar pedir um.

Uso (na pasta app-treinos-backend):
    py scripts\\enviar_token_garmin.py
Roda sozinho pela tarefa agendada do Windows (ao ligar o PC e 2x por dia). O resultado fica em
enviar_token_garmin.log, nesta pasta.

Precisa de:
- a chave no arquivo ~/.config/garmin/connect-personal-api-key (ou na variável GARMIN_PERSONAL_API_KEY);
- DATABASE_URL (a mesma da Lambda) no arquivo .env desta pasta ou na variável de ambiente.
Nada é mostrado na tela além da validade do token.
"""
from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

PASTA = Path(__file__).resolve().parent.parent
LOG = PASTA / "enviar_token_garmin.log"


def log(msg: str) -> None:
    """Mostra na tela (se houver) e guarda no log (mantém só as últimas 200 linhas)."""
    linha = f"{datetime.now():%d/%m/%Y %H:%M} {msg}"
    if sys.stdout:
        print(linha)
    antigas = LOG.read_text(encoding="utf-8").splitlines()[-199:] if LOG.exists() else []
    LOG.write_text("\n".join(antigas + [linha]) + "\n", encoding="utf-8")


def main() -> int:
    try:
        return enviar()
    except Exception as e:  # noqa: BLE001
        log(f"ERRO: {type(e).__name__}: {e}")
        return 1


def enviar() -> int:
    try:
        from dotenv import load_dotenv
        load_dotenv(PASTA / ".env")
    except ImportError:
        pass
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        log("Falta DATABASE_URL: coloque no arquivo .env da pasta app-treinos-backend (a mesma da Lambda).")
        return 1
    try:
        import psycopg
        from garmin_personal_api import PersonalApiAuthenticator, resolve_api_key
    except ImportError as e:
        log(f"Falta uma biblioteca ({e.name}). Rode: py -m pip install garmin-connect-personal-api-python \"psycopg[binary]\" python-dotenv")
        return 1

    chave = resolve_api_key()
    # logo depois de ligar o PC a internet pode não estar pronta: até 4 tentativas, 1 minuto entre elas
    for tentativa in range(1, 5):
        try:
            with PersonalApiAuthenticator() as auth:
                token = auth.obtain_token(chave, force_refresh=True)
            break
        except Exception as e:  # noqa: BLE001
            if tentativa == 4:
                raise
            log(f"tentativa {tentativa} falhou ({type(e).__name__}); nova em 1 minuto")
            time.sleep(60)
    validade = datetime.fromtimestamp(token.expires_at, tz=timezone.utc)
    with psycopg.connect(url) as conn:
        conn.execute("UPDATE garmin_estado SET token = %s, token_expira = %s WHERE id = 1", (token.access_token, validade))
    local = validade.astimezone()
    log(f"Token gravado no banco. Vale até {local:%d/%m %H:%M}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
