from hashlib import sha256

import pytest

from tutorlib import bloque

BODY = "Правило один.\nПравило два."


def blk(body):
    return f"<!-- espanol:begin sha256={sha256(body.encode('utf-8')).hexdigest()} -->\n{body}\n<!-- espanol:end -->"


def test_appends_block_once(tmp_path):  # "# Мои заметки\nтекст\n"
    p = tmp_path / "CLAUDE.md"; p.write_text("# Мои заметки\nтекст\n", "utf-8")
    assert bloque.ensure(p, BODY + "\n") is True
    assert p.read_text("utf-8") == "# Мои заметки\nтекст\n\n" + blk(BODY) + "\n"
    assert bloque.ensure(p, BODY + "\n") is False and p.read_text("utf-8").count("espanol:begin") == 1
def test_replaces_only_block(tmp_path):  # f"до\n\n{blk('старая версия')}\n\nпосле\n"
    p = tmp_path / "CLAUDE.md"; p.write_text(f"до\n\n{blk('старая версия')}\n\nпосле\n", "utf-8")
    assert bloque.ensure(p, BODY) is True and p.read_text("utf-8") == f"до\n\n{blk(BODY)}\n\nпосле\n"
def test_same_hash_left_alone(tmp_path):  # edited = f"до\n\n{blk(BODY).replace('Правило два.', 'правка руками')}\n"
    p = tmp_path / "CLAUDE.md"; edited = f"до\n\n{blk(BODY).replace('Правило два.', 'правка руками')}\n"; p.write_text(edited, "utf-8")
    assert bloque.ensure(p, BODY) is False and p.read_text("utf-8") == edited
def test_broken_block_untouched(tmp_path):  # broken = "до\n<!-- espanol:begin sha256=" + "0" * 64 + " -->\nпосле\n"
    p = tmp_path / "CLAUDE.md"; broken = "до\n<!-- espanol:begin sha256=" + "0" * 64 + " -->\nпосле\n"; p.write_text(broken, "utf-8")
    with pytest.raises(ValueError):
        bloque.ensure(p, BODY)
    assert p.read_text("utf-8") == broken
def test_ensure_for(ctx, plugin_tpl, monkeypatch):
    monkeypatch.setattr(ctx, "plugin", plugin_tpl / "nada")  # шаблона нет: сбой виден, а не молчаливый False
    with pytest.raises(FileNotFoundError):
        bloque.ensure_for(ctx)
    assert not (ctx.root / "CLAUDE.md").exists()
    monkeypatch.setattr(ctx, "plugin", plugin_tpl)
    assert bloque.ensure_for(ctx) is True
    assert (ctx.root / "CLAUDE.md").read_text("utf-8") == blk(BODY) + "\n"  # файла не было


def test_crlf_kept(tmp_path):
    p = tmp_path / "CLAUDE.md"; p.write_bytes("до\r\nтекст\r\n".encode("utf-8"))
    assert bloque.ensure(p, BODY) is True
    assert p.read_bytes().decode("utf-8") == ("до\n" "текст\n\n" + blk(BODY) + "\n").replace("\n", "\r\n")
def test_ensure_for_non_utf8_skipped_and_logged(ctx, plugin_tpl, monkeypatch, tdir):
    monkeypatch.setattr(ctx, "plugin", plugin_tpl)
    (ctx.root / "CLAUDE.md").write_bytes(b"\xff\xfe plain")
    assert bloque.ensure_for(ctx) is False
    assert "UnicodeDecodeError" in (tdir / ".tutor/log.txt").read_text()
