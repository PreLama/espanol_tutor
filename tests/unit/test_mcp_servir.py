"""Сервер MCP в процессе: сбой одного вызова дает ошибку JSON-RPC, а не конец сервера."""
import io
import json

from tutorlib import mcp


def test_fallo_de_llamada_no_tumba_el_servidor(monkeypatch, capsys):
    def boom(_c):
        raise PermissionError("WinError 5")
    monkeypatch.setattr(mcp, "llamar", boom)
    pedidos = [{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "tutor", "arguments": {"comando": "estado"}}},
               {"jsonrpc": "2.0", "id": 2, "method": "ping"}, [1]]
    monkeypatch.setattr(mcp.sys, "stdin", io.StringIO("".join(json.dumps(m) + "\n" for m in pedidos) + "\n"))
    assert mcp.servir() == 0
    caido, ping, lote = [json.loads(x) for x in capsys.readouterr().out.splitlines()]
    assert caido["id"] == 1 and caido["error"]["code"] == -32603 and ping["result"] == {}
    assert lote["error"]["code"] == -32600
