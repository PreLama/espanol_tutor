import contextlib
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture
def tdir(tmp_path):
    d = tmp_path / "Espanol"
    (d / ".tutor").mkdir(parents=True)
    return d


@pytest.fixture
def cfg():
    import tutor
    return tutor.config()


@pytest.fixture
def fake_anki():
    from fakes import FakeAnki
    return FakeAnki()


@pytest.fixture(autouse=True)
def sin_pgrep(monkeypatch):
    from tutorlib import anki
    monkeypatch.setattr(anki, "anki_corriendo", lambda: False)


@pytest.fixture(autouse=True)
def sin_servidor(monkeypatch):   # tutor panel в тестах не поднимает отвязанный сервер и не открывает браузер
    from tutorlib import servidor
    def lanzar(_ctx):
        raise OSError("servidor: sin procesos en pruebas")
    monkeypatch.setattr(servidor, "lanzar", lanzar)
    monkeypatch.setattr(servidor, "navegador", lambda url: pytest.fail("navegador: " + url))


@pytest.fixture(autouse=True)
def sin_powershell(monkeypatch):   # ярлык DASHBOARD в Windows создает PowerShell: из тестов он не запускается
    from tutorlib import lanzador
    lanzador.powershell_real = getattr(lanzador, "powershell_real", lanzador._powershell)
    monkeypatch.setattr(lanzador, "_powershell", lambda env: pytest.fail("powershell: " + env["L_LNK"]))


@pytest.fixture(autouse=True)
def sin_red(monkeypatch):   # проверка обновления в хуке не ходит на GitHub из тестов
    from tutorlib import novedades
    monkeypatch.setattr(novedades, "bajar_sha", lambda repo, ref, timeout: None)


@pytest.fixture
def ctx(tdir, cfg, fake_anki):
    from tutorlib.anki import Anki
    from tutorlib.ctx import Ctx
    fake_anki.lock = tdir / ".tutor" / "lock"
    return Ctx(root=tdir, plugin=REPO, cfg=cfg,
               clock=lambda: datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc),
               tz=ZoneInfo("Europe/Madrid"), anki=Anki(fake_anki),
               curriculum_path=REPO / "tests/fixtures/temas_min.json", out=io.StringIO())


@pytest.fixture
def run(ctx, cfg):
    from tutorlib import cli

    def _run(*argv, stdin=None):
        ctx.out = io.StringIO()
        with contextlib.redirect_stdout(ctx.out):
            code = cli.main(list(argv), cfg, ctx_factory=lambda: ctx, stdin=io.StringIO(stdin or ""))
        return code, ctx.out.getvalue()
    return _run


BAD = ("usage:", "unrecognized arguments", "invalid choice", "are required", "expected one argument",
       "invalid int value", "traceback")


@pytest.fixture
def ru_line():
    def check(out, code):
        end = f" (код {code})\n"
        assert out.count("\n") == 1 and out.endswith(end), out
        assert re.search("[а-я]", out.removesuffix(end)), out
        assert not any(b in out.lower() for b in BAD), out
        return out
    return check


@pytest.fixture
def cur(ctx):
    from tutorlib import curriculum
    return curriculum.load(ctx.curriculum_path)


@pytest.fixture
def poner_palabras(ctx):
    from tutorlib import store, vocab  # импорт здесь: остальные тесты не падают, пока vocab.py нет
    def poner(*items, clase_id=None):
        store.write_cycle(ctx, lambda d: [vocab.add_or_merge(d.vocab, dict(i), "2026-12-11T10:00:00Z",
                                                              "clase 2026-12-11", clase_id) for i in items])
    return poner


@pytest.fixture
def rev(ctx):
    """Оценка карточки (как в панели: memoria.review под замком); возвращает строку журнала или None - дубль."""
    from tutorlib import memoria, store
    return lambda pid, outcome, tarjeta=None: store.write_cycle(
        ctx, lambda d: memoria.review(d, int(pid), outcome, ctx, tarjeta))[0]


@pytest.fixture
def cola_de(ctx):
    """Очередь дня: [(id, карточка, новая)]."""
    from tutorlib import memoria, store
    return lambda: [(e["p"]["id"], e["tarjeta"], e["nueva"]) for e in memoria.cola(store.load(ctx), ctx)]


@pytest.fixture
def plugin_tpl(tmp_path):
    p = tmp_path / "plugin"
    (p / "templates").mkdir(parents=True)
    (p / "templates/claude_md_block.md").write_text("Правило один.\nПравило два.\n", encoding="utf-8")
    return p


SIN_LOG = ("log.txt", "lock")   # служебные файлы, которые команды-читатели могут создавать


def arbol(root, ignore=()):   # байты всех файлов под root: снимок "до/после"
    return {str(p.relative_to(root)): p.read_bytes() for p in Path(root).rglob("*")
            if p.is_file() and p.name not in ignore}


def vocab_de(tdir):   # словарь папки ученика из .tutor/vocab.db (или снимка: передать папку с vocab.db)
    from tutorlib import vocabdb
    d = Path(tdir)
    return vocabdb.leer(d / "vocab.db" if (d / "vocab.db").exists() else d / ".tutor/vocab.db")[0]


def src(s):   # stdin хука SessionStart
    return json.dumps({"hook_event_name": "SessionStart", "source": s})


def carpeta_grande(ctx, n_palabras=3000, n_errores=2000):
    """Худший размер папки ученика; слова идут через vocab.add_or_merge, а не рукописной схемой."""
    from tutorlib import curriculum, store, vocab
    from tutorlib.perfil import OBJETIVOS
    cfg, t0 = ctx.cfg, "2026-12-10T10:00:00Z"
    d = store.blank()
    largo = "я" * cfg.FIELD_MAX
    d.state["perfil"].update(nombre=largo, escuela=largo, estudia=largo, trabajo=largo,
                             objetivos=list(OBJETIVOS), nivel="B2", onboarding=None, unidad=largo, libro="libro.pdf")
    (ctx.root / "libros").mkdir(exist_ok=True)   # строки «Библиотека» и «Учебник» в сводке - самой длинной формы
    (ctx.root / "libros/catalogo.json").write_text(json.dumps({"libros": [{"ruta": "libro.pdf", "titulo": largo}]}), encoding="utf-8")
    ids = list(curriculum.load(ctx.curriculum_path))
    assert len(ids) >= 10   # лесенка: 10 результатов
    for i, tid in enumerate(ids):
        d.state["temas"][tid] = {"estado": "practicando", "bases": ["probado"],
                                 "res": [{"t": t0, "r": "ok", "pl": i < 10}] * 5}
    for i in range(50):
        pid = f"p:pers{i}"
        d.state["personales"][pid] = {"es": ("x" * cfg.FIELD_MAX)[:-len(str(i))] + str(i), "ru": None,
                                      "nivel": "B2", "t": t0}
        d.state["temas"][pid] = {"estado": "practicando", "bases": ["clase"], "res": []}
    for i in range(n_palabras):
        vocab.add_or_merge(d.vocab, {"es": f"la cosa{i}", "ru": ["перевод"]}, t0, "clase 2026-12-11", None)
    d.errores += [{"t": t0, "sub": "uso", "tema": ids[i % len(ids)], "clase_id": None} for i in range(n_errores)]
    store.commit(ctx, d)


@pytest.fixture(autouse=True)
def sin_checks(monkeypatch):   # estado.checks зовет настоящий xcode-select: машина без CLT не роняет тесты
    from tutorlib import estado
    monkeypatch.setattr(estado, "checks", lambda ctx: [])


@pytest.fixture
def cur_sint():
    from tutorlib.curriculum import Tema
    rows = [("presente", "A1", "tiempo"), ("articulos", "A1", "gramatica"), ("ser_estar", "A1", "contraste"),
            ("indefinido", "A2", "tiempo"), ("ir_a", "A2", "gramatica"), ("imperativo", "B1", "gramatica"),
            ("subj_imperf", "B2", "tiempo")]
    return {i: Tema(id=i, es=i, ru=i, nivel=n, tipo=t, suma="x") for i, n, t in rows}
