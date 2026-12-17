import json
import re
from tutorlib import anki, estado, lexico, render, store
from fakes import sembrar

A = {"vocab_modo": "anki", "anki_perfil": "Usuario 1"}
def ps(ctx): return {p["es"]: p for p in store.load(ctx).vocab["palabras"]}


def test_listas():
    assert len(lexico.CAMPOS) == 21 and lexico.nombre(1) == "01 Individuo, dimensión física"
    assert lexico.mazo("Espanol", {"campo": 14}) == "Espanol::14 Viajes, alojamiento y transporte"
    assert lexico.mazo("Espanol", {}) == "Espanol" and lexico.mazo("Espanol", {"campo": 99}) == "Espanol"
    assert lexico.problemas({"campo": 4, "tags": ["sustantivo", "nivel_a1", "irregular"]}, "p") == []
    assert lexico.problemas({}, "p") == []                                       # без разметки слово принимается
    assert len(lexico.problemas({"campo": 22, "tags": ["Verbo", "verbo", "adjetivo"]}, "p")) == 3
    assert lexico.problemas({"campo": True}, "p")                                # bool - не номер темы
    assert all(lexico.problemas({"campo": c}, "p") for c in (4.0, [1], {}, "4"))  # только настоящий int, без TypeError
    assert lexico.mazo("Espanol", {"campo": 4.0}) == "Espanol" and lexico.sin_marcar({"campo": [1], "tags": []})
    assert lexico.sin_marcar({"campo": 4, "tags": ["sustantivo"]}) and not lexico.sin_marcar(
        {"campo": 4, "tags": ["sustantivo", "nivel_a1"]})


def test_clase_tema_y_tags(ctx, run):
    sembrar(ctx, [])
    w = {"es": "el billete", "ru": ["билет"], "campo": 14, "tags": ["sustantivo", "nivel_a1"]}
    assert run("clase", "--json", json.dumps({"palabras": [w]}))[0] == 0
    assert (ps(ctx)["el billete"]["campo"], ps(ctx)["el billete"]["tags"]) == (14, ["sustantivo", "nivel_a1"])
    code, out = run("clase", "--json", json.dumps({"palabras": [dict(w, campo=0, tags=["verb"])]}))
    assert code == 10 and "campo" in out and "tags" in out
    # новый уровень заменяет старый, трудность добавляется
    assert run("clase", "--json", json.dumps({"palabras": [dict(w, tags=["nivel_a2", "falso_amigo"])]}))[0] == 0
    assert ps(ctx)["el billete"]["tags"] == ["sustantivo", "nivel_a2", "falso_amigo"]


def test_cola_de_marcado(ctx, run):
    ids = sembrar(ctx, ["el uno", "el dos"])
    assert "Слов без темы: 2" in estado.compacto(ctx, store.load(ctx))
    code, out = run("vocab", "sin_marcar")
    assert code == 0 and out.startswith(f"{ids[0]} | el uno") and "vocab marcar" in out
    code, out = run("vocab", "marcar", "--json", json.dumps([{"id": ids[0], "campo": 4, "tags": ["sustantivo"]}]))
    assert code == 10 and "часть речи и уровень" in out and lexico.sin_marcar(ps(ctx)["el uno"])
    m = [{"id": i, "campo": 21, "tags": ["sustantivo", "nivel_a1"]} for i in ids]
    code, out = run("vocab", "marcar", "--json", json.dumps(m))
    assert code == 0 and out.startswith("размечено слов: 2")
    assert "Слов без темы" not in estado.compacto(ctx, store.load(ctx)) and "все слова размечены" in run("vocab", "sin_marcar")[1]
    assert "Nociones generales" in run("vocab", "campos")[1]


def test_anki_subcolumna_tags_y_lapsos(ctx, fake_anki, run):
    n_viejo = fake_anki.add_nota({"es": "el viejo"})                              # отправлено до разметки, в общей колоде
    fake_anki.notas[n_viejo]["tags"] = ["tutor", "nivel_b2"]
    ajeno = fake_anki.add_nota({"es": "el ajeno"}, mazo="Otra")                   # ученик сам унес в свою колоду
    sembrar(ctx, [{"es": "el viejo", "anki_id": n_viejo, "campo": 10, "tags": ["sustantivo", "nivel_a1"]},
                  {"es": "el ajeno", "anki_id": ajeno, "campo": 10, "tags": ["sustantivo", "nivel_a1"]},
                  {"es": "el nuevo", "campo": 5, "tags": ["sustantivo", "nivel_a2", "irregular"]}], **A)
    next(c for c in fake_anki.tarjetas if c["nota"] == n_viejo)["lapses"] = 4
    out = anki.send_pending(ctx)
    assert out == ["в Anki отправлено слов: 1", "в Anki карточек перенесено в подколоды по темам: 1"]
    nuevo = fake_anki.notas[ps(ctx)["el nuevo"]["anki_id"]]
    assert nuevo["mazo"] == "Espanol::05 Alimentación" and nuevo["tags"] == ["tutor", "sustantivo", "nivel_a2", "irregular"]
    assert fake_anki.notas[n_viejo]["mazo"] == "Espanol::10 Vivienda" and fake_anki.notas[ajeno]["mazo"] == "Otra"
    assert sorted(fake_anki.notas[n_viejo]["tags"]) == ["nivel_a1", "sustantivo", "tutor"]   # чужой уровень снят
    assert ps(ctx)["el viejo"]["anki_lapsos"] == 4 and [w["es"] for w in lexico.dificiles(store.load(ctx))] == ["el viejo"]
    assert "el viejo" in estado.plain(ctx, store.load(ctx))
    n = len(fake_anki.calls)
    assert run("anki", "actualizar")[1].strip() == "данные из Anki обновлены"      # повтор ничего не двигает
    assert not {"changeDeck", "addTags", "removeTags", "addNote"} & set(fake_anki.acciones()[n:])
    html = render.dashboard_html(ctx, store.load(ctx), __import__("tutorlib.curriculum").curriculum.load(ctx.curriculum_path))
    assert 'id="f-campo"' in html and 'id="f-dificil"' in html and re.search(r'data-tags="[^"]*irregular', html)   # теги - для поиска
    assert 'data-dificil="1"><div><div class="es wd" lang="es">el viejo</div><div class="cap mk">' in html


def test_anki_cerrado_no_rompe_marcar(ctx, fake_anki, run):
    ids = sembrar(ctx, [{"es": "el uno", "anki_id": 5}], **A)
    fake_anki.modo = "cerrado"
    code, out = run("vocab", "marcar", "--json", json.dumps([{"id": ids[0], "campo": 4, "tags": ["sustantivo", "nivel_a1"]}]))
    assert code == 0 and "размечено слов: 1" in out and ps(ctx)["el uno"]["campo"] == 4


def test_anki_campos_siguen_al_diccionario(ctx, fake_anki, run):
    sembrar(ctx, [], **A)
    w = {"es": "la cita", "ru": ["встреча"], "campo": 13, "tags": ["sustantivo", "nivel_a2"]}
    assert run("clase", "--json", json.dumps({"palabras": [w]}))[0] == 0
    nid = ps(ctx)["la cita"]["anki_id"]
    assert fake_anki.notas[nid]["fields"]["ru"] == "встреча" and ps(ctx)["la cita"]["anki_huella"]
    assert run("clase", "--json", json.dumps({"palabras": [dict(w, ru=["запись"])]}))[0] == 0   # слияние: новый перевод
    assert fake_anki.notas[nid]["fields"]["ru"] == "встреча, запись"
    fake_anki.notas[nid]["fields"]["ru"] = "моя правка"                          # ученик поправил карточку в Anki
    n = len(fake_anki.calls)
    assert run("anki", "actualizar")[0] == 0
    assert fake_anki.notas[nid]["fields"]["ru"] == "моя правка" and "updateNoteFields" not in fake_anki.acciones()[n:]


def test_dificiles_umbral_configurable(ctx):   # anki: порог провалов; свои карточки: неожиданные провалы
    sembrar(ctx, ["el uno", "el dos"], **A)
    store.write_cycle(ctx, lambda d: d.vocab["palabras"][0].update(anki_lapsos=2))
    d = store.load(ctx)
    assert lexico.dificiles(d) == [] and [p["es"] for p in lexico.dificiles(d, ctx.cfg.LAPSOS_DIFICIL - 1)] == ["el uno"]
    d.state["perfil"]["vocab_modo"] = "builtin"
    d.vocab["repasos"] = [{"t": "2026-12-01T10:00:00Z", "palabra": 1, "r": r} for r in ("fallo", "ok", "fallo", "fallo", "fallo")]
    d.vocab["repasos"] += [{"t": "2026-12-01T10:00:00Z", "palabra": 2, "r": r} for r in ("ok", "ok", "fallo", "ok")]
    assert [p["es"] for p in lexico.dificiles(d)] == ["el uno"]   # старые строки без rr - по 0,9; первая оценка не в счет
