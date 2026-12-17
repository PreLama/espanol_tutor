"""Установщик: блок CLAUDE.md и слияние .claude/settings.local.json папки ученика (дизайн 6.4, 6.5, 7.1).

Только стандартная библиотека и tutorlib: установщик зовет его через uv без зависимостей скрипта.
"""
import argparse
import copy
import json
import shutil
import sys
from pathlib import Path

from tutorlib import bloque, store

ARCH = Path(__file__).resolve().parents[1]
PLUGIN_ID = "espanol@espanol"
PERMISO = "Bash(tutor *)"
PROHIBIDO = "Edit(.tutor/**)"   # аудит темпа: записи ученика меняет только tutor, не правка файла по просьбе в чате
AISLAR_SCOPES = ("user", "project", "synced")   # managed, session и local чужих папок не трогаем


def _dict(s: dict, k: str) -> dict:
    v = s.setdefault(k, {})
    if not isinstance(v, dict):
        raise ValueError(k)
    return v


def merge(s: dict, repo: str, ref: str, plugins: list[dict] | None) -> dict:
    if not isinstance(s, dict):
        raise ValueError("root")
    s = copy.deepcopy(s)
    m = _dict(_dict(s, "extraKnownMarketplaces"), "espanol")
    m["source"] = {"source": "github", "repo": repo, "ref": ref}
    m["autoUpdate"] = False   # обновление только кнопкой, по согласию ученика (дизайн 7)
    en = _dict(s, "enabledPlugins")
    en[PLUGIN_ID] = True
    allow = _dict(s, "permissions").setdefault("allow", [])
    if not isinstance(allow, list):
        raise ValueError("allow")
    if PERMISO not in allow:
        allow.append(PERMISO)
    # подсказка следующей реплики в поле ввода часто и есть ответ на задание; выбор ученика, если он есть, не трогаем
    s.setdefault("promptSuggestionEnabled", False)
    if sys.platform == "win32":   # tutor - команда Git Bash: в инструменте PowerShell ее нет и разрешение Bash(...) не действует
        _dict(s, "env").setdefault("CLAUDE_CODE_USE_POWERSHELL_TOOL", "0")
    deny = s["permissions"].setdefault("deny", [])
    if not isinstance(deny, list):
        raise ValueError("deny")
    if PROHIBIDO not in deny:
        deny.append(PROHIBIDO)
    if plugins is not None:
        if not isinstance(plugins, list):
            raise ValueError("plugins")
        for p in plugins:
            if p["scope"] in AISLAR_SCOPES and p["id"] != PLUGIN_ID and not p["id"].endswith("@builtin"):
                en[p["id"]] = False
        s["syncClaudeAiPlugins"] = False
    return s


def instalado(plugins: list[dict], carpeta: Path) -> bool:
    c = Path(carpeta).resolve()
    return any(p.get("id") == PLUGIN_ID and p.get("scope") == "local" and p.get("projectPath")
               and Path(p["projectPath"]).resolve() == c for p in plugins)


def _lista(f: Path) -> list[dict]:
    try:
        v = json.loads(Path(f).read_text(encoding="utf-8-sig"))
        if not isinstance(v, list) or not all(
                isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("scope"), str)
                and (p.get("projectPath") is None or isinstance(p["projectPath"], str)) for p in v):
            raise ValueError
        return v
    except (OSError, ValueError):
        raise ValueError(str(f)) from None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="instalar_settings.py")
    ap.add_argument("--repo")
    ap.add_argument("--ref")
    ap.add_argument("--aislar")
    ap.add_argument("--comprobar")
    ap.add_argument("carpeta", type=Path)
    a = ap.parse_args(argv)
    if a.comprobar:
        try:
            return 0 if instalado(_lista(Path(a.comprobar)), a.carpeta) else 1
        except ValueError:
            return 2   # список не прочитан: это не «плагина нет»
    if not (a.repo and a.ref):
        ap.error("нужны --repo и --ref")
    path = a.carpeta / ".claude" / "settings.local.json"
    if path.is_symlink():
        path = path.resolve()   # запись идет в цель ссылки, ссылка остается
    malo = path
    try:
        texto = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        s = json.loads(texto) if texto.strip() else {}
        plugins = None
        if a.aislar:
            malo = Path(a.aislar)
            plugins = _lista(malo)
            malo = path
        s2 = merge(s, a.repo, a.ref, plugins)
        # что отключила изоляция, помнит файл рядом: запуск без --aislar возвращает ровно это и чужие false не трогает
        nota = path.with_name("espanol-aislado.json")
        malo = nota
        prev = json.loads(nota.read_text(encoding="utf-8-sig")) if nota.exists() else {"ids": [], "sync": False}
        if not (isinstance(prev, dict) and isinstance(prev.get("ids"), list) and "sync" in prev):
            raise ValueError
        if plugins is not None:
            en, en2 = s.get("enabledPlugins", {}), s2["enabledPlugins"]
            prev = {"ids": sorted(set(prev["ids"]) | {k for k, v in en2.items() if v is False and en.get(k) is not False}),
                    "sync": prev["sync"] or s.get("syncClaudeAiPlugins") is not False}
        elif nota.exists():
            for k in prev["ids"]:
                if s2["enabledPlugins"].get(k) is False:
                    del s2["enabledPlugins"][k]
            if prev["sync"] and s2.get("syncClaudeAiPlugins") is False:
                del s2["syncClaudeAiPlugins"]
        malo = a.carpeta / "CLAUDE.md"   # после разбора настроек: при отказе в папке ничего не изменено
        bloque.ensure(malo, (ARCH / "templates/claude_md_block.md").read_text(encoding="utf-8"))
        path.parent.mkdir(parents=True, exist_ok=True)
        if plugins is not None:   # заметка раньше настроек: при сбое настроек запись об отключенном уже есть
            malo = nota
            store.write_atomic(nota, json.dumps(prev, ensure_ascii=False) + "\n")
        malo = path
        if s2 != s:
            bak = path.with_name("settings.local.json.bak")
            if path.exists() and not bak.exists():   # .bak - настройки до первой установки, повторы его не затирают
                shutil.copyfile(path, bak)
            store.write_atomic(path, json.dumps(s2, ensure_ascii=False, indent=2) + "\n")
        if plugins is None:
            malo = nota
            nota.unlink(missing_ok=True)
    except ValueError:   # JSONDecodeError и UnicodeDecodeError - тоже ValueError
        print(f"6. файл {malo} поврежден, установка остановлена: покажи эту строку тому, кто ставил репетитора")
        return 1
    except OSError:
        print(f"6. не удалось прочитать или записать {malo}: проверь права на папку и запусти установку снова")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
