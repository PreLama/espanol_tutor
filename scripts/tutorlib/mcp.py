"""Сервер MCP для Codex: один инструмент tutor со строкой команды, как в скиллах.

Codex не кладет bin/ плагина в PATH, а его песочница закрывает кеш uv, сеть и AnkiConnect. Сервер работает вне
песочницы, а строку разбирает shlex без оболочки: вызов одинаков на Mac и в Windows, чужую команду так не запустить.
"""
import json
import shlex
import subprocess
import sys
from pathlib import Path

from tutorlib.codigos import BAD_CALL

TUTOR = Path(__file__).resolve().parents[1] / "tutor.py"
HERRAMIENTA = {
    "name": "tutor",
    "description": "Команда репетитора испанского: состояние ученика, запись уроков, слов и результатов.",
    "inputSchema": {"type": "object", "required": ["comando"], "additionalProperties": False, "properties": {
        "comando": {"type": "string", "description": "Вся строка, как в скиллах: tutor clase --json '{\"unidad\": \"5\"}'"}}},
}


def llamar(comando: str) -> tuple[str, int]:
    try:
        argv = shlex.split(comando)
    except ValueError:
        return f"неверный вызов: не закрыта кавычка (код {BAD_CALL})", BAD_CALL
    if argv[:1] == ["tutor"]:
        argv = argv[1:]
    # отдельный процесс, как у bin/tutor: сбой команды не роняет сервер
    r = subprocess.run([sys.executable, str(TUTOR), *argv], stdin=subprocess.DEVNULL, capture_output=True,
                       encoding="utf-8", errors="replace")
    if r.returncode in (0, 10, 11, 12, 13):
        return r.stdout, r.returncode
    return f"{r.stdout}команда репетитора прервана, запись не подтверждена (код {r.returncode})", r.returncode


def responder(m: dict) -> dict | None:
    """Ответ на сообщение JSON-RPC; уведомление (без id) - None."""
    if "id" not in m:
        return None
    metodo, p = m.get("method"), m.get("params") or {}
    if metodo == "initialize":
        res = {"protocolVersion": p.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
               "serverInfo": {"name": "espanol", "version": "1"}}
    elif metodo == "ping":
        res = {}
    elif metodo == "tools/list":
        res = {"tools": [HERRAMIENTA]}
    elif metodo == "tools/call":
        if p.get("name") != "tutor" or not isinstance((p.get("arguments") or {}).get("comando"), str):
            return _error(m["id"], -32602, "unknown tool or no comando")
        texto, rc = llamar(p["arguments"]["comando"])
        res = {"content": [{"type": "text", "text": texto}], "isError": rc != 0}
    else:
        return _error(m["id"], -32601, "unknown method")
    return {"jsonrpc": "2.0", "id": m["id"], "result": res}


def _error(id_, code: int, msg: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": msg}}


def servir() -> int:
    for ln in sys.stdin:
        if not ln.strip():
            continue
        try:
            m = json.loads(ln)
        except ValueError:
            r = _error(None, -32700, "parse error")
        else:
            try:   # сбой одного вызова (антивирус не дал запустить процесс и т.п.) не роняет сервер
                r = responder(m) if isinstance(m, dict) else _error(None, -32600, "invalid request")
            except Exception as exc:
                r = _error(m.get("id") if isinstance(m, dict) else None, -32603, f"{type(exc).__name__}")
        if r:
            print(json.dumps(r, ensure_ascii=False), flush=True)
    return 0
