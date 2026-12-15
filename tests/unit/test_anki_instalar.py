"""tutor anki instalar: Anki через Homebrew и AnkiConnect с ankiweb.net, без сети и без настоящих папок Anki."""
import json
import plistlib
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from tutorlib import anki


@pytest.fixture
def mac(tmp_path, monkeypatch):
    app, addons, brew = tmp_path / "Anki.app", tmp_path / "addons21", tmp_path / "brew"
    monkeypatch.setattr(anki, "APPS", (str(app),))
    monkeypatch.setattr(anki, "ADDONS", str(addons))
    monkeypatch.setattr(anki, "BREWS", (str(brew),))
    m = SimpleNamespace(app=app, addons=addons, brew=brew, urls=[], brew_calls=[], cmds=[], zip_ok=True, brew_ok=True,
                        release_ok=True, ditto_ok=True)

    def bajar(url, dest, limite=120):
        m.urls.append(url)
        if url == anki.RELEASE_API:
            if not m.release_ok:
                return False
            dest.write_text(json.dumps({"assets": [{"name": f"anki-26.11-mac-{c}.dmg", "browser_download_url": f"https://x/{c}.dmg"}
                                                   for c in ("apple", "intel")]}))
        elif url.endswith(".dmg"):
            dest.write_text("dmg")
        else:
            with zipfile.ZipFile(dest, "w") as z:
                z.writestr("__init__.py" if m.zip_ok else "otro.py", "# addon")
        return True
    monkeypatch.setattr(anki, "_bajar", bajar)

    def run(cmd, **_kw):
        m.cmds.append(cmd[:2])
        ok = True
        if cmd[0] == str(brew):
            m.brew_calls.append(cmd)
            ok = m.brew_ok
            if ok:
                poner_app(app, "26.11")
        elif cmd[1] == "attach":
            (Path(cmd[cmd.index("-mountpoint") + 1]) / "Anki.app").mkdir(parents=True)
        elif cmd[0] == "/usr/bin/ditto":
            ok = m.ditto_ok
            if ok:
                poner_app(Path(cmd[2]), "26.11")
        return SimpleNamespace(returncode=0 if ok else 1)
    monkeypatch.setattr(anki.subprocess, "run", run)
    monkeypatch.setattr(anki.platform, "machine", lambda: "arm64")
    return m


def poner_app(app, version):
    (app / "Contents").mkdir(parents=True, exist_ok=True)
    with open(app / "Contents/Info.plist", "wb") as f:
        plistlib.dump({"CFBundleShortVersionString": version}, f)


def test_todo_ya_esta(run, mac):
    poner_app(mac.app, "26.11")
    (mac.addons / anki.ADDON_ID).mkdir(parents=True)
    (mac.addons / anki.ADDON_ID / "__init__.py").write_text("")
    code, out = run("anki", "instalar")
    assert code == 0 and out.splitlines() == ["Anki уже стоит", "AnkiConnect уже стоит", "открой Anki"]
    assert mac.urls == [] and mac.brew_calls == []


def test_brew_y_addon(run, mac):   # Anki еще не открывали: папки addons21 нет
    mac.brew.write_text("")
    mac.brew.chmod(0o755)
    code, out = run("anki", "instalar")
    assert code == 0 and out.splitlines() == ["Anki скачана через Homebrew и поставлена", "AnkiConnect поставлен", "открой Anki"]
    assert mac.brew_calls == [[str(mac.brew), "install", "--cask", "anki"]]
    assert mac.urls == [anki.ADDON_URL.format(p="261100")]
    assert (mac.addons / anki.ADDON_ID / "__init__.py").read_text() == "# addon"
    assert json.loads((mac.addons / anki.ADDON_ID / "meta.json").read_text())["name"] == "AnkiConnect"


def test_sin_brew_dmg_de_github(run, mac):   # ученик без Homebrew: dmg под Apple Silicon, копия в Программы
    code, out = run("anki", "instalar")
    assert code == 0 and out.splitlines()[0] == "Anki скачана с GitHub и поставлена" and mac.brew_calls == []
    assert mac.urls[:2] == [anki.RELEASE_API, "https://x/apple.dmg"]
    assert ["/usr/bin/hdiutil", "detach"] in mac.cmds and (mac.app / "Contents/Info.plist").is_file()


@pytest.mark.parametrize("fallo", ["release_ok", "ditto_ok"])
def test_sin_brew_dmg_falla(run, mac, fallo):
    setattr(mac, fallo, False)
    code, out = run("anki", "instalar")
    assert code == 12 and "не поставилась с GitHub" in out and "3. Anki" in out and not mac.app.exists()
    assert (["/usr/bin/hdiutil", "detach"] in mac.cmds) == (fallo == "ditto_ok")


def test_brew_falla(run, mac):
    mac.brew.write_text("")
    mac.brew.chmod(0o755)
    mac.brew_ok = False
    code, out = run("anki", "instalar")
    assert code == 12 and "не поставилась через Homebrew" in out and not mac.addons.exists()


def test_zip_ajeno(run, mac):
    poner_app(mac.app, "sin version")
    mac.zip_ok = False
    code, out = run("anki", "instalar")
    assert code == 12 and anki.ADDON_ID in out and not (mac.addons / anki.ADDON_ID).exists()
    assert mac.urls == [anki.ADDON_URL.format(p="0")]


def test_anki_abierta_pide_reinicio(run, mac, monkeypatch):
    poner_app(mac.app, "25.2")
    monkeypatch.setattr(anki, "anki_corriendo", lambda: True)
    code, out = run("anki", "instalar")
    assert code == 0 and out.splitlines()[-1] == "перезапусти Anki, чтобы AnkiConnect заработал"
    assert mac.urls == [anki.ADDON_URL.format(p="250200")]


def test_carpeta_anki_sin_permiso(run, mac):
    poner_app(mac.app, "26.11")
    mac.addons.write_text("")   # на месте папки файл: mkdir падает с OSError
    code, out = run("anki", "instalar")
    assert code == 12 and "не удалось записать дополнение" in out


def test_winget(run, mac, monkeypatch):   # Windows: ставит winget, версии в Info.plist нет - последняя ветка AnkiConnect
    monkeypatch.setattr(anki.sys, "platform", "win32")
    def winget(cmd, _limite=120):
        mac.cmds.append(cmd)
        mac.app.mkdir()
        return cmd[0] == "winget" and "Anki.Anki" in cmd
    monkeypatch.setattr(anki, "_run", winget)
    code, out = run("anki", "instalar")
    assert code == 0 and out.splitlines()[0] == "Anki скачана через winget и поставлена" and mac.urls == [anki.ADDON_URL.format(p="0")]
