import json
import subprocess

from conftest import REPO


def test_manifiestos():
    p = json.loads((REPO / ".claude-plugin/plugin.json").read_text())
    m = json.loads((REPO / ".claude-plugin/marketplace.json").read_text())
    [e] = m["plugins"]
    assert p["name"] == m["name"] == e["name"] == "espanol" and e["source"] == "./" and m["owner"]["name"]
    assert all("version" not in x for x in (p, m, m.get("metadata", {}), e))


def test_fin_de_linea():   # с CRLF от Git for Windows bin/tutor и хук не запускаются
    r = subprocess.run(["git", "check-attr", "eol", "bin/tutor", "hooks/session_start", "instalar.sh", "templates/actualizar.cmd"],
                       cwd=REPO, capture_output=True, text=True).stdout
    assert [x.rsplit(" ", 1)[1] for x in r.splitlines()] == ["lf", "lf", "lf", "crlf"]
