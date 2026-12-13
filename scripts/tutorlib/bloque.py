"""Блок правил репетитора в CLAUDE.md папки ученика (дизайн 6.1)."""
import hashlib
import re
from pathlib import Path

from tutorlib import store
from tutorlib.codigos import log_failure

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
    with open(claude_md, encoding="utf-8", newline="") as f:   # newline="": CRLF файла не превращается в LF
        text = f.read()
    eol = "\r\n" if "\r\n" in text else "\n"
    block = block.replace("\n", eol)
    m = BEGIN_RE.search(text)
    if m is None:
        sep = "" if not text else eol if text.endswith("\n") else eol * 2
        store.write_atomic(claude_md, text + sep + block + eol)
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
    try:
        return ensure(ctx.root / "CLAUDE.md", tpl.read_text(encoding="utf-8"))   # нет шаблона - сбой установки, виден как AFTER_FAIL
    except UnicodeDecodeError as e:   # CLAUDE.md не в UTF-8: молча пропускаем, иначе каждая запись давала бы AFTER_FAIL
        log_failure(ctx.root, ctx.cmd, 0, e)
        return False
