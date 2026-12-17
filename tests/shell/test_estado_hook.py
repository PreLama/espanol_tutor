import dataclasses, json, pytest, fsrs, shutil, subprocess, sys
from conftest import REPO, src
from datetime import datetime, timedelta, timezone
from tutorlib import curriculum, estado, store, temas
from fakes import sembrar, shell_env

RULES = "ПРАВИЛА-ТЕСТ\n" + "п" * 5000          # синтетические правила: тест не зависит от настоящего rules/tutor.md
REF = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)
def repaso(dias):  # слово в расписании FSRS со сроком REF + dias
    return fsrs.Card(card_id=1, state=fsrs.State.Review, stability=3.0, difficulty=5.0,
                     due=REF + timedelta(days=dias), last_review=REF + timedelta(days=dias - 3)).to_dict()
def hook(ctx, stdin): return json.loads(estado.hook(ctx, stdin))
@pytest.fixture
def plug(tmp_path):  # папка плагина с rules/tutor.md; справочник рядом, чтобы tutor.py в отдельном процессе его нашел
    p = tmp_path / "plug"
    (p / "rules").mkdir(parents=True)
    (p / "rules/tutor.md").write_text(RULES, encoding="utf-8")
    (p / "curriculum").mkdir()
    shutil.copy(REPO / "tests/fixtures/temas_min.json", p / "curriculum/temas.json")
    return p
@pytest.fixture(autouse=True)
def base(ctx):
    ctx.cfg = dataclasses.replace(ctx.cfg, APERTURA_CANAL="ambos", APERTURA_SOURCES=("startup",))

def test_apertura_como_en_el_diseno(ctx):
    t = next(x for x in curriculum.load(ctx.curriculum_path).values() if not x.deprecated)
    sembrar(ctx, [{"es": f"la cosa{i}", "fsrs": repaso(-1)} for i in range(7)], onboarding="listo", nivel="A2")
    store.write_cycle(ctx, lambda d: d.errores.extend(
        [{"t": "2026-12-10T10:00:00Z", "sub": "uso", "tema": t.id, "clase_id": None}] * 2))
    assert estado.apertura(ctx, store.load(ctx), None) == f"Можно повторить 7 карточек в панели и {t.es} из прошлого раза."
@pytest.mark.parametrize("palabras, perfil, anki_n, esperado", [
    ([{"es": "el tren", "fsrs": repaso(-1)}], {}, None, "Можно повторить 1 карточку в панели."),
    ([{"es": "el tren", "fsrs": repaso(-1)}], {"nombre": "Ana"}, None, "Можно повторить 1 карточку в панели; можно продолжить знакомство."),
    ([], {"vocab_modo": "anki"}, 3, "Можно повторить 3 слова в Anki."),
    ([], {"vocab_modo": "anki"}, 40, "Можно повторить 10 слов в Anki."),
    (["la mesa"], {"vocab_modo": "anki"}, None, "Есть слова для Anki: открой Anki и скажи «повторим слова»."),
    ([], {"nombre": "Ana"}, None, "Можно продолжить знакомство."),
    ([{"es": "el tren", "fsrs": repaso(3)}], {"onboarding": "listo"}, None, None)])
def test_apertura_casos(ctx, palabras, perfil, anki_n, esperado):
    sembrar(ctx, palabras, **perfil)
    assert estado.apertura(ctx, store.load(ctx), anki_n) == esperado
def test_apertura_luego(ctx, monkeypatch):
    t = next(x for x in curriculum.load(ctx.curriculum_path).values() if not x.deprecated)
    monkeypatch.setattr(temas, "luego_listos", lambda state, cur, nivel: [t.id])
    sembrar(ctx, onboarding="listo", nivel="A2")
    assert estado.apertura(ctx, store.load(ctx), None) == f"Уже по силам {t.es} из «на потом»."
def test_apertura_tema_del_ultimo_dia(ctx):
    a, b = [x for x in curriculum.load(ctx.curriculum_path).values() if not x.deprecated][:2]
    sembrar(ctx, onboarding="listo", nivel="A2")
    e = lambda t, x: {"t": t, "sub": "uso", "tema": x.id, "clase_id": None}
    store.write_cycle(ctx, lambda d: d.errores.extend([e("2026-11-20T10:00:00Z", a)] * 5   # вне окна ERRORS_DAYS
        + [e("2026-12-08T10:00:00Z", a)] * 2 + [e("2026-12-09T09:00:00Z", a), e("2026-12-09T10:00:00Z", b)]))
    # последний день с ошибками - 9 декабря: a и b по одной записи, при равенстве - более поздняя тема b
    assert estado.apertura(ctx, store.load(ctx), None) == f"Можно повторить {b.es} из прошлого раза."
def test_hook_aviso_obligatorio_y_oferta_condicional(ctx, plug, monkeypatch):   # сбой - дословно и первым, предложение - к месту
    sembrar(ctx, [{"es": "el tren", "fsrs": repaso(-1)}], onboarding="listo")
    ctx.plugin = plug
    monkeypatch.setattr(estado, "checks", lambda ctx: ["проблема X."])
    o = hook(ctx, src("startup"))
    orden = estado.ORDEN.format("Проблема X.") + estado.ORDEN_OFERTA.format("Можно повторить 1 карточку в панели.")
    assert o["hookSpecificOutput"]["additionalContext"].endswith(orden) and estado.apertura_chat(ctx).endswith(orden)
    assert o["systemMessage"] == "Проблема X. Можно повторить 1 карточку в панели."
def test_apertura_sin_temas_sobre_nivel(ctx):   # ошибки лесенки выше уровня не идут в строку открытия
    cur = curriculum.load(ctx.curriculum_path)
    a2, b1 = cur["indefinido"], cur["subj_presente"]
    sembrar(ctx, onboarding="listo", nivel="A2")
    e = lambda t, x: {"t": t, "sub": "uso", "tema": x.id, "clase_id": None}
    store.write_cycle(ctx, lambda d: d.errores.extend([e("2026-12-08T10:00:00Z", a2), e("2026-12-09T10:00:00Z", b1)]))
    # 9 декабря только тема B1 - она пропускается, берется последний день с темой по уровню
    assert estado.apertura(ctx, store.load(ctx), None) == f"Можно повторить {a2.es} из прошлого раза."
    store.write_cycle(ctx, lambda d: d.errores.__setitem__(slice(None), [e("2026-12-09T10:00:00Z", b1)]))
    assert estado.apertura(ctx, store.load(ctx), None) is None
def test_pausa_14_dias(ctx, plug):
    sembrar(ctx, [{"es": f"la cosa{i}", "fsrs": repaso(-14 if i < 40 else 5)} for i in range(45)], onboarding="listo")
    ctx.plugin = plug
    o = hook(ctx, src("startup"))
    assert o["systemMessage"] == "Можно повторить 10 карточек в панели."
    texto = json.dumps(o, ensure_ascii=False)
    assert "40 слов" not in texto and not any(w in texto for w in ("просроч", "долг", "пропуст", "осталось"))
def test_hook_formato_y_fuente(ctx, plug):
    sembrar(ctx, [{"es": f"la cosa{i}", "fsrs": repaso(-1)} for i in range(7)], onboarding="listo")
    ctx.plugin = plug
    o = hook(ctx, src("startup"))
    texto = o["hookSpecificOutput"]["additionalContext"]
    assert o["hookSpecificOutput"]["hookEventName"] == "SessionStart" and texto.startswith(RULES)
    assert "Слова: 7" in texto and "la cosa" not in texto           # слов и переводов в контексте нет
    assert o["systemMessage"] == "Можно повторить 7 карточек в панели."
    assert texto.endswith(estado.ORDEN_OFERTA.format("Можно повторить 7 карточек в панели.")) and "дословно" not in texto
    for stdin in (src("compact"), src("resume"), src("clear"), "", "не json"):
        o = hook(ctx, stdin)
        assert "systemMessage" not in o and "Можно повторить" not in o["hookSpecificOutput"]["additionalContext"]
def test_hook_resume_por_constante(ctx, plug):
    sembrar(ctx, [{"es": "el tren", "fsrs": repaso(-1)}], onboarding="listo")
    ctx.plugin, ctx.cfg = plug, dataclasses.replace(ctx.cfg, APERTURA_SOURCES=("startup", "resume"))
    assert hook(ctx, src("resume"))["systemMessage"] == "Можно повторить 1 карточку в панели."
@pytest.mark.parametrize("canal, en_sm, en_ctx", [("ambos", True, True), ("system", True, False), ("contexto", False, True)])
def test_hook_canal(ctx, plug, canal, en_sm, en_ctx):
    sembrar(ctx, [{"es": "el tren", "fsrs": repaso(-1)}], onboarding="listo")
    ctx.plugin, ctx.cfg = plug, dataclasses.replace(ctx.cfg, APERTURA_CANAL=canal)
    o = hook(ctx, src("startup"))
    assert ("systemMessage" in o, "Можно повторить 1 карточку в панели." in o["hookSpecificOutput"]["additionalContext"]) == (en_sm, en_ctx)
def test_hook_anki(ctx, plug, fake_anki):
    sembrar(ctx, ["la mesa"], vocab_modo="anki", anki_perfil="Usuario 1", onboarding="listo")
    fake_anki.tarjetas = [{"id": i, "mazo": "Espanol", "due": True, "suspended": False, "buried": False} for i in range(3)]
    ctx.plugin = plug
    ctx_c = hook(ctx, src("compact"))["hookSpecificOutput"]["additionalContext"]
    assert fake_anki.calls == [] and "Слова: 1, расписание ведет Anki" in ctx_c   # опрос только при startup
    assert hook(ctx, src("startup"))["systemMessage"] == "Можно повторить 3 слова в Anki."
    assert fake_anki.calls and all(0 < t <= ctx.cfg.ANKI_HOOK_TIMEOUT_S for _, t in fake_anki.calls)   # весь опрос в пределах бюджета
    fake_anki.modo = "timeout"                                       # опрос не ответил: без числа слов
    o = hook(ctx, src("startup"))
    assert o["systemMessage"] == "Есть слова для Anki: открой Anki и скажи «повторим слова»."
    assert "Можно повторить" not in o["hookSpecificOutput"]["additionalContext"]
    fake_anki.modo = "perfil_ajeno"                                  # чужой профиль - своя строка с кодом
    assert hook(ctx, src("startup"))["systemMessage"] == ("В Anki открыт другой профиль: переключи его на Usuario 1 "
                                                          "или скажи мне «смени профиль Anki» (код A5).")
def test_hook_no_escribe(ctx, plug, run, tdir):
    sembrar(ctx, [{"es": "el tren", "fsrs": repaso(-1)}], onboarding="listo")
    ctx.plugin = plug
    antes = {p: p.read_bytes() for p in tdir.rglob("*") if p.is_file()}
    code, out = run("estado", "--hook", stdin=src("startup"))
    assert code == 0 and json.loads(out)["systemMessage"] == "Можно повторить 1 карточку в панели."
    assert {p: p.read_bytes() for p in tdir.rglob("*") if p.is_file()} == antes   # нет lock и log.txt
def test_hook_sin_datos(ctx, plug, run, tdir):
    ctx.plugin = plug
    code, out = run("estado", "--hook", stdin=src("startup"))
    texto = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert code == 0 and texto.startswith(RULES) and "Знакомство не начато" in texto
    assert list((tdir / ".tutor").iterdir()) == []
@pytest.mark.parametrize("archivo, contenido, linea", [
    ("vocab.json", '{"palabras": [], "repasos": [], "next_id": 1}', "(код 11)"),
    ("state.json", '{"schema_version": "3.0"}', "Репетитор обновился. Закрой эту сессию и открой новую (код 12)")])
def test_hook_datos_ilegibles(ctx, plug, run, tdir, archivo, contenido, linea):
    (tdir / ".tutor" / archivo).write_text(contenido)
    ctx.plugin = plug
    for s, con_sm in (("compact", False), ("startup", True)):
        code, out = run("estado", "--hook", stdin=src(s))
        o = json.loads(out)
        texto = o["hookSpecificOutput"]["additionalContext"]
        assert code == 0 and texto.startswith(RULES) and linea in texto and ("systemMessage" in o) == con_sm
    assert [p.name for p in (tdir / ".tutor").iterdir()] == [archivo]
def test_hook_carpeta_grande(ctx, plug, tmp_path):
    temas_ = [{"id": f"t{i}", "es": f"Tema {i}", "ru": f"Тема {i}", "nivel": "A1A2B1B2"[2 * (i % 4):2 * (i % 4) + 2],
               "tipo": "tiempo" if i % 3 == 0 else "gramatica", "suma": "x", "fuente": "test"} for i in range(120)]
    (tmp_path / "temas.json").write_text(json.dumps(temas_, ensure_ascii=False), encoding="utf-8")
    ctx.curriculum_path = tmp_path / "temas.json"
    sembrar(ctx, [{"es": f"la cosa{i}", "fsrs": repaso(-1), "ru": ["СЕКРЕТ"], "ejemplos": ["СЕКРЕТ ___"]} for i in range(500)],
            nombre="Ana")
    def mutate(d):
        res = lambda: [{"t": "2026-12-10T10:00:00Z", "r": "ok", "pl": False}] * 3
        for i in range(300):
            d.state["personales"][f"p:pers{i}"] = {"es": f"pers{i}", "ru": None, "nivel": "A1", "t": "2026-12-10T10:00:00Z"}
            d.state["temas"][f"p:pers{i}"] = {"estado": "practicando", "bases": ["clase"], "res": res()}
        for t in temas_:
            d.state["temas"][t["id"]] = {"estado": "visto", "bases": ["probado"],
                                         "res": [{"t": "2026-12-10T09:00:00Z", "r": "ok", "pl": True}]}
        d.errores += [{"t": "2026-12-10T10:00:00Z", "sub": "uso", "tema": f"t{i % 120}", "clase_id": None} for i in range(1000)]
    store.write_cycle(ctx, mutate)
    ctx.plugin = plug
    texto = hook(ctx, src("startup"))["hookSpecificOutput"]["additionalContext"]
    assert len(texto) - len(RULES) <= 1500 and len(texto) < ctx.cfg.CONTEXT_MAX
    assert "СЕКРЕТ" not in texto and "Знакомство не закончено" in texto and "лесенка: " in texto
def test_estado_hook_con_locale_c(ctx, plug, tdir):
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(nombre="Анастасия"))   # синтетическое имя кириллицей
    shutil.copytree(REPO / "scripts", plug / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
    env = {k: v for k, v in shell_env(plug.parent).items() if k != "LANG"} | {"LC_ALL": "C", "TUTOR_DIR": str(tdir)}
    p = subprocess.run([sys.executable, str(plug / "scripts/tutor.py"), "estado", "--hook"], input=src("startup").encode(),
                       env=env, cwd=tdir, capture_output=True)
    texto = json.loads(p.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
    assert p.returncode == 0 and p.stderr == b"" and texto.startswith(RULES) and "Знакомство не закончено" in texto

def test_hook_sbor_falla_degrada_y_loguea(ctx, plug, monkeypatch):
    sembrar(ctx, onboarding="listo")
    ctx.plugin = plug
    monkeypatch.setattr(estado, "compacto", lambda *a, **kw: {}["СЕКРЕТ"])
    o = hook(ctx, src("startup"))
    assert o["hookSpecificOutput"]["additionalContext"] == RULES + "\n\nСостояние ученика недоступно (код 13)"
    assert "systemMessage" not in o
    log = (ctx.tdir / "log.txt").read_text(encoding="utf-8")
    assert " estado 13 KeyError " in log and "СЕКРЕТ" not in log
def test_hook_recorta_lineas_enteras_y_deja_el_empezar(ctx, plug):
    ctx.plugin = plug
    ctx.cfg = dataclasses.replace(ctx.cfg, CONTEXT_MAX=len(RULES) + 10)   # места нет вовсе
    texto = hook(ctx, src("compact"))["hookSpecificOutput"]["additionalContext"]
    assert texto.endswith("Состояние ученика:\nЗнакомство не начато: на первую же реплику ученика, какой бы она ни была, запусти скилл espanol:empezar")
    sembrar(ctx, [{"es": "el tren", "fsrs": repaso(-1)}], nombre="Ana")
    completo = estado.compacto(ctx, store.load(ctx)).split("\n")
    for cupo in (0, 150, 200):
        ctx.cfg = dataclasses.replace(ctx.cfg, CONTEXT_MAX=len(RULES) + 2 + cupo)
        lineas = hook(ctx, src("compact"))["hookSpecificOutput"]["additionalContext"][len(RULES) + 2:].split("\n")
        assert lineas == completo[:len(lineas)] and lineas[1].startswith("Знакомство не закончено") and len(lineas) < len(completo)
def test_hook_canal_invalido_como_contexto(ctx, plug):
    sembrar(ctx, [{"es": "el tren", "fsrs": repaso(-1)}], onboarding="listo")
    ctx.plugin, ctx.cfg = plug, dataclasses.replace(ctx.cfg, APERTURA_CANAL="ambs")
    o = hook(ctx, src("startup"))
    assert "systemMessage" not in o and "Можно повторить 1 карточку в панели." in o["hookSpecificOutput"]["additionalContext"]
def test_hook_una_vez_checks_y_curriculum(ctx, plug, monkeypatch):
    sembrar(ctx, [{"es": "el tren", "fsrs": repaso(-1)}], onboarding="listo")
    ctx.plugin = plug
    n = {"checks": 0, "cur": 0}
    carga = curriculum.load
    def checks(ctx): n["checks"] += 1; return []
    def load(path): n["cur"] += 1; return carga(path)
    monkeypatch.setattr(estado, "checks", checks)
    monkeypatch.setattr(curriculum, "load", load)
    hook(ctx, src("startup"))
    assert n == {"checks": 1, "cur": 1}
def test_hook_resume_no_rompe_tarea(ctx, plug, monkeypatch):   # приложение поднимает чат с resume посреди лесенки
    sembrar(ctx, [{"es": "el tren", "fsrs": repaso(-1)}], onboarding="listo")
    ctx.plugin, ctx.cfg = plug, dataclasses.replace(ctx.cfg, APERTURA_SOURCES=("startup", "resume"))
    monkeypatch.setattr(estado, "checks", lambda ctx: ["проблема X."])
    texto = hook(ctx, src("resume"))["hookSpecificOutput"]["additionalContext"]
    assert "ждет ответа ученика" in texto and "скажи дословно: «Проблема X.»" in texto
    assert "Чат продолжен" not in hook(ctx, src("startup"))["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("n, palabra", [(1, "карточку"), (3, "карточки"), (5, "карточек"), (11, "карточек"),
                                        (12, "карточек"), (21, "карточку"), (22, "карточки"), (114, "карточек")])
def test_tarjeta_plural(n, palabra):
    assert estado._tarjeta(n) == palabra
