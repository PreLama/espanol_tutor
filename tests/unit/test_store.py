import dataclasses
import errno
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import REPO, arbol
from tutorlib import cli, store, vocabdb
from tutorlib.codigos import TutorError

NEWER = "Репетитор обновился. Закрой эту сессию и открой новую"
PERFIL = {
    "nombre": None, "genero": None, "trato": "ty",
    "escuela": None, "nivel_curso": None, "unidad": None, "estudia": None,
    "objetivos": [], "trabajo": None,
    "nivel": None, "espanol": None,
    "vocab_modo": "builtin", "anki_mazo": "Espanol", "anki_perfil": None,
    "onboarding": None, "minutos_dia": 15, "respuesta": "auto",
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


def put(d):
    d.state["perfil"]["nombre"] = "Zoe"


def at(ctx, h):
    ctx.clock = lambda: datetime(2026, 12, 11, 10, tzinfo=timezone.utc) + timedelta(hours=h)


def snaps(ctx):
    return sorted(p.name for p in (ctx.tdir / "backups").iterdir())


@pytest.fixture
def spawn():   # дочерний процесс: на выходе из теста закрываем pipe и убиваем, чтобы не копились
    procs = []

    def _spawn(code, *args):
        p = subprocess.Popen([sys.executable, "-c", code, *map(str, args)], stdout=subprocess.PIPE, text=True)
        procs.append(p)
        assert p.stdout.readline().strip(), "дочерний процесс упал"
        return p
    yield _spawn
    for p in procs:
        p.kill()
        p.wait()
        p.stdout.close()


def seed(ctx):
    store.write_cycle(ctx, put)


def test_blank_and_first_write(ctx):
    d = store.load(ctx)
    assert d.state == {"schema_version": "2.0", "perfil": PERFIL, "temas": {}, "luego": [], "personales": {}, "clases": []}
    assert d.vocab == {"palabras": [], "repasos": [], "next_id": 1} and d.errores == []
    assert store.write_cycle(ctx, put) == (None, [])
    d = store.load(ctx)
    assert d.state["perfil"]["nombre"] == "Zoe"


@pytest.mark.parametrize("lost", ["state.json", "vocab.db"])
def test_incomplete_data_refused(ctx, lost):
    seed(ctx)
    (ctx.tdir / lost).unlink()
    before = arbol(ctx.root)
    for f in (lambda: store.load(ctx), lambda: store.write_cycle(ctx, put)):
        with pytest.raises(TutorError) as e:
            f()
        assert e.value.code == 11
    assert arbol(ctx.root) == before


def test_only_snapshot_refused(ctx):
    (ctx.tdir / "backups/20261211T040000Z").mkdir(parents=True)
    with pytest.raises(TutorError) as e:
        store.write_cycle(ctx, put)
    assert e.value.code == 11 and [p.name for p in ctx.tdir.iterdir()] == ["backups"]


@pytest.mark.parametrize("lost", [None, "vocab.db"])
def test_newer_major_refused(ctx, lost):
    seed(ctx)
    (ctx.tdir / "lock").unlink()
    if lost:
        (ctx.tdir / lost).unlink()
    s = json.loads((ctx.tdir / "state.json").read_text())
    s["schema_version"] = "3.0"
    (ctx.tdir / "state.json").write_text(json.dumps(s))
    before = arbol(ctx.root)
    for f in (lambda: store.load(ctx), lambda: store.write_cycle(ctx, put)):
        with pytest.raises(TutorError) as e:
            f()
        assert (e.value.code, e.value.line) == (12, NEWER)
    assert arbol(ctx.root) == before


@pytest.mark.parametrize("text", ["{", '{"perfil": {}}', "[]"])
def test_unreadable_refused(ctx, text):
    seed(ctx)
    (ctx.tdir / "state.json").write_text(text)
    before = arbol(ctx.root)
    for f in (lambda: store.load(ctx), lambda: store.write_cycle(ctx, put)):
        with pytest.raises(TutorError) as e:
            f()
        assert e.value.code == 11
    assert arbol(ctx.root) == before


def test_unknown_fields_and_newer_minor_kept(ctx):
    seed(ctx)
    s = json.loads((ctx.tdir / "state.json").read_text())
    s.update(schema_version="2.7", futuro={"x": 1})
    s["perfil"]["color"] = "azul"
    (ctx.tdir / "state.json").write_text(json.dumps(s))
    db = ctx.tdir / "vocab.db"
    db.unlink()
    db.touch()
    vocabdb.escribir(db, {"palabras": [{"id": 1, "es": "x", "nuevo": 1}], "repasos": [], "next_id": 2, "otro": []}, None)
    (ctx.tdir / "errores.jsonl").write_text(json.dumps({"t": "t", "sub": "uso", "tema": None, "clase_id": None, "x": 1}) + "\n")
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(unidad="3"))
    d = store.load(ctx)
    assert d.state["schema_version"] == "2.7" and d.state["futuro"] == {"x": 1} and d.state["perfil"]["color"] == "azul"
    assert d.vocab["palabras"][0]["nuevo"] == 1 and d.vocab["otro"] == [] and d.errores[0]["x"] == 1
    assert d.state["perfil"]["unidad"] == "3"


def test_mutate_error_changes_nothing(ctx):
    seed(ctx)
    before = arbol(ctx.root)

    def mutate(d):
        d.state["perfil"]["unidad"] = "9"
        raise TutorError(10, "неверно")
    with pytest.raises(TutorError):
        store.write_cycle(ctx, mutate)
    assert arbol(ctx.root) == before


def test_commit_renames_new_files_state_last(ctx, monkeypatch):
    pairs, real = [], os.replace

    def spy(a, b):
        pairs.append((Path(a).name, Path(b).name))
        return real(a, b)
    monkeypatch.setattr(os, "replace", spy)
    d = store.blank()
    d.extra[ctx.root / "clases/2026-12-11.md"] = "<!-- clase_id: x -->\n"
    store.commit(ctx, d)
    final = [(a, b) for a, b in pairs if not b.endswith(".new")]
    assert {b for _, b in final} == {"2026-12-11.md", "errores.jsonl", "vocab.db", "state.json"}
    assert all(a == b + ".new" for a, b in final if b != "vocab.db") and final[-1][1] == "state.json"
    assert (max(k for k, (_, to) in enumerate(pairs) if to.endswith(".new"))
            < min(k for k, (_, to) in enumerate(pairs) if not to.endswith(".new")))


def test_write_atomic_keeps_old_file(tmp_path, monkeypatch):
    p = tmp_path / "state.json"
    store.write_atomic(p, "viejo")

    def boom(_a, _b):
        raise OSError("x")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        store.write_atomic(p, "nuevo")
    assert p.read_text() == "viejo" and [x.name for x in tmp_path.iterdir()] == ["state.json"]


def test_bom_de_bloc_de_notas(ctx):
    seed(ctx)
    (ctx.tdir / "vocab.db").unlink()   # словарь еще в vocab.json: перенос читает его с BOM
    (ctx.tdir / "vocab.json").write_text(json.dumps({"palabras": [], "repasos": [], "next_id": 1}))
    for p in store._paths(ctx):   # старый Блокнот и PowerShell 5.1 пишут UTF-8 с BOM
        p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(unidad="7"))
    assert store.load(ctx).state["perfil"]["unidad"] == "7"


def test_snapshot_by_age(ctx):
    seed(ctx)
    (ctx.tdir / "log.txt").write_text("x\n")
    for h in (1, 6, 8):
        at(ctx, h)
        store.write_cycle(ctx, lambda d, h=h: d.state["perfil"].update(unidad=str(h)))
    assert snaps(ctx) == ["20261211T110000Z", "20261211T180000Z"]
    for n in snaps(ctx):
        assert sorted(p.name for p in (ctx.tdir / "backups" / n).iterdir()) == ["errores.jsonl", "state.json", "vocab.db"]
    def u(n):
        return json.loads((ctx.tdir / "backups" / n / "state.json").read_text())["perfil"]["unidad"]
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


def test_second_writer_waits_and_sees_first(ctx, spawn):
    p = spawn(WRITER, ctx.root, REPO / "scripts")
    t = time.monotonic()
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(unidad="5"))
    waited = time.monotonic() - t
    assert p.wait(10) == 0 and waited > 0.5
    perfil = store.load(ctx).state["perfil"]
    assert (perfil["nombre"], perfil["unidad"]) == ("A", "5")


def test_lock_busy_longer_than_window(ctx, spawn):
    seed(ctx)
    ctx.cfg = dataclasses.replace(ctx.cfg, LOCK_WAIT_S=0.3)
    before = arbol(ctx.root)
    p = spawn(HOLD, ctx.tdir / "lock")
    try:
        with pytest.raises(TutorError) as e:
            store.write_cycle(ctx, lambda d: d.state["perfil"].update(nombre="B"))
        assert e.value.code == 11 and arbol(ctx.root) == before
        assert store.load(ctx).state["perfil"]["nombre"] == "Zoe"
    finally:
        p.kill()
        p.wait()


def test_killed_holder_leaves_no_lock(ctx, spawn):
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
    before = arbol(ctx.root)
    os.chmod(ctx.tdir, 0o500)
    try:
        with pytest.raises(TutorError) as e:
            store.write_cycle(ctx, put)
        assert (e.value.code, e.value.line) == (11, store.NO_ACCESS)
        assert "\n" not in e.value.line and "Traceback" not in e.value.line
        cli._SUBCOMMANDS["_w"] = lambda sub: sub.add_parser("_w").set_defaults(
            _func=lambda c, _a, _s: store.write_cycle(c, put)[1] and 0)
        try:
            assert run("_w") == (11, store.NO_ACCESS + " (код 11)\n")
        finally:
            del cli._SUBCOMMANDS["_w"]
    finally:
        os.chmod(ctx.tdir, 0o755)
    assert arbol(ctx.root) == before and not (ctx.tdir / "log.txt").exists()


def test_after_commit_failure_is_a_mark(ctx, monkeypatch):
    def boom(_ctx, _d):
        raise RuntimeError("Zoe")
    monkeypatch.setattr(store, "after_commit", [boom])
    ctx.cmd = "clase"

    def mutate(d):
        put(d)
        return 7
    assert store.write_cycle(ctx, mutate) == (7, [store.AFTER_FAIL])
    assert re.fullmatch(r"\S+Z clase 0 RuntimeError test_store\.py:\d+\n", (ctx.tdir / "log.txt").read_text())


def test_future_snapshot_does_not_evict_real(ctx):
    seed(ctx)
    for h in range(1, 12):
        at(ctx, h)
        store.snapshot(ctx)
    at(ctx, 0)
    (ctx.tdir / "backups/20990101T000000Z").mkdir()
    at(ctx, 12)
    store.snapshot(ctx)
    store.rotate(ctx)
    n = snaps(ctx)
    assert "20990101T000000Z" in n and len(n) == 11  # 10 настоящих + будущий; вытеснен только самый старый настоящий
    assert "20261211T110000Z" not in n and "20261211T220000Z" in n


def test_snapshot_keep_zero(ctx):
    seed(ctx)
    store.snapshot(ctx)
    ctx.cfg = dataclasses.replace(ctx.cfg, SNAPSHOT_KEEP=0)
    store.rotate(ctx)
    assert snaps(ctx) == []


def test_icloud_stub_refused_when_vocab_missing(ctx):
    seed(ctx)
    (ctx.tdir / "vocab.db").unlink()
    (ctx.tdir / ".vocab.db.icloud").write_text("")
    with pytest.raises(TutorError) as e:
        store.load(ctx)
    assert (e.value.code, e.value.line) == (11, store.ICLOUD)


def test_write_atomic_keeps_mode(tmp_path):
    p = tmp_path / "x.html"
    p.write_text("a")
    p.chmod(0o640)
    store.write_atomic(p, "b")
    assert p.read_text() == "b" and p.stat().st_mode & 0o777 == 0o640
    q = tmp_path / "nuevo"
    store.write_atomic(q, "c")
    assert q.stat().st_mode & 0o777 & ~0o022 == 0o644 & ~0o022


def test_commit_keeps_data_mode_and_skips_unchanged(ctx):
    seed(ctx)
    (ctx.tdir / "state.json").chmod(0o600)
    store.write_cycle(ctx, put)  # те же данные
    st = ctx.tdir / "state.json"
    assert st.stat().st_mode & 0o777 == 0o600
    before = {p.name: p.stat().st_mtime_ns for p in (st, ctx.tdir / "vocab.db", ctx.tdir / "errores.jsonl")}
    store.write_cycle(ctx, put)
    assert before == {p.name: p.stat().st_mtime_ns for p in (st, ctx.tdir / "vocab.db", ctx.tdir / "errores.jsonl")}
    store.write_cycle(ctx, lambda d: d.vocab.update(next_id=5))
    after = {p.name: p.stat().st_mtime_ns for p in (st, ctx.tdir / "vocab.db", ctx.tdir / "errores.jsonl")}
    assert after["vocab.db"] != before["vocab.db"]
    assert after["state.json"] == before["state.json"] and after["errores.jsonl"] == before["errores.jsonl"]


def test_commit_cleans_stale_leftovers(ctx):
    seed(ctx)
    old = [ctx.root / ".tmp-abcd1234", ctx.tdir / ".tmp-efgh5678", ctx.tdir / "vocab.json.new"]
    keep = [ctx.tdir / ".tmp-fresco12", ctx.tdir / "notas.new", ctx.root / ".tmp-mio"]   # чужая запись в процессе и файлы ученика
    for p in old + keep:
        p.write_text("x")
    for p in old[:2]:
        os.utime(p, (time.time() - store.RESTO_S - 1,) * 2)
    store.write_cycle(ctx, put)
    assert not any(p.exists() for p in old) and all(p.exists() for p in keep)


def test_cambio_de_tipo_se_escribe(ctx):   # 1 == True для ==, но в файле это разные значения
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(x=1))
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(x=True))
    assert store.load(ctx).state["perfil"]["x"] is True


def test_lectura_sin_permiso_es_11(ctx):
    seed(ctx)
    (ctx.tdir / "state.json").chmod(0)
    try:
        with pytest.raises(TutorError) as ei:
            store.write_cycle(ctx, put)
        assert (ei.value.code, ei.value.line) == (11, store.NO_ACCESS)
    finally:
        (ctx.tdir / "state.json").chmod(0o644)


def test_locked_creates_data_dir(tmp_path, ctx):
    ctx.root = tmp_path / "otra"
    ctx.root.mkdir()
    store.write_cycle(ctx, put)
    assert store.load(ctx).state["perfil"]["nombre"] == "Zoe"


@pytest.mark.parametrize("err, line", [(errno.ENOSPC, store.NO_SPACE), (errno.EIO, store.NO_WRITE), (errno.EROFS, store.NO_ACCESS)])
def test_disk_errors_mapped_and_logged(ctx, monkeypatch, err, line):
    seed(ctx)

    def boom(*_a, **_k):
        raise OSError(err, "Zoe secreto")
    monkeypatch.setattr(store, "write_atomic", boom)
    ctx.cmd = "clase"
    with pytest.raises(TutorError) as e:
        store.write_cycle(ctx, lambda d: d.state["perfil"].update(unidad="7"))
    assert (e.value.code, e.value.line) == (11, line) and "Zoe" not in e.value.line


def test_mutate_permission_error_is_not_no_access(ctx):
    seed(ctx)

    def mutate(_d):
        raise PermissionError("x")
    with pytest.raises(PermissionError):
        store.write_cycle(ctx, mutate)


@pytest.mark.parametrize("falta", ["vocab.db", "errores.jsonl"])
def test_falta_archivo_sin_icloud(ctx, falta):   # state.json есть, второго файла нет: отказ, а не пустой словарь поверх
    seed(ctx)
    (ctx.tdir / falta).unlink()
    with pytest.raises(TutorError) as e:
        store.load(ctx)
    assert e.value.code == 11 and f"нет {falta}" in e.value.line and "backups" in e.value.line


def test_ramas_windows(ctx, monkeypatch, tmp_path):   # сама Windows здесь не проверяется, только ветки кода
    import types
    cerrado = []

    def locking(fd, modo, n):
        cerrado.append((modo, n))
        if len(cerrado) == 1:
            raise PermissionError(13, "занят")   # так msvcrt отвечает на чужой замок
    monkeypatch.setattr(store.sys, "platform", "win32")
    monkeypatch.setattr(store, "msvcrt", types.SimpleNamespace(LK_NBLCK=2, locking=locking), raising=False)
    with store.locked(ctx):
        pass
    assert cerrado == [(2, 1), (2, 1)]
    real, fallos = store.os.replace, [PermissionError(), PermissionError()]   # антивирус держит файл две попытки

    def replace(a, b):
        if fallos:
            raise fallos.pop()
        real(a, b)
    monkeypatch.setattr(store.os, "replace", replace)
    monkeypatch.delattr(store.os, "fchmod")
    store.write_atomic(tmp_path / "a.txt", "uno\ndos\n")
    assert (tmp_path / "a.txt").read_bytes() == b"uno\ndos\n" and not fallos
    fallos[:] = [PermissionError()]   # снимок: папку с только что скопированными файлами тоже держит антивирус
    monkeypatch.setattr(store.time, "sleep", lambda _s: None)
    assert store.snapshot(ctx).is_dir() and not fallos


# --- словарь в vocab.db (этап 1 карточек в панели) ---

LEGADO = {"palabras": [{"id": 2, "es": "el niño", "ru": ["реб\u0451нок"], "ejemplos": ["El niño come."], "nuevo": 1},
                       {"id": 1, "es": "la casa", "ru": ["дом"], "ejemplos": [], "fsrs": None}],
          "repasos": [{"t": "2026-12-10T10:00:00Z", "palabra": 1, "r": "ok", "rating": "good"}], "next_id": 3, "otro": [1]}
LEIDO = vocabdb.subir(json.loads(json.dumps(LEGADO)), 1)   # vocab.json после шагов PASOS в памяти


def legado(ctx, vocab=LEGADO, version="1.7"):
    """Папка ученика до обновления: state 1.x и vocab.json."""
    seed(ctx)
    (ctx.tdir / "vocab.db").unlink()
    s = json.loads((ctx.tdir / "state.json").read_text())
    s.update(schema_version=version, futuro={"x": 1})
    (ctx.tdir / "state.json").write_text(json.dumps(s))
    (ctx.tdir / "vocab.json").write_text(json.dumps(vocab, ensure_ascii=False, indent=2), encoding="utf-8")
    return (ctx.tdir / "vocab.json").read_bytes()


def filas(ctx, sql):
    with closing(sqlite3.connect(ctx.tdir / "vocab.db")) as c:
        return c.execute(sql).fetchall()


def test_lectura_sin_cambios_no_crea_nada(ctx):   # читатель без замка на старых данных ничего не переносит
    legado(ctx)
    before = arbol(ctx.root)
    d = store.load(ctx)
    assert d.vocab == LEIDO and d.vprev is None and arbol(ctx.root) == before


def test_migracion_en_la_primera_escritura(ctx):
    bytes_json = legado(ctx)
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(unidad="3"))
    t = ctx.tdir
    assert not (t / "vocab.json").exists() and (t / "vocab.db").exists()
    [premig] = [n for n in snaps(ctx) if n.endswith("-premig")]
    assert (t / "backups" / premig / "vocab.json").read_bytes() == bytes_json
    assert json.loads((t / "backups" / premig / "state.json").read_text())["schema_version"] == "1.7"
    d = store.load(ctx)
    assert d.state["schema_version"] == "2.0" and d.state["futuro"] == {"x": 1} and d.state["perfil"]["unidad"] == "3"
    assert d.vocab == {**LEIDO, "palabras": LEIDO["palabras"][::-1]}   # порядок слов - по id
    assert sorted(p.name for p in t.iterdir()) == ["backups", "errores.jsonl", "lock", "state.json", "vocab.db"]
    store.write_cycle(ctx, put)
    assert [n for n in snaps(ctx) if n.endswith("-premig")] == [premig]   # второй записи перенос не нужен


@pytest.mark.parametrize("donde", ["replace", "verificar"])
def test_migracion_cortada_deja_vocab_json(ctx, monkeypatch, donde):
    bytes_json = legado(ctx)
    real = os.replace

    def replace(a, b):
        if Path(b).name == "vocab.db":
            raise OSError(errno.EIO, "обрыв")
        return real(a, b)
    if donde == "replace":
        monkeypatch.setattr(os, "replace", replace)
    else:
        monkeypatch.setattr(vocabdb, "leer", lambda p: ({}, None))
    with pytest.raises(TutorError) as e:
        store.write_cycle(ctx, put)
    assert e.value.code == 11
    t = ctx.tdir
    assert (t / "vocab.json").read_bytes() == bytes_json and not (t / "vocab.db").exists()
    assert not list(t.glob(".tmp-*"))
    monkeypatch.undo()
    assert store.load(ctx).vocab == LEIDO   # state.json мог стать 2.0: vocab.json при нем читается
    store.write_cycle(ctx, put)
    assert store.load(ctx).vocab["palabras"][0]["id"] == 1 and not (t / "vocab.json").exists()


def test_migracion_con_id_repetido_se_niega(ctx):   # повтор id: отказ, а не потеря слова в базе
    malo = {**LEGADO, "palabras": LEGADO["palabras"] + [{"id": 1, "es": "otra"}]}
    bytes_json = legado(ctx, malo)
    with pytest.raises(TutorError) as e:
        store.write_cycle(ctx, put)
    assert e.value.code == 11 and "vocab.json" in e.value.line
    assert (ctx.tdir / "vocab.json").read_bytes() == bytes_json and not (ctx.tdir / "vocab.db").exists()
    assert store._snaps(ctx) == []   # отказ до снимка: прежний -premig не вытесняется


def test_state_viejo_junto_a_la_base_sube_a_2(ctx):   # state.json 1.x из старого снимка рядом с базой
    seed(ctx)
    s = json.loads((ctx.tdir / "state.json").read_text())
    s["schema_version"] = "1.0"
    (ctx.tdir / "state.json").write_text(json.dumps(s))
    store.write_cycle(ctx, lambda d: None)
    assert store.load(ctx).state["schema_version"] == "2.0"


def test_base_de_esquema_nuevo_se_niega(ctx):
    seed(ctx)
    with closing(sqlite3.connect(ctx.tdir / "vocab.db")) as c, c:
        c.execute("UPDATE meta SET v = '99' WHERE k = 'schema'")
    with pytest.raises(TutorError) as e:
        store.load(ctx)
    assert (e.value.code, e.value.line) == (12, NEWER)


def test_repaso_escribe_una_fila_y_anade_repaso(ctx, monkeypatch):
    from fakes import sembrar
    from tutorlib import memoria
    sembrar(ctx, [f"la cosa{i}" for i in range(20)])
    real, escritas = vocabdb.escribir, []
    monkeypatch.setattr(vocabdb, "escribir", lambda *a: escritas.append(real(*a)) or escritas[-1])
    for pid in (5, 6):
        store.write_cycle(ctx, lambda d, pid=pid: memoria.review(d, pid, "ok", ctx))
    assert escritas == [1, 1]
    assert filas(ctx, "SELECT palabra FROM repasos ORDER BY n") == [(5,), (6,)]
    assert [r["palabra"] for r in store.load(ctx).vocab["repasos"]] == [5, 6]
    assert not (ctx.tdir / "vocab.db-journal").exists()


def test_quitar_borra_fila_y_busqueda(ctx, run):
    from fakes import sembrar
    sembrar(ctx, ["el tren", "el niño"])
    assert filas(ctx, "SELECT rowid FROM buscar WHERE buscar MATCH 'nino'") == [(2,)]
    assert run("vocab", "quitar", "el tren")[0] == 0
    assert filas(ctx, "SELECT id FROM palabras") == [(2,)] and filas(ctx, "SELECT rowid FROM buscar") == [(2,)]


def test_busqueda_sin_tildes_ni_yo(ctx):
    legado(ctx)
    store.write_cycle(ctx, put)
    for q, ids in (("nino", [(2,)]), ("ребенок", [(2,)]), ("niño", [(2,)]), ("дом", [(1,)])):
        assert filas(ctx, f"SELECT rowid FROM buscar WHERE buscar MATCH '{q}'") == ids, q


def test_diario_caliente_se_revierte_al_leer(ctx):   # писатель убит посреди транзакции: читатель без замка откатывает журнал
    seed(ctx)
    corte = """
import os, sqlite3, sys
c = sqlite3.connect(sys.argv[1], isolation_level=None)
c.execute("PRAGMA cache_size=1")
c.execute("BEGIN IMMEDIATE")
for i in range(5000):
    c.execute("INSERT INTO palabras(id, datos) VALUES (?, ?)", (1000 + i, "x" * 200))
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", corte, str(ctx.tdir / "vocab.db")], check=True)
    assert (ctx.tdir / "vocab.db-journal").exists()
    assert store.load(ctx).vocab["palabras"] == [] and not (ctx.tdir / "vocab.db-journal").exists()


def test_base_solo_lectura_es_no_access(ctx):
    if os.geteuid() == 0:
        pytest.skip("root пишет всюду")
    seed(ctx)
    (ctx.tdir / "vocab.db").chmod(0o444)
    try:
        with pytest.raises(TutorError) as e:
            store.write_cycle(ctx, lambda d: d.vocab.update(next_id=9))
        assert (e.value.code, e.value.line) == (11, store.NO_ACCESS)
    finally:
        (ctx.tdir / "vocab.db").chmod(0o644)


def test_10k_palabras_una_tarjeta_rapido(ctx, capsys):
    from tutorlib import memoria
    d = store.blank()
    d.vocab["palabras"] = [{"id": i, "es": f"la cosa{i}", "ru": ["вещь"], "ejemplos": [f"Tengo la cosa{i}."], "fsrs": None,
                            "fsrs_prod": None, "prod_abierta": False, "primer_repaso": None, "tags": []} for i in range(1, 10001)]
    d.vocab["repasos"] = [{"t": "2026-12-10T10:00:00Z", "palabra": i, "r": "ok", "rating": "good"} for i in range(1, 30001)]
    d.vocab["next_id"] = 10001
    store.commit(ctx, d)
    store.snapshot(ctx)
    t = time.perf_counter()
    store.write_cycle(ctx, lambda d: memoria.review(d, 77, "ok", ctx))
    dt = time.perf_counter() - t
    with capsys.disabled():
        print(f"\n10k слов, write_cycle одной оценки: {dt * 1000:.0f} мс")
    assert dt < 1.5


def test_paso_de_esquema_un_premig(ctx, monkeypatch):   # шаг PASOS (этап 2): чтение в памяти, запись под одним -premig
    def paso(v):
        v["palabras"][0]["paso"] = 1
    legado(ctx)
    monkeypatch.setattr(vocabdb, "PASOS", [paso])
    monkeypatch.setattr(vocabdb, "SCHEMA", 2)
    assert store.load(ctx).vocab["palabras"][0] == {**LEGADO["palabras"][0], "paso": 1}   # шаг идет и по vocab.json
    store.write_cycle(ctx, put)
    [premig] = [n for n in snaps(ctx) if n.endswith("-premig")]
    assert (ctx.tdir / "backups" / premig / "vocab.json").exists()
    assert filas(ctx, "SELECT v FROM meta WHERE k = 'schema'") == [("2",)]
    with closing(sqlite3.connect(ctx.tdir / "vocab.db")) as c, c:   # база схемы 1: шаг еще не записан
        c.execute("UPDATE meta SET v = '1' WHERE k = 'schema'")
        c.execute("UPDATE palabras SET datos = json_remove(datos, '$.paso')")
    at(ctx, 1)
    real, escritas = vocabdb.escribir, []
    monkeypatch.setattr(vocabdb, "escribir", lambda *a: escritas.append(real(*a)) or escritas[-1])
    assert store.load(ctx).vocab["palabras"][0]["paso"] == 1
    store.write_cycle(ctx, lambda d: None)
    assert escritas == [1] and filas(ctx, "SELECT v FROM meta WHERE k = 'schema'") == [("2",)]
    premig_, premig2 = [n for n in snaps(ctx) if n.endswith("-premig")]   # снимок с vocab.json остается рядом с новым
    assert premig_ == premig and premig2 != premig and (ctx.tdir / "backups" / premig2 / "vocab.db").exists()


def test_fallo_de_la_base_no_toca_errores_ni_state(ctx, monkeypatch):   # база - первый шаг: повтор не задвоит ошибки
    seed(ctx)
    antes = {n: (ctx.tdir / n).read_bytes() for n in ("state.json", "errores.jsonl", "vocab.db")}

    def boom(*_a):
        raise sqlite3.OperationalError("database or disk is full")
    monkeypatch.setattr(vocabdb, "escribir", boom)

    def mutate(d):
        d.errores.append({"t": "t", "sub": "uso", "tema": None, "clase_id": None})
        d.state["perfil"]["unidad"] = "9"
        d.vocab["next_id"] = 9
    with pytest.raises(TutorError) as e:
        store.write_cycle(ctx, mutate)
    assert e.value.code == 11
    assert {n: (ctx.tdir / n).read_bytes() for n in antes} == antes
    monkeypatch.undo()
    store.write_cycle(ctx, mutate)
    assert len(store.load(ctx).errores) == 1 and not list(ctx.tdir.glob("*.new"))


def test_vocab_json_viejo_y_base_en_icloud(ctx):   # база выгружена, рядом остаток vocab.json: отказ iCloud, а не старый словарь
    seed(ctx)
    (ctx.tdir / "vocab.db").rename(ctx.tdir / ".vocab.db.icloud")
    (ctx.tdir / "vocab.json").write_text(json.dumps(LEGADO))
    for f in (lambda: store.load(ctx), lambda: store.write_cycle(ctx, put)):
        with pytest.raises(TutorError) as e:
            f()
        assert (e.value.code, e.value.line) == (11, store.ICLOUD)


@pytest.mark.parametrize("en_premig", ["igual", "nada", "otro"])
def test_resto_de_vocab_json_junto_a_la_base(ctx, en_premig):   # обрыв переноса между replace и unlink
    legado(ctx)
    texto = (ctx.tdir / "vocab.json").read_bytes()
    store.write_cycle(ctx, put)
    [pre] = [p for p in store._snaps(ctx) if p.name.endswith("-premig")]
    (ctx.tdir / "vocab.json").write_bytes(texto)
    if en_premig == "nada":
        (pre / "vocab.json").unlink()
    elif en_premig == "otro":
        (pre / "vocab.json").write_text("{}")
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(unidad="5"))
    assert (pre / "vocab.json").read_bytes() == (b"{}" if en_premig == "otro" else texto)
    assert (ctx.tdir / "vocab.json").exists() == (en_premig == "otro")   # чужой файл без копии не удаляется


def test_lectura_durante_la_migracion(ctx, monkeypatch):   # читатель без замка: vocab.json исчез между проверкой и чтением
    seed(ctx)
    real, vistos = Path.exists, []

    def exists(p):
        if p.name == "vocab.db" and len(vistos) < 2:
            vistos.append(p)
            return False
        return True if p.name == "vocab.json" else real(p)
    monkeypatch.setattr(Path, "exists", exists)
    assert store.load(ctx).vocab["next_id"] == 1 and len(vistos) == 2


def test_premig_con_vocab_json_no_se_vacia(ctx):
    seed(ctx)
    store.snapshot(ctx, premig=True)
    (ctx.tdir / "backups/20261211T100000Z-premig/vocab.json").write_text("{}")   # снимок до переноса в базу
    at(ctx, 1)
    store.snapshot(ctx, premig=True)   # следующий шаг схемы
    at(ctx, 2)
    store.snapshot(ctx, premig=True)
    assert [n for n in snaps(ctx) if n.endswith("-premig")] == ["20261211T100000Z-premig", "20261211T120000Z-premig"]
