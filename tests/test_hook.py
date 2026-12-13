import json
import subprocess
import time
from types import SimpleNamespace

import pytest

import gen_rules_json
from conftest import REPO
from fakes import copy_plugin, fake_uv, shell_env, uv_calls

IN = '{"session_id":"s","hook_event_name":"SessionStart","source":"startup","cwd":"x"}'
GOOD = '{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"ok"}}'

@pytest.fixture
def hk(tmp_path):
    root, _ = copy_plugin(tmp_path)
    pb = tmp_path / "pathbin"; pb.mkdir()
    alumno = tmp_path / "Espanol"; (alumno / ".tutor").mkdir(parents=True)
    env = shell_env(tmp_path, pb) | {"CLAUDE_PLUGIN_ROOT": str(root)}
    return SimpleNamespace(root=root, pb=pb, alumno=alumno, env=env)

def hook(hk, cwd=None):
    t = time.monotonic()
    r = subprocess.run([str(hk.root / "hooks/session_start")], cwd=cwd or hk.alumno, input=IN,
                       env=hk.env, capture_output=True, text=True, timeout=15)
    return r, time.monotonic() - t

def assert_respaldo(r):   # 9.1 «Хук», случаи 1-3
    hso = json.loads(r.stdout)["hookSpecificOutput"]
    assert r.returncode == 0 and hso["hookEventName"] == "SessionStart"
    assert (REPO / "rules/tutor.md").read_text().rstrip() in hso["additionalContext"]
    assert r.stdout == (REPO / "rules/tutor.json").read_text()

def test_caso1_sin_uv(hk):
    assert_respaldo(hook(hk)[0])
@pytest.mark.parametrize("modo,code,out", [("garbage", 0, ""), ("ok", 0, ""), ("ok", 13, GOOD)])
def test_caso3_basura_vacio_o_fallo(hk, modo, code, out):
    fake_uv(hk.pb, modo, code=code, out=out)
    assert_respaldo(hook(hk)[0])
def test_caso4_sin_tutor(hk, tmp_path):
    fake_uv(hk.pb, "ok", out=GOOD)
    otra = tmp_path / "otra"; otra.mkdir()
    r, _ = hook(hk, cwd=otra)
    assert (r.returncode, r.stdout, uv_calls(hk.pb)) == (0, "", [])
def test_exito_pasa_stdin_y_salida(hk):
    fake_uv(hk.pb, "ok", out=GOOD)
    r, _ = hook(hk)
    assert (r.returncode, r.stdout) == (0, GOOD)
    [c] = uv_calls(hk.pb)
    assert c["stdin"] == IN and c["argv"][-2:] == ["estado", "--hook"]
def test_hooks_json(tmp_path):
    [grupo] = json.loads((REPO / "hooks/hooks.json").read_text())["hooks"]["SessionStart"]
    [h] = grupo["hooks"]
    assert "matcher" not in grupo and "args" not in h and (h["type"], h["timeout"]) == ("command", 10)
    root, _ = copy_plugin(tmp_path)
    r = subprocess.run(["/bin/sh", "-c", h["command"]], cwd=tmp_path, capture_output=True, text=True,
                       env=shell_env(tmp_path) | {"CLAUDE_PLUGIN_ROOT": str(root)})
    assert (r.returncode, r.stdout) == (0, "")   # 127 - путь разорван пробелом
def test_rules_json_sincronizado(cfg):
    md, c = (REPO / "rules/tutor.md").read_text(), gen_rules_json.canal(REPO / "scripts/tutorlib/ctx.py")
    assert (REPO / "rules/tutor.json").read_text() == gen_rules_json.render(md, c)
    assert len(gen_rules_json.build(md, c)["hookSpecificOutput"]["additionalContext"]) < cfg.CONTEXT_MAX
@pytest.mark.parametrize("canal,sm,en_ac", [("ambos", True, True), ("system", True, False), ("contexto", False, True)])
def test_build_por_canal(canal, sm, en_ac):
    out = gen_rules_json.build("# R", canal)
    ac = out["hookSpecificOutput"]["additionalContext"]
    assert ac.splitlines()[:2] == ["# R", ""] and ac.endswith(gen_rules_json.PEDIDO)
    assert (out.get("systemMessage") == gen_rules_json.FALLA, gen_rules_json.FALLA in ac) == (sm, en_ac)

def test_subcarpeta_y_sin_plugin_root(hk):                                       # M4, M5
    fake_uv(hk.pb, "ok", out=GOOD)
    sub = hk.alumno / "clases" / "2026"; sub.mkdir(parents=True)
    r, _ = hook(hk, cwd=sub)
    assert (r.returncode, r.stdout) == (0, GOOD)
    hk.env.pop("CLAUDE_PLUGIN_ROOT")
    r, _ = hook(hk)
    assert (r.returncode, r.stdout) == (0, GOOD)
def test_timeout_respaldo_y_sin_huerfanos(hk):                                   # M5, случай 2: идет около 5 с
    fake_uv(hk.pb, "slow", out=GOOD, delay=8)
    r, dt = hook(hk)
    assert_respaldo(r); assert dt < 9
    for _ in range(20):   # kill доходит не мгновенно
        if subprocess.run(["pgrep", "-f", str(hk.pb / "uv")], capture_output=True).returncode == 1:
            break
        time.sleep(0.05)
    else:
        pytest.fail("uv пережил хук")
def test_pasa_carpeta_del_alumno(hk):                                       # папка найдена вверх от cwd и отдана tutor как TUTOR_DIR
    (hk.pb / "uv").write_text('#!/bin/sh\ncat >/dev/null\nprintf \'{"hookSpecificOutput":{"hookEventName":"%s"}}\' "$TUTOR_DIR"\n')
    (hk.pb / "uv").chmod(0o755)
    sub = hk.alumno / "clases"; sub.mkdir()
    r, _ = hook(hk, cwd=sub)
    assert json.loads(r.stdout)["hookSpecificOutput"]["hookEventName"] == str(hk.alumno)
