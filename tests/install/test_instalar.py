import json, os, shutil, subprocess, sys, tarfile
from pathlib import Path

import pytest
from conftest import REPO


SHA = "0123456789ab" + "c" * 28   # коммит архива: git archive пишет его в заголовок

# --- подставное окружение: curl, xcode-select, claude, uv пишут вызовы в fake/calls.jsonl ---
LOGGER = """import json, os, sys
def log(cmd):
    with open({log!r}, "a", encoding="utf-8") as f:
        f.write(json.dumps({{"cmd": cmd, "argv": sys.argv[1:], "cwd": os.getcwd()}}) + "\\n")
"""
CURL = """
log("curl")
a = sys.argv[1:]
url = next(x for x in a if x.startswith("http"))
out = a[a.index("-o") + 1] if "-o" in a else None
if "/archive/" in url and url.endswith(".tar.gz"):
    data = open({fake!r} + "/a.tgz", "rb").read()
elif url == "https://astral.sh/uv/install.sh":
    data = b'[ "$UV_NO_MODIFY_PATH" = 1 ] || exit 3; mkdir -p "$UV_INSTALL_DIR" && cp {fake}/uv "$UV_INSTALL_DIR/uv"\\n'
elif url == "https://claude.ai/install.sh":
    data = b'mkdir -p "$HOME/.local/bin" && cp {fake}/claude "$HOME/.local/bin/claude"\\n'
elif url.startswith("https://raw.githubusercontent.com/") and url.endswith("/instalar.sh"):
    data = open({instalar!r}, "rb").read()
else:
    sys.exit(22)
if out:
    open(out, "wb").write(data)
else:
    sys.stdout.buffer.write(data)
"""
CLAUDE = """
log("claude")
a = sys.argv[1:]
st = {fake!r} + "/claude.json"
s_path = os.path.join(os.getcwd(), ".claude", "settings.local.json")
def settings(f):
    os.makedirs(os.path.dirname(s_path), exist_ok=True)
    s = json.load(open(s_path)) if os.path.exists(s_path) and open(s_path).read().strip() else {{}}
    f(s)
    json.dump(s, open(s_path, "w"))
if a == ["plugin", "marketplace", "add", "--help"]:
    print("" if {viejo!r} in os.path.realpath(sys.argv[0]) else "--scope <scope>")
elif a[:3] == ["plugin", "marketplace", "add"] and a[4:] == ["--scope", "local"]:
    r, _, f = a[3].partition("#")
    settings(lambda s: s.setdefault("extraKnownMarketplaces", {{}}).update(
        espanol={{"source": {{"source": "github", "repo": r, "ref": f}}}}))
elif a == ["plugin", "install", "espanol@espanol", "--scope", "local"]:
    if os.environ.get("FAKE_FALLA") == "install":
        sys.stderr.write("fatal: causa real\\n"); sys.exit(1)
    settings(lambda s: s.setdefault("enabledPlugins", {{}}).update({{"espanol@espanol": True}}))
    json.dump({{"cwd": os.getcwd()}}, open(st, "w"))
elif a == ["plugin", "list", "--json"]:
    if os.environ.get("FAKE_FALLA") == "lista":
        print("{{}}"); sys.exit(0)
    fila = lambda i, sc, **kw: {{"id": i, "scope": sc, "enabled": True, "version": "1", "installPath": "/p", **kw}}
    lista = [fila("superpowers@claude-plugins-official", "user")]
    if os.path.exists(st):
        lista.append(fila("espanol@espanol", "local", projectPath=json.load(open(st))["cwd"]))
    print(json.dumps(lista))
elif a in (["plugin", "marketplace", "update", "espanol"], ["plugin", "update", "espanol@espanol", "--scope", "local"]):
    pass
else:
    sys.exit(2)
"""
# osascript: ответы окон из FAKE_OSA по очереди через "|"; cancel - «Отменить», без FAKE_OSA - нет графики
OSA = """
log("osascript")
r = os.environ.get("FAKE_OSA", "nogui").split("|")
nf = {fake!r} + "/osa_n"
n = int(open(nf).read()) if os.path.exists(nf) else 0
open(nf, "w").write(str(n + 1))
x = r[min(n, len(r) - 1)]
if x in ("cancel", "nogui"):
    sys.stderr.write("execution error: User canceled. (-128)\\n" if x == "cancel" else "no GUI\\n"); sys.exit(1)
print(x)
"""
UV = """
log("uv")
a = sys.argv[1:]
if a == ["python", "install", "3.12"]:
    sys.exit(0)
py = next(i for i, x in enumerate(a) if x.endswith(".py"))
if a[py].endswith("/tutor.py") and a[-1] != "mcp":
    sys.exit(12)
os.execv({exe!r}, [{exe!r}, *a[py:]])
"""

def _fake(path, cuerpo, **kw):
    path.write_text(f"#!{sys.executable}\n" + LOGGER.format(log=kw["log"]) + cuerpo.format(**kw), encoding="utf-8")
    path.chmod(0o755)

@pytest.fixture
def entorno(tmp_path):
    home, binp, fake, t = tmp_path / "home", tmp_path / "bin", tmp_path / "fake", tmp_path / "t"
    for d in (home, binp, fake, t, tmp_path / "Claude.app"):
        d.mkdir()
    log = fake / "calls.jsonl"
    with tarfile.open(fake / "a.tgz", "w:gz", format=tarfile.PAX_FORMAT, pax_headers={"comment": SHA}) as tar:
        for d in ("scripts", "templates", "guias", "NOVEDADES.md", "rules", "skills", "curriculum"):
            tar.add(REPO / d, f"espanol_tutor-x/{d}", filter=lambda ti: None if "__pycache__" in ti.name else ti)
    kw = dict(log=str(log), fake=str(fake), instalar=str(REPO / "instalar.sh"), exe=sys.executable, viejo="/viejo/")
    _fake(binp / "curl", CURL, **kw)
    _fake(fake / "claude", CLAUDE, **kw)
    _fake(fake / "uv", UV, **kw)
    _fake(binp / "osascript", OSA, **kw)
    shutil.copy2(fake / "claude", binp / "claude")
    (binp / "xcode-select").write_text("#!/bin/sh\n[ -z \"$FAKE_SIN_CLT\" ]\n"); (binp / "xcode-select").chmod(0o755)
    env = {"HOME": str(home), "PATH": f"{binp}:/usr/bin:/bin", "CLAUDE_APP": str(tmp_path / "Claude.app"),
           "TMPDIR": str(t), "LANG": "en_US.UTF-8"}
    return env, home / "Alumna", log

INSTALL, UPDATE = (["plugin", v, "espanol@espanol", "--scope", "local"] for v in ("install", "update"))
def correr(env, *a, **kw): return subprocess.run(["/bin/bash", str(REPO / "instalar.sh"), *a], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, **kw)
def calls(log, cmd): return [(x["argv"], Path(x["cwd"]).resolve()) for x in map(json.loads, log.read_text().splitlines()) if x["cmd"] == cmd]
def leer(c): return json.loads((c / ".claude/settings.local.json").read_text())

def test_instalacion_y_repeticion(entorno):
    env, c, log = entorno; r = correr(env, str(c)); out = r.stdout.splitlines()
    assert r.returncode == 0 and out[0] == "sudo не нужен" and out[-1] == "готово"
    assert (["plugin", "marketplace", "add", "PreLama/espanol_tutor#stable", "--scope", "local"], c.resolve()) in calls(log, "claude")
    assert (INSTALL, c.resolve()) in calls(log, "claude") and leer(c)["extraKnownMarketplaces"]["espanol"]["autoUpdate"] is False
    assert os.listdir(c / ".tutor") == []                                       # шаг 7: данные не создаются
    assert (c / "libros").is_dir()                                             # куда класть свои учебники
    assert sorted(os.listdir(c / "Памятки")) == ["1. Установка и обновление.html", "2. Что говорить репетитору.html", "3. Anki.html"]
    archivos = [c / ".claude/settings.local.json", c / ".claude/settings.local.json.bak", c / "CLAUDE.md", c / "Обновить репетитора.command"]
    antes = [f.read_bytes() for f in archivos]
    r = correr(env, str(c))
    assert r.returncode == 0 and "готово" in r.stdout.splitlines() and [f.read_bytes() for f in archivos] == antes
    argvs = [a for a, _ in calls(log, "claude")]
    out = r.stdout.splitlines(); i = out.index("что нового:")                 # запись выпуска в Терминале при обновлении
    assert out[i - 1] == "5. плагин обновлен" and out[i + 1].startswith("- ") and "что нового:" not in correr(env, str(c)).stdout.split("5. плагин обновлен")[0]
    secs = (REPO / "NOVEDADES.md").read_text(encoding="utf-8").split("\n## ")[1:]   # пропущены два выпуска: показаны обе записи
    (c / ".tutor/actualizacion.json").write_text(json.dumps({"visto": "x", "nota": secs[2].split("\n")[0]}, ensure_ascii=False) + "\n")
    out = correr(env, str(c)).stdout.split("что нового:\n")[1].splitlines()
    puntos = [ln for s in secs[:2] for ln in s.splitlines() if ln.startswith("- ")]
    assert out[:len(puntos)] == puntos and not out[len(puntos)].startswith("- ")
    assert argvs.count(INSTALL) == 1 and UPDATE in argvs and sum("https://astral.sh/uv/install.sh" in a for a, _ in calls(log, "curl")) == 1

def test_falla_paso5_se_detiene(entorno):                                        # 9.3 (g): запасного пути нет
    env, c, _ = entorno; r = correr(dict(env, FAKE_FALLA="install"), str(c)); out = r.stdout.splitlines()
    assert r.returncode == 1 and "плагин не поставился" in out[-1] and "готово" not in out
    assert "fatal: causa real" in out                                            # причина на экране, а не только путь к журналу
    assert "autoUpdate" not in (c / ".claude/settings.local.json").read_text()
    assert not (c / "Обновить репетитора.command").exists()

def test_paso9_no_culpa_al_paso5(entorno):                                       # I18: список плагинов не читается
    env, c, _ = entorno; r = correr(dict(env, FAKE_FALLA="lista"), str(c)); out = r.stdout.splitlines()
    assert r.returncode == 1 and out[-1].startswith("9. не смог проверить установку") and "5. плагин поставлен" in out

def test_boton_reinstala_su_carpeta(entorno):
    env, c, log = entorno; correr(dict(env, ESPANOL_REPO="yo/fork", ESPANOL_REF="main", REPO="otro/ajeno", REF="x"), "--aislar", str(c))
    b = c / "Обновить репетитора.command"; t = b.read_text()
    assert os.access(b, os.X_OK) and "__" not in t and "raw.githubusercontent.com/yo/fork/main/instalar.sh" in t and "--aislar" in t
    assert leer(c)["syncClaudeAiPlugins"] is False and leer(c)["enabledPlugins"]["superpowers@claude-plugins-official"] is False
    r = subprocess.run(["/bin/bash", str(b)], env=env, cwd=env["HOME"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 0 and (UPDATE, c.resolve()) in calls(log, "claude")

def test_carpeta_por_defecto_y_avisos(entorno):
    env, _, _ = entorno; h = Path(env["HOME"])
    assert correr(env, start_new_session=True).returncode == 0 and (h / "Espanol/.tutor").is_dir()   # без tty - Enter
    assert "в Документах" in correr(env, str(h / "Documents/Espanol")).stdout
    subprocess.run(["git", "init", "-q", str(h / "repo")], check=True)
    assert "git-репозитория" in correr(env, str(h / "repo/Espanol")).stdout

def test_boton_fuera_de_la_carpeta(entorno, tmp_path):                          # I3: кнопку унесли на рабочий стол
    env, c, log = entorno; correr(env, str(c)); n = len(calls(log, "claude"))
    b = tmp_path / "Обновить репетитора.command"; shutil.copy(c / b.name, b)
    r = subprocess.run(["/bin/bash", str(b)], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert r.returncode == 1 and "папки ученика" in r.stdout and len(calls(log, "claude")) == n and not (tmp_path / ".tutor").exists()

def test_carpeta_rara(entorno):                                                  # I4: домашняя папка и путь из Терминала
    env, _, _ = entorno; h = Path(env["HOME"])
    for raro in ("~", "~/", str(h), "."):
        r = correr(env, raro); assert r.returncode == 1 and "домашней" in r.stdout.splitlines()[-1], raro
    assert not (h / ".tutor").exists()

def test_clt_no_espera_sin_fin(entorno):                                         # C1
    env, c, _ = entorno
    r = correr(dict(env, FAKE_SIN_CLT="1", CLT_INTENTOS="2", CLT_PAUSA="0"), str(c), timeout=30)
    assert r.returncode == 1 and r.stdout.splitlines()[-1].startswith("1. служебные инструменты не поставились")

def test_sin_app_y_sin_cli(entorno, tmp_path):
    env, c, log = entorno; r = correr(dict(env, CLAUDE_APP=str(tmp_path / "nada")), str(c))
    assert r.returncode == 1 and "https://claude.com/download" in r.stdout.splitlines()[-1] and not c.exists()
    (tmp_path / "bin/claude").unlink(); r = correr(env, str(c))
    assert r.returncode == 0 and "готово" in r.stdout.splitlines() and any("https://claude.ai/install.sh" in a for a, _ in calls(log, "curl"))

def test_app_en_home_y_cli_que_no_se_instala(entorno, tmp_path):                 # M7
    env, c, _ = entorno; h = Path(env["HOME"]); (h / "Applications/Claude.app").mkdir(parents=True)
    assert correr(dict(env, CLAUDE_APP=str(tmp_path / "nada")), str(c)).returncode == 0
    (tmp_path / "bin/claude").unlink(); (tmp_path / "fake/claude").unlink()       # официальный установщик CLI ничего не поставил
    r = correr(env, str(h / "Otra")); out = r.stdout.splitlines()
    assert r.returncode == 1 and out[-1].startswith("3. не поставилась командная строка Claude") and "3. приложение Claude на месте" not in out

def test_cli_viejo_se_reemplaza(entorno, tmp_path):                             # CLI 2.1.47 не знает --scope: шаг 5 падал с «проверь интернет»
    env, c, log = entorno; viejo = tmp_path / "viejo"; viejo.mkdir()
    shutil.move(tmp_path / "bin/claude", viejo / "claude"); env = dict(env, PATH=f"{viejo}:{env['PATH']}")
    r = correr(env, str(c)); assert r.returncode == 0 and "5. плагин поставлен" in r.stdout
    assert (Path(env["HOME"]) / ".local/bin/claude").exists() and any("https://claude.ai/install.sh" in a for a, _ in calls(log, "curl"))

def test_macos_vieja_y_git_roto(entorno, tmp_path):
    env, c, _ = entorno; b = tmp_path / "bin"
    (b / "claude").unlink(); (tmp_path / "fake/claude").write_text("#!/bin/sh\necho 'dyld: Symbol not found' >&2\nexit 134\n"); (tmp_path / "fake/claude").chmod(0o755)
    (b / "sw_vers").write_text("#!/bin/sh\necho 12.7.6\n"); (b / "sw_vers").chmod(0o755)
    r = correr(env, str(c)); assert r.returncode == 1 and "macOS 12.7.6" in r.stdout.splitlines()[-1] and "macOS 13" in r.stdout
    (b / "sw_vers").write_text("#!/bin/sh\necho 15.1\n"); r = correr(env, str(c))
    assert r.returncode == 1 and "dyld: Symbol not found" in r.stdout and r.stdout.splitlines()[-1].startswith("3. не поставилась")
    (b / "git").write_text("#!/bin/sh\necho 'license agreements' >&2\nexit 69\n"); (b / "git").chmod(0o755)
    r = correr(env, str(c)); assert r.returncode == 1 and "лицензию" in r.stdout.splitlines()[-1]

def test_solo_codex(entorno, tmp_path):
    import tomllib
    env, c, log = entorno; h = Path(env["HOME"]); (h / ".codex").mkdir()
    env = dict(env, CLAUDE_APP=str(tmp_path / "nada"), FAKE_SIN_CLT="1")          # ни Claude, ни служебных инструментов
    c.mkdir(); (c / "AGENTS.md").write_text("Мое правило.\n"); (c / ".codex").mkdir(); (c / ".codex/config.toml").write_bytes(b'\xef\xbb\xbfmodel = "x"\n')  # BOM: PowerShell 5.1
    r = correr(env, str(c)); assert r.returncode == 0 and r.stdout.splitlines()[-1] == "готово", r.stdout + r.stderr
    assert calls(log, "claude") == [] and "что нового:" in r.stdout                # config.toml был до установки
    t = tomllib.loads((c / ".codex/config.toml").read_text()); s = t["mcp_servers"]["espanol"]
    assert t["model"] == "x" and s["cwd"] == str(c.resolve()) and s["args"][-1] == "mcp" and f"/share/espanol/{SHA[:12]}/scripts/tutor.py" in s["args"][-2]
    a = (c / "AGENTS.md").read_text(); assert "Ты Claude - блок целиком не действует" in a and a.startswith("Мое правило.") and "# Правила репетитора" in a and "tutor estado --apertura" in a
    assert len(a.encode()) < 32 * 1024                                             # предел AGENTS.md в Codex
    assert sorted(os.listdir(c / ".agents/skills/espanol")) == sorted(os.listdir(REPO / "skills"))
    antes = [(c / f).read_bytes() for f in ("AGENTS.md", ".codex/config.toml")]
    (c / ".agents/skills/espanol/vieja").mkdir()                                   # скилл, убранный из новой версии
    assert correr(env, str(c)).returncode == 0 and not (c / ".agents/skills/espanol/vieja").exists()
    assert [(c / f).read_bytes() for f in ("AGENTS.md", ".codex/config.toml")] == antes
    (c / ".codex/config.toml").write_text('[mcp_servers.espanol]\ncommand = "x"\n')   # без Claude сбой Codex - конец установки
    r = correr(env, str(c)); assert r.returncode == 1 and "настройки Codex не записались" in r.stdout

def test_claude_y_codex(entorno):
    env, c, log = entorno; (Path(env["HOME"]) / ".codex").mkdir()
    r = correr(env, str(c)); assert r.returncode == 0 and "5. плагин поставлен" in r.stdout and "6. Codex подключен" in r.stdout
    assert (c / ".codex/config.toml").exists() and (INSTALL, c.resolve()) in calls(log, "claude")
    propio = '[mcp_servers.espanol]\ncommand = "x"\n'                              # своя таблица вне меток
    (c / ".codex/config.toml").write_text(propio)
    r = correr(env, str(c)); assert r.returncode == 0 and r.stdout.splitlines()[-1] == "готово", r.stdout  # Claude не страдает от сбоя Codex
    assert "настройки Codex не записались" in r.stdout and (c / ".codex/config.toml").read_text() == propio

@pytest.fixture
def windows(entorno, tmp_path):
    """Git Bash: uname, cygpath, powershell.exe и .exe-имена; сама Windows здесь не проверяется."""
    env, c, log = entorno; b, fake = tmp_path / "bin", tmp_path / "fake"
    (b / "claude").unlink(); (b / "xcode-select").unlink(); (b / "osascript").unlink()
    (Path(env["HOME"]) / "AppData/Packages/Claude_pzs8sxrjxfjjc").mkdir(parents=True)
    (b / "uname").write_text("#!/bin/sh\necho MINGW64_NT-10.0-26200\n")
    (b / "cygpath").write_text("#!/bin/sh\nprintf '%s\\n' \"$2\" | sed 's#^C:##' | tr '\\\\' /\n")
    _fake(b / "powershell.exe", """
log("powershell")
c, h = sys.argv[-1], os.environ["HOME"] + "/.local/bin/"
os.makedirs(h, exist_ok=True)
import shutil
if "astral.sh/uv/install.ps1" in c: shutil.copy({fake!r} + "/uv", h + "uv.exe")
elif "claude.ai/install.ps1" in c: shutil.copy({fake!r} + "/claude", h + "claude.exe")
elif "FolderBrowserDialog" in c:
    if "FAKE_CARPETA" not in os.environ: sys.stderr.write("-128\\n"); sys.exit(1)
    print(os.environ["FAKE_CARPETA"] + "\\r")
elif "MessageBox" in c: print(os.environ.get("FAKE_BOTON", "Yes") + "\\r")
else: sys.exit(1)
""", log=str(log), fake=str(fake))
    for f in ("uname", "cygpath"): (b / f).chmod(0o755)
    return dict(env, LOCALAPPDATA="C:" + env["HOME"].replace("/", "\\") + "\\AppData"), c, log

def test_windows_instala_y_boton(windows):
    env, c, log = windows; ruta = "C:" + str(c).replace("/", "\\")
    r = correr(env, ruta); assert r.returncode == 0 and r.stdout.splitlines()[-1] == "готово", r.stdout + r.stderr
    t = (c / "Обновить репетитора.cmd").read_bytes(); assert t.isascii() and b"__" not in t and b"PreLama/espanol_tutor/stable/instalar.ps1" in t
    assert not (c / "Обновить репетитора.command").exists() and (INSTALL, c.resolve()) in calls(log, "claude")
    assert correr(env, ruta).returncode == 0 and (UPDATE, c.resolve()) in calls(log, "claude")

def test_windows_ventana(windows):
    env, _, _ = windows; h = Path(env["HOME"]); w = lambda p: "C:" + str(p).replace("/", "\\")
    (h / "Mis clases").mkdir(); r = correr(dict(env, FAKE_CARPETA=w(h / "Mis clases")))
    assert r.returncode == 0 and (h / "Mis clases/.tutor").is_dir()
    assert "не выбрана" in correr(env).stdout.splitlines()[-1]
    r = correr(dict(env, FAKE_CARPETA=w(h))); assert r.returncode == 0 and (h / "Espanol/.tutor").is_dir()   # «Да» - создать Espanol
    for nube in ("OneDrive - Escuela/Esp", "OneDrive/Esp"):
        assert "4. папка в облаке" in correr(env, w(h / nube)).stdout   # не "OneDrive": он есть и в самом пути
    shutil.rmtree(h / "AppData"); shutil.rmtree(h / ".claude", ignore_errors=True)
    r = correr(env, w(h / "X")); assert r.returncode == 1 and "нет приложения Claude" in r.stdout

def test_datos_intactos(entorno):                                                # перенос на новый Mac
    env, c, _ = entorno; (c / ".tutor").mkdir(parents=True); (c / ".tutor/state.json").write_text('{"schema_version": "1.0"}')
    assert correr(env, str(c)).returncode == 0 and os.listdir(c / ".tutor") == ["state.json"]
    assert (c / ".tutor/state.json").read_text() == '{"schema_version": "1.0"}'

def test_ventana_elige_carpeta(entorno):                                         # окно macOS вместо вопроса в Терминале
    env, _, log = entorno; h = Path(env["HOME"]); f = Path(log).parent / "osa_n"
    def con(*resp):
        f.unlink(missing_ok=True); return correr(dict(env, FAKE_OSA="|".join(resp)))
    (h / "Mia").mkdir(); r = con(f"{h}/Mia/")
    assert r.returncode == 0 and (h / "Mia/.tutor").is_dir()
    r = con("cancel"); assert r.returncode == 1 and "не выбрана" in r.stdout.splitlines()[-1]
    r = con(f"{h}/", "Выбрать другую", f"{h}/Mia/"); assert r.returncode == 0 and "4. папка " + str(h / "Mia") in r.stdout
    r = con(f"{h}/", "Создать Espanol"); assert r.returncode == 0 and (h / "Espanol/.tutor").is_dir()
    (h / "Documents/Clases").mkdir(parents=True); (h / "Otra").mkdir()
    r = con(f"{h}/Documents/Clases/", "Выбрать другую", f"{h}/Otra/"); assert r.returncode == 0 and (h / "Otra/.tutor").is_dir()
    assert not (h / "Documents/Clases/.tutor").exists()
    (h / "Libros").mkdir(); (h / "Libros/libro.pdf").write_text("x"); (h / "Libros/.DS_Store").write_text("")
    r = con(f"{h}/Libros/", "Создать Espanol внутри"); assert r.returncode == 0 and (h / "Libros/Espanol/.tutor").is_dir()
    (h / "Libros2").mkdir(); (h / "Libros2/libro.pdf").write_text("x")
    r = con(f"{h}/Libros2/", "Заниматься здесь"); assert r.returncode == 0 and (h / "Libros2/.tutor").is_dir()
    assert (h / "Libros2/libro.pdf").read_text() == "x"
    (h / "Vacia").mkdir(); (h / "Vacia/.DS_Store").write_text("")
    n = len(calls(log, "osascript")); f.unlink(); r = correr(dict(env, FAKE_OSA=f"{h}/Vacia/"))
    assert r.returncode == 0 and (h / "Vacia/.tutor").is_dir() and len(calls(log, "osascript")) == n + 1   # пустая: без второго окна

def test_parametro_desconocido(entorno):
    env, c, log = entorno; r = correr(env, "--x", str(c))
    assert r.returncode == 1 and "--x" in r.stdout and not c.exists() and not log.exists()

def test_boton_con_simbolos_en_repo(entorno):                                    # & \ # в REPO попадают в кнопку как есть
    env, c, _ = entorno; raro = "yo/f&o\\r#k"
    assert correr(dict(env, ESPANOL_REPO=raro), str(c)).returncode == 0
    assert f"raw.githubusercontent.com/{raro}/stable/instalar.sh" in (c / "Обновить репетитора.command").read_text()

def test_cloudstorage_es_sincronizada(entorno):
    env, _, _ = entorno; h = Path(env["HOME"])
    assert "в Документах" in correr(env, str(h / "Library/CloudStorage/Dropbox/Espanol")).stdout
