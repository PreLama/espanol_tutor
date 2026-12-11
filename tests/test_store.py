import dataclasses
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import REPO
from tutorlib import cli, store
from tutorlib.errors import TutorError

NEWER = "Репетитор обновился. Закрой эту сессию и открой новую"
PERFIL = {
    "nombre": None, "genero": None, "trato": "ty",
    "escuela": None, "nivel_curso": None, "unidad": None, "estudia": None,
    "objetivos": [], "trabajo": None,
    "nivel": None, "espanol": None,
    "vocab_modo": "builtin", "anki_mazo": "Espanol", "anki_perfil": None,
    "onboarding": None,
}
HOLD = """
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)
fcntl.flock(fd, fcntl.LOCK_EX)
print("ok", flush=True)
time.sleep(30)
"""
WRITER = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[2])
import tutor
from tutorlib import ctx, store
def m(d):
    d.state["perfil"]["nombre"] = "A"
    print("dentro", flush=True)
    time.sleep(1)
store.write_cycle(ctx.make_ctx(tutor.config(), {"TUTOR_DIR": sys.argv[1]}, Path(sys.argv[1])), m)
"""


@pytest.fixture(autouse=True)
def sin_render(monkeypatch):
    cli.build_parser()
    monkeypatch.setattr(store, "after_commit", [])


def files(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def put(d):
    d.state["perfil"]["nombre"] = "Zoe"


def at(ctx, h):
    ctx.clock = lambda: datetime(2026, 12, 11, 10, tzinfo=timezone.utc) + timedelta(hours=h)


def snaps(ctx):
    return sorted(p.name for p in (ctx.tdir / "backups").iterdir())


def spawn(code, *args):
    p = subprocess.Popen([sys.executable, "-c", code, *map(str, args)], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip(), "дочерний процесс упал"
    return p


def seed(ctx):
    store.write_cycle(ctx, put)


def test_blank_and_first_write(ctx):
    d = store.load(ctx)
    assert d.nuevo
    assert d.state == {"schema_version": "1.0", "perfil": PERFIL, "temas": {}, "luego": [], "personales": {}, "clases": []}
    assert d.vocab == {"palabras": [], "repasos": [], "next_id": 1} and d.errores == []
    assert store.write_cycle(ctx, put) == (None, [])
    d = store.load(ctx)
    assert not d.nuevo and d.state["perfil"]["nombre"] == "Zoe"


@pytest.mark.parametrize("lost", ["state.json", "vocab.json"])
def test_incomplete_data_refused(ctx, lost):
    seed(ctx)
    (ctx.tdir / lost).unlink()
    before = files(ctx.root)
    for f in (lambda: store.load(ctx), lambda: store.write_cycle(ctx, put)):
        with pytest.raises(TutorError) as e:
            f()
        assert e.value.code == 11
    assert files(ctx.root) == before


def test_only_snapshot_refused(ctx):
    (ctx.tdir / "backups/20261211T040000Z").mkdir(parents=True)
    with pytest.raises(TutorError) as e:
        store.write_cycle(ctx, put)
    assert e.value.code == 11 and [p.name for p in ctx.tdir.iterdir()] == ["backups"]


@pytest.mark.parametrize("lost", [None, "vocab.json"])
def test_newer_major_refused(ctx, lost):
    seed(ctx)
    (ctx.tdir / "lock").unlink()
    if lost:
        (ctx.tdir / lost).unlink()
    s = json.loads((ctx.tdir / "state.json").read_text())
    s["schema_version"] = "2.0"
    (ctx.tdir / "state.json").write_text(json.dumps(s))
    before = files(ctx.root)
    for f in (lambda: store.load(ctx), lambda: store.write_cycle(ctx, put)):
        with pytest.raises(TutorError) as e:
            f()
        assert (e.value.code, e.value.line) == (12, NEWER)
    assert files(ctx.root) == before


@pytest.mark.parametrize("text", ["{", '{"perfil": {}}', "[]"])
def test_unreadable_refused(ctx, text):
    seed(ctx)
    (ctx.tdir / "state.json").write_text(text)
    before = files(ctx.root)
    for f in (lambda: store.load(ctx), lambda: store.write_cycle(ctx, put)):
        with pytest.raises(TutorError) as e:
            f()
        assert e.value.code == 11
    assert files(ctx.root) == before


def test_unknown_fields_and_newer_minor_kept(ctx):
    seed(ctx)
    s = json.loads((ctx.tdir / "state.json").read_text())
    s.update(schema_version="1.7", futuro={"x": 1})
    s["perfil"]["color"] = "azul"
    (ctx.tdir / "state.json").write_text(json.dumps(s))
    (ctx.tdir / "vocab.json").write_text(json.dumps(
        {"palabras": [{"id": 1, "es": "x", "nuevo": 1}], "repasos": [], "next_id": 2, "otro": []}))
    (ctx.tdir / "errores.jsonl").write_text(json.dumps({"t": "t", "sub": "uso", "tema": None, "clase_id": None, "x": 1}) + "\n")
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(unidad="3"))
    d = store.load(ctx)
    assert d.state["schema_version"] == "1.7" and d.state["futuro"] == {"x": 1} and d.state["perfil"]["color"] == "azul"
    assert d.vocab["palabras"][0]["nuevo"] == 1 and d.vocab["otro"] == [] and d.errores[0]["x"] == 1
    assert d.state["perfil"]["unidad"] == "3"


def test_mutate_error_changes_nothing(ctx):
    seed(ctx)
    before = files(ctx.root)

    def mutate(d):
        d.state["perfil"]["unidad"] = "9"
        raise TutorError(10, "неверно")
    with pytest.raises(TutorError):
        store.write_cycle(ctx, mutate)
    assert files(ctx.root) == before


def test_commit_renames_new_files_state_last(ctx, monkeypatch):
    pairs, real = [], os.replace

    def spy(a, b):
        pairs.append((Path(a).name, Path(b).name))
        return real(a, b)
    monkeypatch.setattr(os, "replace", spy)
    store.commit(ctx, store.blank(), {ctx.root / "clases/2026-12-11.md": "<!-- clase_id: x -->\n"})
    final = [(a, b) for a, b in pairs if not b.endswith(".new")]
    assert {b for _, b in final} == {"2026-12-11.md", "errores.jsonl", "vocab.json", "state.json"}
    assert all(a == b + ".new" for a, b in final) and final[-1][1] == "state.json"
    assert (max(k for k, (_, to) in enumerate(pairs) if to.endswith(".new"))
            < min(k for k, (_, to) in enumerate(pairs) if not to.endswith(".new")))


def test_write_atomic_keeps_old_file(tmp_path, monkeypatch):
    p = tmp_path / "state.json"
    store.write_atomic(p, "viejo")

    def boom(a, b):
        raise OSError("x")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.write_atomic(p, "nuevo")
    assert p.read_text() == "viejo" and [x.name for x in tmp_path.iterdir()] == ["state.json"]


def test_snapshot_by_age(ctx):
    seed(ctx)
    (ctx.tdir / "log.txt").write_text("x\n")
    for h in (1, 6, 8):
        at(ctx, h)
        store.write_cycle(ctx, lambda d: d.state["perfil"].update(unidad=str(h)))
    assert snaps(ctx) == ["20261211T110000Z", "20261211T180000Z"]
    for n in snaps(ctx):
        assert sorted(p.name for p in (ctx.tdir / "backups" / n).iterdir()) == ["errores.jsonl", "state.json", "vocab.json"]
    u = lambda n: json.loads((ctx.tdir / "backups" / n / "state.json").read_text())["perfil"]["unidad"]
    assert u("20261211T110000Z") is None and u("20261211T180000Z") == "6"


def test_rotation_keeps_10_and_premig(ctx):
    seed(ctx)
    store.snapshot(ctx, premig=True)
    for h in range(1, 13):
        at(ctx, h)
        store.snapshot(ctx)
    store.rotate(ctx)
    assert snaps(ctx) == ["20261211T100000Z-premig"] + [f"20261211T{h}0000Z" for h in range(13, 23)]
    at(ctx, 13)
    store.snapshot(ctx, premig=True)
    assert [n for n in snaps(ctx) if n.endswith("-premig")] == ["20261211T230000Z-premig"]


def test_second_writer_waits_and_sees_first(ctx):
    p = spawn(WRITER, ctx.root, REPO / "scripts")
    t = time.monotonic()
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(unidad="5"))
    waited = time.monotonic() - t
    assert p.wait(10) == 0 and waited > 0.5
    perfil = store.load(ctx).state["perfil"]
    assert (perfil["nombre"], perfil["unidad"]) == ("A", "5")


def test_lock_busy_longer_than_window(ctx):
    seed(ctx)
    ctx.cfg = dataclasses.replace(ctx.cfg, LOCK_WAIT_S=0.3)
    before = files(ctx.root)
    p = spawn(HOLD, ctx.tdir / "lock")
    try:
        with pytest.raises(TutorError) as e:
            store.write_cycle(ctx, lambda d: d.state["perfil"].update(nombre="B"))
        assert e.value.code == 11 and files(ctx.root) == before
        assert store.load(ctx).state["perfil"]["nombre"] == "Zoe"
    finally:
        p.kill()
        p.wait()


def test_killed_holder_leaves_no_lock(ctx):
    p = spawn(HOLD, ctx.tdir / "lock")
    p.kill()
    p.wait()
    ctx.cfg = dataclasses.replace(ctx.cfg, LOCK_WAIT_S=0.3)
    store.write_cycle(ctx, put)
    assert store.load(ctx).state["perfil"]["nombre"] == "Zoe"


def test_carpeta_sin_permiso_de_escritura(ctx, run):
    if os.geteuid() == 0:
        pytest.skip("root пишет всюду")
    seed(ctx)
    before = files(ctx.root)
    os.chmod(ctx.tdir, 0o500)
    try:
        with pytest.raises(TutorError) as e:
            store.write_cycle(ctx, put)
        assert (e.value.code, e.value.line) == (11, store.NO_ACCESS)
        assert "\n" not in e.value.line and "Traceback" not in e.value.line
        cli._SUBCOMMANDS["_w"] = lambda sub: sub.add_parser("_w").set_defaults(
            _func=lambda c, a, s: store.write_cycle(c, put)[1] and 0)
        try:
            assert run("_w") == (11, store.NO_ACCESS + " (код 11)\n")
        finally:
            del cli._SUBCOMMANDS["_w"]
    finally:
        os.chmod(ctx.tdir, 0o755)
    assert files(ctx.root) == before and not (ctx.tdir / "log.txt").exists()


def test_after_commit_failure_is_a_mark(ctx, monkeypatch):
    def boom(ctx, d):
        raise RuntimeError("Zoe")
    monkeypatch.setattr(store, "after_commit", [boom])
    ctx.cmd = "clase"

    def mutate(d):
        put(d)
        return 7
    assert store.write_cycle(ctx, mutate) == (7, [store.AFTER_FAIL])
    assert re.fullmatch(r"\S+Z clase 0 RuntimeError test_store\.py:\d+\n", (ctx.tdir / "log.txt").read_text())
