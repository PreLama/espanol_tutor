# tests/contract/test_temas_json.py
import json, re, subprocess
import pytest
from tutorlib import curriculum
from tutorlib.curriculum import TIPOS
from tutorlib.temas import LEVELS
from conftest import REPO

PATH = REPO / "curriculum" / "temas.json"
ID_RE = re.compile(r"[a-z][a-z0-9_]*")

def problemas(cur: dict[str, curriculum.Tema]) -> list[str]:
    """По строке на нарушение: id не fullmatch ID_RE, tipo не из TIPOS, nivel не из LEVELS, пустые es/ru/suma, suma > 200,
    requiere на несуществующий id, цикл по requiere, deprecated без reemplazo или resolve(cur, id) не дает живую тему;
    цепочка reemplazo проходится своим обходом не дальше len(cur) шагов; resolve вызывается только после него."""
    out = []
    for tid, t in cur.items():
        if not ID_RE.fullmatch(tid) or t.id != tid:
            out.append(f"{tid}: плохой id")
        if t.tipo not in TIPOS:
            out.append(f"{tid}: tipo {t.tipo}")
        if t.nivel not in LEVELS:
            out.append(f"{tid}: nivel {t.nivel}")
        out.extend(f"{tid}: пустое {campo}" for campo in ("es", "ru", "suma") if not getattr(t, campo).strip())
        if len(t.suma) > 200:
            out.append(f"{tid}: suma длиннее 200")
        out += [f"{tid}: requiere {r} нет" for r in t.requiere if r not in cur]
        if t.deprecated:
            nxt, pasos = t.reemplazo, 0
            while nxt in cur and cur[nxt].deprecated and pasos < len(cur):
                nxt, pasos = cur[nxt].reemplazo, pasos + 1
            if nxt not in cur or cur[nxt].deprecated or curriculum.resolve(cur, tid) is None:
                out.append(f"{tid}: reemplazo не ведет к живой теме")
    color = dict.fromkeys(cur, 0)  # 0 белый, 1 серый, 2 черный

    def dfs(tid):
        color[tid] = 1
        for r in cur[tid].requiere:
            if r in cur and (color[r] == 1 or (color[r] == 0 and dfs(r))):
                return True
        color[tid] = 2
        return False

    if any(color[tid] == 0 and dfs(tid) for tid in cur):
        out.append("цикл по requiere")
    return out

def T(tid, **kw):
    return curriculum.Tema(**{"id": tid, "es": "x", "ru": "x", "alias": (), "nivel": "A1",
                              "tipo": "gramatica", "requiere": (), "suma": "x",
                              "ru_trampas": None, "deprecated": False, "reemplazo": None, **kw})

@pytest.mark.parametrize("cur", [
    {"a": T("a", requiere=("x",))}, {"a": T("a", requiere=("b",)), "b": T("b", requiere=("a",))},
    {"a": T("a", deprecated=True)}, {"a": T("a", deprecated=True, reemplazo="x")},
    {"p:a": T("p:a")}, {"a": T("a", tipo="verbo")}, {"a": T("a", nivel="C1")},
    {"a": T("a", suma="x" * 201)}, {"a": T("a", es=" ")},
    {"a": T("a", deprecated=True, reemplazo="b"), "b": T("b", deprecated=True, reemplazo="a")}])
def test_problemas_detecta(cur):
    assert problemas(cur)

def test_estructura():
    assert problemas(curriculum.load(PATH)) == []

def test_fuente_no_vacia():   # заметка об источнике живет в JSON, в Tema ее нет
    assert [r["id"] for r in json.loads(PATH.read_text(encoding="utf-8")) if not r.get("fuente", "").strip()] == []

def test_ids_unicos():  # на сыром JSON: словарь по id прячет повторы
    ids = []
    def hook(pairs):
        keys = [k for k, _ in pairs]
        assert len(keys) == len(set(keys)), f"повтор ключа: {keys}"
        ids.extend(v for k, v in pairs if k == "id")
        return dict(pairs)
    json.loads(PATH.read_text(encoding="utf-8"), object_pairs_hook=hook)
    assert len(ids) == len(set(ids))

def git(*a):
    try:
        return subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True)
    except FileNotFoundError:
        pytest.skip("git не найден")

def test_ids_de_releases_no_desaparecen(tmp_path):
    ref = next((r for r in ("refs/remotes/origin/stable", "refs/heads/stable")
                if git("rev-parse", "--verify", "--quiet", r).returncode == 0), None)
    if ref is None:
        pytest.skip("релизов еще нет: нет ветки stable")
    old = git("show", f"{ref}:curriculum/temas.json")
    if old.returncode != 0:
        pytest.skip("в stable еще нет curriculum/temas.json")
    (tmp_path / "old.json").write_text(old.stdout, encoding="utf-8")
    # каждый сдвиг stable проходил этот тест (9.4), поэтому вершины stable достаточно
    assert set(curriculum.load(tmp_path / "old.json")) <= set(curriculum.load(PATH))
RU_TRAMPAS_IND_IMP = ("русский вид глагола времени однозначно не определяет, выбор по маркерам: "
                      "siempre, mientras (imperfecto); de repente, ayer (indefinido)")
ANCLAS = dict.fromkeys("presente perfecto indefinido imperfecto pluscuamperfecto "
                       "futuro condicional imperativo subjuntivo_presente subjuntivo_imperfecto".split(), "tiempo")
ANCLAS |= dict.fromkeys("presente_irregular indefinido_irregular".split(), "gramatica")
ANCLAS |= dict.fromkeys("ser_estar por_para perfecto_indefinido indefinido_imperfecto".split(), "contraste")

def test_niveles_y_total():
    vivos = [t for t in curriculum.load(PATH).values() if not t.deprecated]
    assert {t.nivel for t in vivos} == set(LEVELS)
    assert 80 <= len(vivos) <= 200

def test_anclas():
    cur = curriculum.load(PATH)
    assert {tid: cur[tid].tipo for tid in ANCLAS} == ANCLAS
    assert {"subjuntivo_presente", "condicional"} <= set(cur["subjuntivo_imperfecto"].requiere)
    assert "indefinido" in cur["indefinido_irregular"].requiere
    assert "presente" in cur["presente_irregular"].requiere
    assert {"perfecto", "indefinido"} <= set(cur["perfecto_indefinido"].requiere)
    assert {"indefinido", "imperfecto"} <= set(cur["indefinido_imperfecto"].requiere)
    assert cur["indefinido_imperfecto"].ru_trampas == RU_TRAMPAS_IND_IMP

def test_lectura_por_nivel():   # решение владельца 2026-12-12: понимание текста идет в прогресс, тема на уровень
    cur = curriculum.load(PATH)
    assert {lv: cur[f"lectura_{lv.lower()}"].tipo for lv in LEVELS} == dict.fromkeys(LEVELS, "lectura")
    assert [cur[f"lectura_{lv.lower()}"].nivel for lv in LEVELS] == list(LEVELS)

def test_requiere_no_sube_de_nivel():                                            # M19
    cur = curriculum.load(PATH)
    assert [(t.id, r) for t in cur.values() for r in t.requiere if LEVELS.index(cur[r].nivel) > LEVELS.index(t.nivel)] == []

def test_nombres_y_alias_sin_colisiones():                                       # M19: один алиас - одна тема
    vistos = {}
    for t in curriculum.load(PATH).values():
        for n in {curriculum._fold(x) for x in (t.es, t.ru, *t.alias)}:
            assert vistos.setdefault(n, t.id) == t.id, (n, vistos[n], t.id)

@pytest.mark.parametrize("q,primero", [                                          # I8 и I16: запросы из аудита
    ("прошедшее время", "perfecto"), ("субхунтив", "subjuntivo_presente"), ("сослагательного наклонения", "subjuntivo_presente"),
    ("артиклей", "articulos"), ("условного наклонения", "condicional"), ("ser vs estar", "ser_estar"), ("hablé", "indefinido"),
    ("fui", "indefinido_irregular"), ("estoy comiendo", "estar_gerundio"), ("me gustaría", "condicional"), ("espero que", "deseos"),
    ("no hables", "subjuntivo_presente"), ("прямое дополнение", "pronombres_od"), ("императив", "imperativo"),
    ("когда ser когда estar", "ser_estar"), ("местоимения lo la", "pronombres_od"), ("desde hace", "desde_hace"),
    ("ninguno", "indefinidos"), ("знать", "saber_conocer"), ("погода", "tiempo_atmosferico"), ("bastante", "cuantificadores"),
    ("voz pasiva", "pasiva_ser"), ("se venden", "pasiva"), ("debes", "deber"), ("lo que", "relativos_el_que"), ("verbos de cambio", "verbos_cambio"), ("subjunctive", "subjuntivo_presente"),
    ("¿por qué?", "porque"), ("Ser, estar", "ser_estar"), ("ir_a_infinitivo", "ir_a_infinitivo"), ("indefinido", "indefinido"),
    ("ya", "ya_todavia"), ("-mente", "adverbios_mente"), ("hora", "hora_fecha"), ("lunes", "hora_fecha"), ("nunca", "negacion"),
    ("nadie", "negacion"), ("отрицание", "negacion"), ("предлоги", "preposiciones"), ("a personal", "a_personal"),
    ("sino", "pero_sino"), ("todavía", "ya_todavia"), ("participio", "participio"), ("ударение", "acentuacion"),
    ("орфография", "acentuacion")])
def test_buscar_encuentra(q, primero):
    assert curriculum.buscar(curriculum.load(PATH), {}, q, 5)[0] == primero

def test_buscar_sin_ruido_de_subcadenas():
    cur = curriculum.load(PATH)
    assert curriculum.buscar(cur, {}, "ya", 5) == ["ya_todavia"] and curriculum.buscar(cur, {}, "zzzz", 5) == []
    for q in ("expresiones con echar", "en el mercado"):                        # служебные слова - не совпадение
        assert curriculum.buscar(cur, {}, q, 5) == [], q
