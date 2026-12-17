"""tutor panel отдельным процессом: отвязанный сервер не держит трубы вызывающего (Codex: capture_output) и живет после него."""
import http.client
import json
import os
import signal
import subprocess
import sys
import time

import pytest

from conftest import REPO
from fakes import shell_env


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


@pytest.mark.skipif(sys.platform != "darwin", reason="BROWSER=true подменяет браузер только в webbrowser (Mac); Linux - через xdg-open")
def test_panel_con_capture_output(tmp_path):
    root = tmp_path / "Espanol"
    (root / ".tutor").mkdir(parents=True)
    # BROWSER=true: webbrowser вызывает /usr/bin/true вместо браузера
    env = {**shell_env(tmp_path), "TUTOR_DIR": str(root), "BROWSER": "true"}
    t = time.monotonic()
    p = subprocess.run([sys.executable, str(REPO / "scripts/tutor.py"), "panel"], cwd=root, env=env,
                       capture_output=True, text=True, timeout=30)
    x = json.loads((root / ".tutor/servidor.json").read_text("utf-8"))
    try:
        assert p.returncode == 0 and p.stdout.startswith("Панель открыта в браузере.") and p.stderr == "", p.stdout
        assert time.monotonic() - t < 15 and _vivo(x["pid"])   # родитель вышел, сервер жив
        c = http.client.HTTPConnection("127.0.0.1", x["port"], timeout=5)
        c.request("POST", "/api/apagar", body=json.dumps({"secreto": x["secret"]}),
                  headers={"X-Tutor": "1", "Content-Type": "application/json"})
        assert c.getresponse().status == 200
        fin = time.monotonic() + 10
        while _vivo(x["pid"]) and time.monotonic() < fin:
            time.sleep(0.1)
        assert not _vivo(x["pid"]) and not (root / ".tutor/servidor.json").exists()
        assert (root / "dashboard.html").exists()   # при выходе сервер перерисовал панель
    finally:
        if _vivo(x["pid"]):
            os.kill(x["pid"], signal.SIGKILL)
