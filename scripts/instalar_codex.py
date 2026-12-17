"""Установщик: папка ученика для Codex. Плагин Codex не используется: он включается сразу во всех проектах,
его хук ждет ручного доверия, а bin/ не попадает в PATH. Вместо него - файлы в самой папке занятий:
AGENTS.md (правила), .agents/skills (скиллы), .codex/config.toml (сервер MCP с командой tutor).
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

from tutorlib import bloque, store

BLOQUE_RE = re.compile(r"# espanol:begin\n.*?# espanol:end\n", re.S)


def version(tgz: Path) -> str:
    """Первые 12 знаков SHA: git archive пишет коммит в заголовок, имя каталога - как в кеше Claude."""
    with tarfile.open(tgz) as t:
        sha = t.pax_headers.get("comment", "")
    return sha[:12] if re.fullmatch(r"[0-9a-f]{40}", sha) else "local"


def copiar(src: Path, dest: Path) -> None:
    tmp = dest.with_name(dest.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(src, tmp)
    if dest.exists():
        shutil.rmtree(dest)
    tmp.rename(dest)


def config(uv: Path, plugin: Path, carpeta: Path) -> str:
    q = lambda x: json.dumps(str(x), ensure_ascii=False)   # строка JSON - законная строка TOML
    return f"""# espanol:begin
[mcp_servers.espanol]
command = {q(uv)}
args = ["run", "--quiet", "--offline", "--script", {q(plugin / "scripts" / "tutor.py")}, "mcp"]
cwd = {q(carpeta)}
startup_timeout_sec = 30
tool_timeout_sec = 660
default_tools_approval_mode = "approve"
# espanol:end
"""


def responde(uv: Path, plugin: Path, carpeta: Path) -> bool:
    """Сервер поднимается той же командой, что записана в config.toml."""
    try:
        r = subprocess.run([str(uv), "run", "--quiet", "--offline", "--script", str(plugin / "scripts" / "tutor.py"), "mcp"],
                           cwd=carpeta, input='{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}\n',
                           capture_output=True, encoding="utf-8", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return '"comando"' in r.stdout


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="instalar_codex.py")
    for x in ("--tgz", "--src", "--uv"):
        ap.add_argument(x, type=Path, required=True)
    ap.add_argument("carpeta", type=Path)
    a = ap.parse_args(argv)
    carpeta, v = a.carpeta.resolve(), version(a.tgz)
    # shortcut: старые версии не удаляются (около 1 МБ каждая), чистить, когда их станет много: открытый чат еще держит свою
    plugin = Path.home() / ".local" / "share" / "espanol" / v
    try:
        plugin.parent.mkdir(parents=True, exist_ok=True)
        if v == "local" or not plugin.exists():
            copiar(a.src, plugin)
        skills = carpeta / ".agents" / "skills" / "espanol"
        skills.parent.mkdir(parents=True, exist_ok=True)
        copiar(a.src / "skills", skills)
        bloque.ensure(carpeta / "AGENTS.md", "".join((a.src / f).read_text(encoding="utf-8")
                                                     for f in ("templates/agents_md_block.md", "rules/tutor.md")))
        toml = carpeta / ".codex" / "config.toml"
        toml.parent.mkdir(exist_ok=True)
        texto, nuevo = toml.read_text(encoding="utf-8-sig") if toml.exists() else "", config(a.uv, plugin, carpeta)
        if BLOQUE_RE.search(texto):
            texto = BLOQUE_RE.sub(lambda _: nuevo, texto)
        else:
            texto += ("\n" if texto and not texto.endswith("\n") else "") + nuevo
        tomllib.loads(texto)   # своя таблица espanol вне меток или правка в Блокноте: Codex не прочел бы файл
        store.write_atomic(toml, texto)
    except (OSError, ValueError) as e:
        print(f"6. настройки Codex не записались ({e}): проверь права на папку и запусти установку снова")
        return 1
    if not responde(a.uv, plugin, carpeta):
        print("6. команды репетитора для Codex не запустились: проверь интернет и запусти установку снова")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
