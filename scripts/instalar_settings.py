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
REPO_DEF = "PreLama/espanol_tutor"
REF_DEF = "stable"
PLUGIN_ID = "espanol@espanol"
PERMISO = "Bash(tutor *)"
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
    m["autoUpdate"] = True
    en = _dict(s, "enabledPlugins")
    en[PLUGIN_ID] = True
    allow = _dict(s, "permissions").setdefault("allow", [])
    if not isinstance(allow, list):
        raise ValueError("allow")
    if PERMISO not in allow:
        allow.append(PERMISO)
    if plugins is not None:
        if not isinstance(plugins, list):
            raise ValueError("plugins")
        for p in plugins:
            if p["scope"] in AISLAR_SCOPES and p["id"] != PLUGIN_ID:
                en[p["id"]] = False
        s["syncClaudeAiPlugins"] = False
    return s


def instalado(plugins: list[dict], carpeta: Path) -> bool:
    c = Path(carpeta).resolve()
    return any(p.get("id") == PLUGIN_ID and p.get("scope") == "local" and p.get("projectPath")
               and Path(p["projectPath"]).resolve() == c for p in plugins)


def _lista(f: Path) -> list[dict]:
    try:
        v = json.loads(Path(f).read_text(encoding="utf-8"))
        if not isinstance(v, list) or not all(isinstance(p, dict) and "id" in p and "scope" in p for p in v):
            raise ValueError
        return v
    except (OSError, ValueError):
        raise ValueError(str(f)) from None


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="instalar_settings.py")
    ap.add_argument("--repo", default=REPO_DEF)
    ap.add_argument("--ref", default=REF_DEF)
    ap.add_argument("--aislar")
    ap.add_argument("--comprobar")
    ap.add_argument("carpeta", type=Path)
    a = ap.parse_args(argv)
    if a.comprobar:
        try:
            return 0 if instalado(_lista(Path(a.comprobar)), a.carpeta) else 1
        except ValueError:
            return 1
    bloque.ensure(a.carpeta / "CLAUDE.md", (ARCH / "templates/claude_md_block.md").read_text(encoding="utf-8"))
    path = a.carpeta / ".claude" / "settings.local.json"
    malo = path
    try:
        texto = path.read_text(encoding="utf-8") if path.exists() else ""
        s = json.loads(texto) if texto.strip() else {}
        plugins = None
        if a.aislar:
            malo = Path(a.aislar)
            plugins = _lista(malo)
            malo = path
        s2 = merge(s, a.repo, a.ref, plugins)
    except ValueError:   # JSONDecodeError - тоже ValueError
        print(f"{malo} поврежден: исправь или удали его и запусти установку снова")
        return 1
    if s2 == s:
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copyfile(path, path.with_name("settings.local.json.bak"))
    store.write_atomic(path, json.dumps(s2, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
