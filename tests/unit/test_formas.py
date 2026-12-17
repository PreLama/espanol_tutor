"""Формы глаголов: запись через clase, повтор в чате, отправка в Anki (разбор 2026-12-14)."""
import json

import pytest

from conftest import SIN_LOG, arbol
from fakes import sembrar
from tutorlib import anki, lexico, memoria, store

TUV = {"inf": "tener", "tiempo": "indefinido", "persona": "ellos", "forma": "tuvieron",
       "frase": "Ayer mis padres no ___ tiempo de cenar.", "nota": "tuv- как estuv-"}
HECHO = {"inf": "hacer", "tiempo": "participio", "forma": "hecho", "frase": "¿Ya has ___ los deberes?"}
A = {"vocab_modo": "anki", "anki_perfil": "Usuario 1"}


def clase(run, *formas, **extra):
    return run("clase", "--json", json.dumps({"formas": list(formas), **extra}, ensure_ascii=False))


def formas(ctx):
    return [p for p in store.load(ctx).vocab["palabras"] if p.get("forma")]


def test_clase_registra_formas(run, ctx, tdir):
    code, out = clase(run, TUV, HECHO)
    assert code == 0 and out.splitlines()[0] == "урок записан: формы 2 (новых 2)"
    t, h = formas(ctx)
    assert (t["es"], t["ru"], t["ejemplos"], t["fsrs"], t["fsrs_prod"], t["prod_abierta"], t["tags"]) == (
        "tuvieron", ["tener - indefinido (прош. законч.), ellos"], [TUV["frase"]], None, None, True, ["verbo"])
    assert t["forma"] == {"inf": "tener", "tiempo": "indefinido", "persona": "ellos", "nota": "tuv- как estuv-"}
    assert h["ru"] == ["hacer - participio (причастие)"] and "persona" not in h["forma"]
    md = next((tdir / "clases").iterdir()).read_text()
    assert "Формы: tuvieron - tener - indefinido (прош. законч.), ellos; hecho - hacer - participio (причастие)" in md
    assert not any(lexico.sin_marcar(p) for p in formas(ctx))   # формы не просятся в разметку


def test_misma_forma_suma_frase_y_corrige(run, ctx):
    clase(run, TUV)
    code, out = clase(run, dict(TUV, frase="Mis tíos no ___ suerte.", persona="Ellos"))
    assert code == 0 and "формы 1 (новых 0)" in out
    [t] = formas(ctx)
    assert t["ejemplos"] == [TUV["frase"], "Mis tíos no ___ suerte."]


def test_homonimos_y_alias(run, ctx):   # di: decir, imperativo и dar, indefinido - две карточки
    assert clase(run, {"inf": "decir", "tiempo": "imperativo", "persona": "tu", "forma": "di", "frase": "¡___ la verdad!"},
                 {"inf": "dar", "tiempo": "indefinido", "persona": "yo", "forma": "di", "frase": "Ayer le ___ un regalo."})[0] == 0
    assert [p["ru"][0] for p in formas(ctx)] == ["decir - imperativo (повел.), tú", "dar - indefinido (прош. законч.), yo"]


@pytest.mark.parametrize("cambio,linea", [
    ({"tiempo": "pasado"}, "- formas[0].tiempo: допустимо presente"),
    ({"persona": "vos"}, "- formas[0].persona: допустимо yo"),
    ({"frase": "Ayer no tuvieron tiempo."}, "- formas[0].frase: нужна фраза с одним ___"),
    ({"extra": 1}, "- formas[0].extra: неизвестное поле"),
    ({"forma": ""}, "- formas[0].forma: пусто")])
def test_validacion(run, tdir, cambio, linea):
    antes = arbol(tdir, SIN_LOG)
    code, out = clase(run, dict(TUV, **cambio))
    assert code == 10 and linea in out and arbol(tdir, SIN_LOG) == antes


def test_validacion_participio_sin_persona_y_limites(run, ctx, cfg):
    assert "- formas[0].persona: у participio лица нет" in clase(run, dict(HECHO, persona="yo"))[1]
    assert "- formas[1]: та же форма указана дважды" in clase(run, TUV, dict(TUV, frase="Otra ___ vez."))[1]
    muchas = [dict(TUV, persona=p) for p in ("yo", "tú", "él", "nosotros", "vosotros", "ellos", "usted")]
    assert f"- formas: не больше {cfg.FORMAS_CLASE_MAX} за урок" in clase(run, *muchas)[1]
    assert formas(ctx) == []


def test_due_formas_primero_con_cuota_y_sin_giro(run, ctx, cfg, poner_palabras):
    poner_palabras({"es": "el billete", "ru": ["билет"]})
    clase(run, *[dict(TUV, persona=p, forma=f"f{p}") for p in ("yo", "tú", "él", "nosotros", "vosotros", "ellos")])
    lineas = run("vocab", "due")[1].splitlines()
    assert [ln.split(" | ")[1] for ln in lineas] == ["ФОРМА"] * cfg.NEW_FORMAS_PER_DAY + ["ES→RU"]
    pid, _, pregunta, respuesta, ejemplo = lineas[0].split(" | ")
    assert (pregunta, ejemplo) == ("tener - indefinido (прош. законч.), ellos", TUV["frase"])
    assert run("vocab", "review", pid, "ok")[0] == 0
    p = next(x for x in formas(ctx) if x["id"] == int(pid))
    assert p["fsrs"] is None and p["fsrs_prod"]   # у формы только карточка воспроизведения
    for ln in lineas[1:cfg.NEW_FORMAS_PER_DAY]:
        run("vocab", "review", ln.split(" | ")[0], "ok")
    assert [ln.split(" | ")[1] for ln in run("vocab", "due")[1].splitlines()] == ["ES→RU"]   # квота форм на сегодня исчерпана


def test_quitar_forma(run, ctx):
    clase(run, TUV)
    code, out = run("vocab", "quitar", "tuvieron")
    assert (code, out.strip()) == (0, "удалено: tuvieron") and formas(ctx) == []


def test_quitar_homonimo_por_infinitivo(run, ctx):
    clase(run, {"inf": "decir", "tiempo": "imperativo", "persona": "tú", "forma": "di", "frase": "¡___ la verdad!"},
          {"inf": "dar", "tiempo": "indefinido", "persona": "yo", "forma": "di", "frase": "Ayer le ___ un regalo."})
    code, out = run("vocab", "quitar", "di")
    assert code == 11 and "di (decir - imperativo (повел.), tú)" in out and "укажи одну так: di decir, di dar" in out
    assert run("vocab", "quitar", "di", "dar")[0] == 0
    assert [p["forma"]["inf"] for p in formas(ctx)] == ["decir"]


def test_quitar_homonimo_mismo_infinitivo(run, ctx):   # veía: ver, imperfecto, yo и él
    clase(run, *[dict(TUV, inf="ver", tiempo="imperfecto", persona=p, forma="veía", frase=f"De niño {p} ___ dibujos.")
                 for p in ("yo", "él")],
          dict(TUV, inf="ir", tiempo="presente", persona="él", forma="va", frase="Ana ___ al cine."),
          dict(TUV, inf="ir", tiempo="presente", persona="usted", forma="va", frase="¿Usted ___ al cine?"))
    code, out = run("vocab", "quitar", "veía", "ver")
    assert code == 11 and "укажи одну так: veía ver yo, veía ver él" in out
    assert run("vocab", "quitar", "veía", "ver", "él")[0] == 0
    assert "va ir él, va ir usted" in run("vocab", "quitar", "va")[1]
    assert run("vocab", "quitar", "va", "ir", "presente", "usted")[0] == 0
    assert [p["forma"]["persona"] for p in formas(ctx)] == ["yo", "él"]


def test_persona_nfd_y_cola_de_formas(run, ctx, cfg):
    assert clase(run, dict(TUV, persona="tu\u0301"))[0] == 0 and formas(ctx)[0]["forma"]["persona"] == "tú"
    clase(run, *[dict(TUV, persona=p, forma=f"x{p}") for p in ("yo", "él", "nosotros", "vosotros", "ellos")])
    for ln in run("vocab", "due")[1].splitlines():
        run("vocab", "review", ln.split(" | ")[0], "ok")
    assert run("vocab", "due")[1].splitlines() == [
        "сейчас повторять нечего", f"новых слов в очереди: 2, придут в следующие дни, не больше {cfg.NUEVAS_MAX} в день"]


def test_estado_dificiles_con_etiqueta(run, ctx):
    from tutorlib import lexico
    clase(run, TUV)
    store.write_cycle(ctx, lambda d: d.vocab["palabras"][0].update(anki_lapsos=5))
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(vocab_modo="anki"))
    assert "dificiles: tuvieron (tener - indefinido (прош. законч.), ellos)" in run("estado")[1]


def test_tiempo_no_texto(run):
    code, out = clase(run, dict(TUV, tiempo=["indefinido"]))
    assert code == 10 and "- formas[0].tiempo: допустимо presente" in out


def test_panel_muestra_forma_sin_corchetes(run, ctx):
    from tutorlib import render
    clase(run, TUV)
    assert "Ayer mis padres no tuvieron tiempo de cenar." in render.vocabulario_md(store.load(ctx))


def test_palabra_no_se_funde_con_forma(run, ctx, poner_palabras):
    clase(run, HECHO)
    poner_palabras({"es": "hecho", "ru": ["факт"]})
    assert [(p["es"], bool(p.get("forma"))) for p in store.load(ctx).vocab["palabras"]] == [("hecho", True), ("hecho", False)]


def test_anki_envia_forma_a_verbos(run, ctx, fake_anki):
    sembrar(ctx, **A)
    code, out = clase(run, TUV)
    assert code == 0 and "в Anki отправлено слов: 1" in out
    [n] = fake_anki.notas.values()
    assert (n["modelo"], n["mazo"]) == (anki.MODEL_FORMA, "Espanol::" + lexico.MAZO_VERBOS)
    assert n["fields"] == {"clave": "tener|indefinido|ellos", "etiqueta": "tener - indefinido (прош. законч.), ellos",
                           "frase": TUV["frase"], "forma": "tuvieron", "nota": "tuv- как estuv-", "fuente": "clase 2026-12-11"}
    clase(run, dict(TUV, frase="Mis tíos no ___ suerte."))   # новая фраза у той же формы - не новая заметка
    assert len(fake_anki.notas) == 1


def test_anki_duplicado_se_ata_por_clave(run, ctx, fake_anki):
    nid = fake_anki.add_nota({"clave": "tener|indefinido|ellos", "forma": "tuvieron"}, "Espanol::Verbos", anki.MODEL_FORMA)
    sembrar(ctx, **A)
    clase(run, TUV)
    assert formas(ctx)[0]["anki_id"] == nid and len(fake_anki.notas) == 1


def test_volver_a_builtin_forma_sigue_ru_es(run, ctx, fake_anki):   # ответ на форму в Anki - карточка произведения
    sembrar(ctx, **A)
    clase(run, TUV)
    f = formas(ctx)[0]
    next(c for c in fake_anki.tarjetas if c["nota"] == f["anki_id"])["reviews"] = [{"id": 1_765_000_000_000, "ease": 3, "type": 0}]
    assert run("perfil", "set", "vocab_modo=builtin")[0] == 0
    f = formas(ctx)[0]
    assert (f["fsrs"], f["prod_abierta"], memoria.tarjetas(f)) == (None, True, ("prod",)) and f["fsrs_prod"]["stability"]
