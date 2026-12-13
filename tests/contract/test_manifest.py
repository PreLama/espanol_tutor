import json

from conftest import REPO


def test_manifiestos():
    p = json.loads((REPO / ".claude-plugin/plugin.json").read_text())
    m = json.loads((REPO / ".claude-plugin/marketplace.json").read_text())
    [e] = m["plugins"]
    assert p["name"] == m["name"] == e["name"] == "espanol" and e["source"] == "./" and m["owner"]["name"]
    assert all("version" not in x for x in (p, m, m.get("metadata", {}), e))
