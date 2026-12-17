"""Ярлык DASHBOARD в папке занятий: двойной щелчок открывает панель с карточками (`tutor panel`).

Путь плагина меняется при каждом обновлении, поэтому ярлык пишет сам tutor при старте сессии; сбой не мешает работе.
"""
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from tutorlib import store
from tutorlib.codigos import log_failure

MARCA = "EspanolLanzador"   # ключ Info.plist: свой .app отличается от файла, который ученик сделал сам
FIRMA = "lanzador.json"
APP = "DASHBOARD.app"
LNK = "DASHBOARD.lnk"
AVISO_SIN_TUTOR = "Репетитор обновился. Открой Claude в папке занятий один раз - и кнопка снова заработает."
AVISO_FALLO = "Панель не открылась. Открой Claude в папке занятий и напиши: диагностика."

_SH = """#!/bin/sh
# DASHBOARD: открывает панель с карточками; файл пишет репетитор при старте сессии
aviso() { /usr/bin/osascript -e "display dialog \\"$1\\" buttons {\\"OK\\"} default button 1 with title \\"DASHBOARD\\"" >/dev/null 2>&1; }
tutor=@TUTOR@
[ -x "$tutor" ] || { aviso @SIN@; exit 0; }
TUTOR_DIR=@DIR@ "$tutor" panel >/dev/null 2>&1 || aviso @FALLO@
"""

_PS = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:L_LNK);"
       "$s.TargetPath=$env:L_TARGET;$s.Arguments=$env:L_ARGS;$s.WorkingDirectory=$env:L_CWD;"
       "$s.IconLocation=$env:L_ICON;$s.WindowStyle=7;$s.Save()")


def _escribir(path: Path, data: bytes, modo: int | None = None) -> bool:
    """Пишет файл, только если содержимое другое; True - записано."""
    igual = path.is_file() and path.read_bytes() == data
    if not igual:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if modo is not None and path.stat().st_mode & 0o777 != modo:   # chmod прерванного прошлого раза тоже чинится
        path.chmod(modo)
        igual = False
    return not igual


def _mac(ctx) -> None:
    app = ctx.root / APP
    plist = app / "Contents/Info.plist"
    if app.exists():
        try:
            propio = plistlib.loads(plist.read_bytes()).get(MARCA) is True
        except (OSError, ValueError):
            propio = False
        if not propio:
            raise FileExistsError(f"{APP} сделан не репетитором")
    sh = _SH
    for k, v in (("@TUTOR@", ctx.plugin / "bin/tutor"), ("@DIR@", ctx.root), ("@SIN@", AVISO_SIN_TUTOR), ("@FALLO@", AVISO_FALLO)):
        sh = sh.replace(k, shlex.quote(str(v)))
    info = plistlib.dumps({"CFBundleExecutable": "DASHBOARD", "CFBundleIconFile": "dashboard",
                           "CFBundleIdentifier": "es.espanol.dashboard", "CFBundleName": "DASHBOARD",
                           "CFBundlePackageType": "APPL", "CFBundleVersion": "1", "LSUIElement": True, MARCA: True})
    icono = (ctx.plugin / "assets/dashboard.icns").read_bytes()
    cambios = [_escribir(plist, info),   # первым: метка в plist, иначе прерванная запись оставит бандл «чужим» навсегда
               _escribir(app / "Contents/MacOS/DASHBOARD", sh.encode("utf-8"), 0o755),
               _escribir(app / "Contents/Resources/dashboard.icns", icono)]
    if any(cambios):
        os.utime(app)   # Finder перечитывает иконку по времени папки


def _uv() -> str | None:
    home = Path.home()
    for c in (home / ".local/bin/uv.exe", home / ".local/bin/uv", shutil.which("uv")):
        if c and Path(c).is_file():
            return str(c)
    return None


def _powershell(env: dict) -> None:
    """Без ожидания: холодный старт PowerShell дольше, чем хук живет до принудительной остановки (около 5 с).
    Не сработал - ярлыка нет, и следующий старт сессии запустит его снова."""
    subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS], env={**os.environ, **env},
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200))


def _windows(ctx) -> None:
    uv = _uv()
    if uv is None:
        raise FileNotFoundError("uv не найден")
    firma = ctx.tdir / FIRMA
    lnk = ctx.root / LNK
    env = {"L_LNK": str(lnk), "L_TARGET": uv, "L_CWD": str(ctx.root),
           "L_ARGS": f'run --quiet --script "{ctx.plugin / "scripts/tutor.py"}" panel',
           "L_ICON": str(ctx.plugin / "assets/dashboard.ico")}
    nuevo = {k: v for k, v in env.items() if k != "L_LNK"}
    viejo = None
    if firma.is_file():
        try:
            viejo = json.loads(firma.read_text(encoding="utf-8"))
        except ValueError:
            pass
    if lnk.exists() and viejo is None:
        raise FileExistsError(f"{LNK} сделан не репетитором")
    if lnk.exists() and viejo == nuevo:
        return
    _powershell(env)
    store.write_atomic(firma, json.dumps(nuevo, ensure_ascii=False))


def asegurar(ctx) -> None:
    """Пишет ярлык, если его нет или путь плагина изменился. Не бросает исключений."""
    if not (ctx.plugin / "assets/dashboard.icns").is_file():   # плагин без ресурсов (не наша установка): хук ничего не пишет
        return
    try:
        if sys.platform == "darwin":
            _mac(ctx)
        elif sys.platform == "win32":
            _windows(ctx)
    except Exception as e:   # best-effort: ярлык не должен ронять хук
        log_failure(ctx.root, "lanzador", 0, e)
