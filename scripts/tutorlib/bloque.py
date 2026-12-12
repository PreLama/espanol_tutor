"""Блок правил репетитора в CLAUDE.md папки ученика (дизайн 6.1)."""
import hashlib
import re
from pathlib import Path

from tutorlib import store

BEGIN_RE = re.compile(r"<!-- espanol:begin sha256=([0-9a-f]{64}) -->")
END = "<!-- espanol:end -->"


def ensure(claude_md: Path, block_text: str) -> bool:
    body = block_text.rstrip("\n")
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    block = f"<!-- espanol:begin sha256={digest} -->\n{body}\n{END}"
    if claude_md.is_symlink():
        claude_md = claude_md.resolve()   # запись идет в цель ссылки, ссылка остается
    if not claude_md.exists():
        store.write_atomic(claude_md, block + "\n")
        return True
    text = claude_md.read_text(encoding="utf-8")
    m = BEGIN_RE.search(text)
    if m is None:
        sep = "" if not text else "\n" if text.endswith("\n") else "\n\n"
        store.write_atomic(claude_md, text + sep + block + "\n")
        return True
    end = text.find(END, m.end())
    if end < 0:
        raise ValueError("блок репетитора в CLAUDE.md без конца")
    if m.group(1) == digest:
        return False
    store.write_atomic(claude_md, text[:m.start()] + block + text[end + len(END):])
    return True


def ensure_for(ctx) -> bool:
    tpl = ctx.plugin / "templates/claude_md_block.md"
    if not tpl.is_file():
        return False
    return ensure(ctx.root / "CLAUDE.md", tpl.read_text(encoding="utf-8"))
