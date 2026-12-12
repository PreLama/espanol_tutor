"""Генерирует rules/tutor.json - запасной вывод хука, если tutor estado --hook не ответил (5.5)."""
import ast
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FALLA = "Репетитор не запустился (код H1). Если повторится, запусти «Обновить репетитора» в папке Espanol"
PEDIDO = "Состояние ученика не загрузилось: прежде чем отвечать, вызови tutor estado и опирайся на его вывод."


def canal(tutor_py: Path) -> str:
    for node in ast.parse(tutor_py.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "APERTURA_CANAL" for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError("APERTURA_CANAL не найден")


def build(md: str, canal: str) -> dict:
    lines = [md.rstrip(), ""]
    if canal in ("ambos", "contexto"):
        lines.append(f"Первой фразой первого ответа скажи: {FALLA}")
    lines.append(PEDIDO)
    out = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "\n".join(lines)}}
    if canal in ("ambos", "system"):
        out["systemMessage"] = FALLA
    return out


def render(md: str, canal: str) -> str:
    return json.dumps(build(md, canal), ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    md = (REPO / "rules/tutor.md").read_text(encoding="utf-8")
    (REPO / "rules/tutor.json").write_text(render(md, canal(REPO / "scripts/tutor.py")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
