import json
import plistlib
import subprocess
import sys

import pytest

from tutorlib import lanzador
from tutorlib.ctx import Ctx


def con_plugin(ctx, tmp_path, nombre="plugin 1 español"):
    plugin = tmp_path / nombre
    (plugin / "assets").mkdir(parents=True, exist_ok=True)
    (plugin / "assets/dashboard.icns").write_bytes(b"icns")
    (plugin / "assets/dashboard.ico").write_bytes(b"ico")
    return Ctx(**{**ctx.__dict__, "plugin": plugin})


def log(c):
    p = c.tdir / "log.txt"
    return p.read_text(encoding="utf-8") if p.exists() else ""


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")


def test_mac_paquete(ctx, tmp_path, mac):
    c = con_plugin(ctx, tmp_path)
    lanzador.asegurar(c)
    app = c.root / "DASHBOARD.app/Contents"
    info = plistlib.loads((app / "Info.plist").read_bytes())
    assert info["CFBundleExecutable"] == "DASHBOARD" and info["CFBundleIconFile"] == "dashboard"
    assert info["LSUIElement"] is True and info[lanzador.MARCA] is True
    assert (app / "Resources/dashboard.icns").read_bytes() == b"icns"
    sh = app / "MacOS/DASHBOARD"
    assert sh.stat().st_mode & 0o111 == 0o111
    txt = sh.read_text(encoding="utf-8")
    assert f"tutor='{c.plugin}/bin/tutor'" in txt and f"TUTOR_DIR={c.root} " in txt
    assert subprocess.run(["sh", "-n", str(sh)]).returncode == 0
    assert log(c) == ""


def test_mac_sin_cambios_no_escribe(ctx, tmp_path, mac):
    c = con_plugin(ctx, tmp_path)
    lanzador.asegurar(c)
    sh = c.root / "DASHBOARD.app/Contents/MacOS/DASHBOARD"
    antes = sh.stat().st_mtime_ns
    lanzador.asegurar(c)
    assert sh.stat().st_mtime_ns == antes


def test_mac_reescribe_si_cambia_plugin(ctx, tmp_path, mac):
    lanzador.asegurar(con_plugin(ctx, tmp_path, "v1"))
    c2 = con_plugin(ctx, tmp_path, "v2")
    lanzador.asegurar(c2)
    assert "/v2/bin/tutor" in (c2.root / "DASHBOARD.app/Contents/MacOS/DASHBOARD").read_text(encoding="utf-8")


def test_mac_ajeno_intacto(ctx, tmp_path, mac):
    c = con_plugin(ctx, tmp_path)
    ajeno = c.root / "DASHBOARD.app/Contents"
    ajeno.mkdir(parents=True)
    (ajeno / "Info.plist").write_bytes(plistlib.dumps({"CFBundleName": "mio"}))
    lanzador.asegurar(c)
    assert not (ajeno / "MacOS").exists() and "FileExistsError" in log(c)


def test_mac_sin_icono_y_errores_no_propagan(ctx, tmp_path, mac):
    c = con_plugin(ctx, tmp_path)
    (c.plugin / "assets/dashboard.icns").unlink()
    lanzador.asegurar(c)
    assert not (c.root / "DASHBOARD.app").exists() and log(c) == ""
    (c.plugin / "assets/dashboard.icns").write_bytes(b"icns")
    (c.root / "DASHBOARD.app").write_text("файл вместо папки")   # сбой записи уходит в журнал, а не наружу
    lanzador.asegurar(c)
    assert "lanzador" in log(c)


@pytest.fixture
def win(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    uv = tmp_path / "uv.exe"
    uv.write_text("")
    monkeypatch.setattr(lanzador, "_uv", lambda: str(uv))
    llamadas = []

    def ps(env):
        llamadas.append(env)
        (tmp_path / "Espanol" / "DASHBOARD.lnk").write_bytes(b"lnk")
    monkeypatch.setattr(lanzador, "_powershell", ps)
    return llamadas, uv


def test_windows_crea_y_no_repite(ctx, tmp_path, win):
    llamadas, uv = win
    c = con_plugin(ctx, tmp_path)
    lanzador.asegurar(c)
    lanzador.asegurar(c)
    assert len(llamadas) == 1
    e = llamadas[0]
    assert e["L_TARGET"] == str(uv) and e["L_CWD"] == str(c.root) and e["L_ICON"].endswith("dashboard.ico")
    assert e["L_ARGS"] == f'run --quiet --script "{c.plugin / "scripts/tutor.py"}" panel'
    assert "L_LNK" not in json.loads((c.tdir / "lanzador.json").read_text(encoding="utf-8"))
    lanzador.asegurar(con_plugin(ctx, tmp_path, "v2"))
    assert len(llamadas) == 2


def test_windows_ajeno_y_sin_uv(ctx, tmp_path, win, monkeypatch):
    llamadas, _ = win
    (ctx.root / "DASHBOARD.lnk").write_bytes(b"mio")
    lanzador.asegurar(con_plugin(ctx, tmp_path))
    assert llamadas == [] and "FileExistsError" in log(ctx)
    (ctx.root / "DASHBOARD.lnk").unlink()
    monkeypatch.setattr(lanzador, "_uv", lambda: None)
    lanzador.asegurar(con_plugin(ctx, tmp_path))
    assert llamadas == [] and "FileNotFoundError" in log(ctx)


def test_windows_powershell_args(monkeypatch):
    visto = {}
    monkeypatch.setattr(subprocess, "Popen", lambda a, **kw: visto.update(a=a, **kw))
    lanzador.powershell_real({"L_LNK": "x"})
    assert visto["a"][:4] == ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
    assert "CreateShortcut($env:L_LNK)" in visto["a"][4] and "WindowStyle=7" in visto["a"][4]
    assert "timeout" not in visto and visto["creationflags"] and visto["env"]["L_LNK"] == "x"   # хук не ждет PowerShell


def test_mac_chmod_y_plist_primero(ctx, tmp_path, mac):
    c = con_plugin(ctx, tmp_path)
    lanzador.asegurar(c)
    sh = ctx.root / "DASHBOARD.app/Contents/MacOS/DASHBOARD"
    sh.chmod(0o644)   # прерванный chmod прошлого раза
    (ctx.root / "DASHBOARD.app/Contents/Resources/dashboard.icns").unlink()   # и недописанный бандл
    lanzador.asegurar(c)
    assert sh.stat().st_mode & 0o777 == 0o755 and (ctx.root / "DASHBOARD.app/Contents/Resources/dashboard.icns").is_file()
