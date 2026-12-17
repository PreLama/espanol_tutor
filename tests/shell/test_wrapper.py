import os
import subprocess
from types import SimpleNamespace

import pytest

from fakes import copy_plugin, fake_uv, shell_env, uv_calls
from conftest import REPO

NET = "репетитор не запустился: проверь интернет и повтори; не помогло - запусти «Обновить репетитора» в папке занятий (код 12)"

@pytest.fixture
def sb(tmp_path):
    root, brew = copy_plugin(tmp_path)
    pb = tmp_path / "pathbin"; pb.mkdir()
    return SimpleNamespace(tmp=tmp_path, root=root, brew=brew, pb=pb, env=shell_env(tmp_path, pb))
def tutor(sb, *args, stdin=""):
    return subprocess.run([str(sb.root / "bin/tutor"), *args], input=stdin, env=sb.env,
                          capture_output=True, text=True, timeout=30)

def test_sin_uv(sb):
    r = tutor(sb, "estado")
    assert (r.returncode, r.stdout.splitlines(), r.stderr) == (12, ["Репетитор установлен не до конца: запусти «Обновить репетитора» в папке занятий (код 12)"], "")
def test_sin_red_una_linea(sb):
    fake_uv(sb.pb, "no_net")
    r = tutor(sb, "estado")
    assert (r.returncode, r.stdout.splitlines(), r.stderr) == (12, [NET], "")   # текста uv нет
    a, b = uv_calls(sb.pb)
    assert a["argv"][:4] == ["run", "--quiet", "--offline", "--script"] and a["http_timeout"] is None
    assert b["argv"][:3] == ["run", "--quiet", "--script"] and b["http_timeout"] == "5"
def test_reintento_exitoso_recibe_stdin(sb):
    fake_uv(sb.pb, "cache_miss", out="listo")
    r = tutor(sb, "clase", stdin='{"unidad": 5}')
    assert (r.returncode, r.stdout, r.stderr) == (0, "listo", "")
    assert [c["stdin"] for c in uv_calls(sb.pb)] == [None, '{"unidad": 5}']
@pytest.mark.parametrize("miss,llamadas,rc", [(0, 1, 0), (1, 2, 0), (2, 2, 0), (9, 1, 12), (14, 1, 12), (128, 1, 12),
    (10, 1, 10), (11, 1, 11), (12, 1, 12), (13, 1, 13), (129, 1, 129), (137, 1, 137)])
def test_reintento_por_codigo(sb, miss, llamadas, rc):
    fake_uv(sb.pb, "cache_miss", miss_code=miss)
    assert (tutor(sb, "estado").returncode, len(uv_calls(sb.pb))) == (rc, llamadas)
@pytest.mark.parametrize("code,out", [(10, "x (код 10)"), (13, "x (код 13)"), (137, "")])
def test_reintento_pasa_codigo(sb, code, out):   # повтор: 10-13 и больше 128 без строки «нет интернета»
    fake_uv(sb.pb, "cache_miss", code=code, out=out)
    r = tutor(sb, "estado")
    cortado = "команда репетитора прервана, запись не подтверждена (код 137)\n" if code > 128 else ""
    assert (r.returncode, r.stdout, len(uv_calls(sb.pb))) == (code, out + cortado, 2)
def test_estado_hook_sin_reintento(sb):
    fake_uv(sb.pb, "cache_miss")
    r = tutor(sb, "estado", "--hook")
    assert r.returncode == 2 and r.stdout == "" and len(uv_calls(sb.pb)) == 1
def test_git_bash(sb):   # имитация: путь к скрипту переводит cygpath, TZ из Git Bash не доходит до Python
    fake_uv(sb.pb, "ok", out="ok")
    (sb.pb / "uname").write_text("#!/bin/sh\necho MINGW64_NT-10.0\n"); (sb.pb / "cygpath").write_text('#!/bin/sh\necho "C:$2"\n')
    for f in ("uname", "cygpath"): (sb.pb / f).chmod(0o755)
    sb.env["TZ"] = "Europe/Madrid"   # так ее задает Git Bash
    assert tutor(sb, "tema", "buscar", "/ser/").stdout == "ok"
    (c,) = uv_calls(sb.pb)
    assert c["argv"][4:] == ["C:" + str(sb.root / "scripts/tutor.py"), "tema", "buscar", "/ser/"]
    assert (c["tz"], c["conv"]) == (None, "*")
def test_por_path_con_espacios(sb):   # как Bash-инструмент: имя tutor через PATH
    fake_uv(sb.pb, "ok", out="ok")
    env = shell_env(sb.tmp, sb.root / "bin", sb.pb)
    r = subprocess.run(["/bin/sh", "-c", "tutor tema buscar 'por para'"], env=env, capture_output=True, text=True, input="", timeout=30)
    assert r.stdout == "ok"
    assert uv_calls(sb.pb)[0]["argv"] == ["run", "--quiet", "--offline", "--script",
                                          str(sb.root / "scripts/tutor.py"), "tema", "buscar", "por para"]
def test_orden_de_busqueda(sb):
    home = sb.tmp / "home/.local/bin"
    for d, nombre in ((home, "home"), (sb.brew, "brew"), (sb.pb, "path")):
        fake_uv(d, "ok", out=nombre)
    for nombre, d in (("home", home), ("brew", sb.brew), ("path", None)):
        assert tutor(sb, "estado").stdout == nombre
        if d: (d / "uv").unlink()
def test_bin_tutor_en_repo():
    assert (REPO / "bin/tutor").read_text().count("/opt/homebrew/bin/uv") == 1   # шов copy_plugin
    assert os.access(REPO / "bin/tutor", os.X_OK)

def test_log_de_uv_en_carpeta_del_alumno(sb):                                     # последняя строка stderr uv - в .tutor/log.txt
    alumno = sb.tmp / "alumno"; (alumno / ".tutor").mkdir(parents=True)
    fake_uv(sb.pb, "no_net")
    r = subprocess.run([str(sb.root / "bin/tutor"), "estado"], env=sb.env, cwd=alumno, capture_output=True, text=True, timeout=30)
    assert (r.returncode, r.stderr) == (12, "")
    [linea] = (alumno / ".tutor/log.txt").read_text().splitlines()
    assert linea.endswith("tutor 12 uv: error: Failed to fetch: fsrs==6.3.4 (offline)")
    fuera = sb.tmp / "fuera"; fuera.mkdir()
    subprocess.run([str(sb.root / "bin/tutor"), "estado"], env=sb.env, cwd=fuera, capture_output=True, text=True, timeout=30)
    assert not (fuera / ".tutor").exists() and not (fuera / "log.txt").exists()
