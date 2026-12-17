"""Сервер MCP для Codex отдельным процессом: те же команды, что у bin/tutor, без оболочки."""
import json
import os
import subprocess
import sys

from conftest import REPO


def hablar(tdir, *mensajes):
    r = subprocess.run([sys.executable, str(REPO / "scripts/tutor.py"), "mcp"], cwd=tdir, text=True, encoding="utf-8",
                       input="".join((m if isinstance(m, str) else json.dumps(m)) + "\n" for m in mensajes),
                       capture_output=True, timeout=60, env={**os.environ, "TZ": "Europe/Madrid"})
    assert r.returncode == 0, r.stderr
    return [json.loads(x) for x in r.stdout.splitlines()]


def llamada(i, comando, nombre="tutor"):
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": nombre, "arguments": {"comando": comando}}}


def test_protocolo(tdir):
    ini, roto, lista, malo, otro = hablar(
        tdir, {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"}, "no es json",
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, llamada(2, "estado", "otra"), {"jsonrpc": "2.0", "id": 3, "method": "x"})
    assert ini["result"]["protocolVersion"] == "2025-03-26" and ini["result"]["capabilities"] == {"tools": {}}
    assert [t["name"] for t in lista["result"]["tools"]] == ["tutor"]
    assert [x["error"]["code"] for x in (roto, malo, otro)] == [-32700, -32602, -32601]


def test_comandos(tdir):
    cmd = """tutor clase --json '{"palabras": [{"es": "el billete", "ru": ["билет"]}]}'"""
    r = [x["result"] for x in hablar(tdir, llamada(1, cmd), llamada(2, "estado"), llamada(3, "tutor nada"),
                                     llamada(4, "tutor clase --json '{"), llamada(5, "tutor estado; touch hack"), llamada(6, "tutor estado --apertura"))]
    assert not r[0]["isError"] and "билет" in (tdir / ".tutor/vocab.json").read_text(encoding="utf-8")
    assert "palabras: 1" in r[1]["content"][0]["text"]
    assert all(x["isError"] and "(код 10)" in x["content"][0]["text"] for x in r[2:5]) and not (tdir / "hack").exists()
    t = r[5]["content"][0]["text"]
    assert t.startswith("Состояние ученика:") and "Знакомство не начато" in t and "# Правила репетитора" not in t
