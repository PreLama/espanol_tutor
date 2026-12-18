"""vocab buscar, analisis, para_ejercicio, etiquetar, nota, pausa (план карточек, этап 5): синтетические слова, часы ctx."""
from datetime import datetime, timedelta, timezone

import pytest
from fsrs import Card, State

from conftest import SIN_LOG, arbol
from tutorlib import cli, memoria, store, vocab

H = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)
PAL = [("el billete", "билет", 14), ("la estación", "вокзал", 14), ("el andén", "перрон", 14), ("el tren", "поезд", 14),
       ("la maleta", "чемодан", 14), ("el viaje", "поездка", 14), ("la playa", "пляж", 20), ("el mar", "море", 20),
       ("la arena", "песок", 20)] + [(f"la cosa{i}", f"вещь{i}", 21) for i in range(10, 21)]


@pytest.fixture
def mundo(ctx, rev, poner_palabras):
    """20 слов: 1 пиявка, 2 слабое, 3 прочное, 4 один ответ, 5-12 к сроку, остальные новые."""
    poner_palabras(*[{"es": e, "ru": [r], "ejemplo": f"Veo {e}.", "campo": c, "tags": ["sustantivo", "nivel_a1"]} for e, r, c in PAL])

    def vida(pid, *pasos):
        for atras, r in pasos:
            ctx.clock = lambda a=atras: H - timedelta(days=a)
            rev(pid, r)
        ctx.clock = lambda: H
    vida(1, (40, "ok"), (38, "ok"), (30, "fallo"), (29, "fallo"), (27, "fallo"), (25, "fallo"), (22, "fallo"), (20, "fallo"), (15, "fallo"))
    vida(2, (40, "ok"), (38, "ok"), (36, "fallo"), (35, "fallo"), (34, "fallo"), (33, "fallo"))
    vida(3, (60, "ok"), (57, "ok"), (50, "ok"), (40, "ok"), (25, "ok"), (5, "ok"))
    vida(4, (3, "ok"))
    vencida = Card(card_id=5, state=State.Review, stability=4.0, difficulty=5.0, last_review=H - timedelta(days=10),
                   due=H - timedelta(days=1)).to_dict()
    store.write_cycle(ctx, lambda d: [p.update(fsrs=dict(vencida, due=(H - timedelta(days=p["id"] - 4)).isoformat()))
                                      for p in d.vocab["palabras"] if 5 <= p["id"] <= 12])
    return vida


def lineas(run, *a):
    code, out = run("vocab", *a)
    assert code == 0, out
    return out.splitlines()


# --- buscar ---

def test_buscar_formato_y_filtros(mundo, run):
    r = lineas(run, "buscar", "es:debil")
    assert r[0] == "найдено: 2" and {x.split(" | ")[0] for x in r[1:]} == {"1", "2"}
    assert "1 | el billete | билет | тема 14; sustantivo,nivel_a1; - | учится, слабое, пиявка" in r
    assert lineas(run, "buscar", "playa") == ["найдено: 1", "7 | la playa | пляж | тема 20; sustantivo,nivel_a1; - | учится"]
    assert lineas(run, "buscar", "es:nueva", "campo:21")[0] == "найдено: 8"
    assert lineas(run, "buscar", "nada-de-esto") == ["ничего не найдено"]


def test_buscar_truncado_y_limite(mundo, run):
    r = lineas(run, "buscar", "nivel:a1", "--limite", "3")
    assert len(r) == 4 and r[0].startswith("найдено: 20, показано 3: сузь запрос")
    assert len(lineas(run, "buscar", "nivel:a1")) == 21 and lineas(run, "buscar", "nivel:a1")[0] == "найдено: 20"


@pytest.mark.parametrize("q", ["tag:no_hay", "nivel:c9", "es:raro", "campo:99", "orden:xx"])
def test_buscar_consulta_mala(mundo, run, q, ru_line):
    code, out = run("vocab", "buscar", q)
    assert code == 10 and "Пример: tutor vocab buscar" in ru_line(out, 10)


def test_buscar_es_de_solo_lectura(mundo, run, tdir):
    antes = arbol(tdir, SIN_LOG)
    assert run("vocab", "buscar", "es:hoy")[0] == 0 and arbol(tdir, SIN_LOG) == antes


def test_buscar_sin_palabras(run):
    assert run("vocab", "buscar", "casa") == (0, "ничего не найдено\n")


def test_due_y_review_ya_no_existen(run):
    for a in (("due",), ("review", "1", "ok")):
        assert run("vocab", *a)[0] == 10


# --- analisis ---

def test_analisis_completo(mundo, run, tdir):
    antes = arbol(tdir, SIN_LOG)
    r = lineas(run, "analisis")
    assert arbol(tdir, SIN_LOG) == antes   # только чтение
    assert r[:2] == ["слов: 20; окно 30 дн.", "состояния: новые 8, учатся 11, зрелые 1; пометки поверх: слабые 2, пиявки 1, на паузе 0"]
    assert r[2] == "удержание за 30 дн.: мало данных (ответов 8, верно с первой попытки); для оценки нужно 10"
    assert "узнаются, но не вспоминаются в RU-ES (2):" in r
    assert "1 | el billete | билет | RU-ES: провалов 6 из 6 при ожидаемых 2.5; последний ответ fallo, 15 дн. назад" in r
    assert "сильные (1):" in r and "3 | el andén | перрон | стабильность 87 дн.; провалов 0 из 4" in r
    assert "мало данных (меньше 3 вспоминаний): 9 слов, слабыми и сильными они не называются" in r
    assert any(x.startswith("пиявки (1): переделать карточку") for x in r)
    assert r[-1] == "ошибок по словам в упражнениях нет (слово связывается с ошибкой через --palabra у resultado и error)"


def test_analisis_errores_de_ejercicio_en_la_ventana(mundo, run):
    run("resultado", "indefinido", "fallo", "--error", "lexico", "--palabra", "el viaje")
    run("resultado", "indefinido", "ok", "--palabra", "el viaje")
    r = lineas(run, "analisis", "--dias", "1")
    assert "ошибки в упражнениях за 1 дн. (1 слов):" in r and "6 | el viaje | поездка | ошибок 1 из 2; последняя сегодня" in r
    assert r[2].startswith("удержание за 1 дн.: мало данных (ответов 0")


def test_analisis_poco_datos_no_nombra_debiles(poner_palabras, rev, ctx, run):
    poner_palabras({"es": "el tren", "ru": ["поезд"]}, {"es": "la mesa", "ru": ["стол"]})
    rev(1, "ok")
    ctx.clock = lambda: H + timedelta(days=1)
    rev(1, "fallo")
    r = lineas(run, "analisis")
    assert "слабые: нет" in r and "сильные: нет; мало данных" in r
    assert "мало данных (меньше 3 вспоминаний): 1 слов, слабыми и сильными они не называются" in r
    assert r[2].startswith("удержание за 30 дн.: мало данных (ответов 1,")


def test_analisis_retencion_con_umbral(poner_palabras, ctx, run, rev):
    poner_palabras(*[{"es": f"la cosa{i}", "ru": ["вещь"]} for i in range(1, 6)])

    def dia(atras):
        ctx.clock = lambda: H - timedelta(days=atras)
        for pid in range(1, 6):
            rev(pid, "fallo" if (pid + atras) % 4 == 0 else "ok")
    for atras in (9, 7, 4):
        dia(atras)
    assert lineas(run, "analisis")[2] == "удержание за 30 дн.: мало данных (ответов 8, верно с первой попытки); для оценки нужно 10"
    dia(2)
    assert lineas(run, "analisis")[2:4] == ["удержание за 30 дн.: 75% (ответов 12, верно с первой попытки)",
                                            "узнавание ES-RU: 80% (10); произведение RU-ES: мало данных (2)"]   # первая оценка карточки - знакомство


def test_analisis_dias_mal(run, ru_line):
    for d in ("0", "9999"):
        code, out = run("vocab", "analisis", "--dias", d)
        assert code == 10 and "Пример: tutor vocab analisis" in ru_line(out, 10)
    assert run("vocab", "analisis", "--por", "color")[0] == 10


@pytest.mark.parametrize("por,grupo", [("campo", "14 поездки | 6 |"), ("tag", "sustantivo | 20 |"), ("categoria", "sustantivo | 20 |"),
                                       ("et", "без своего тега | 20 |")])
def test_analisis_por_grupos(mundo, run, por, grupo):
    r = lineas(run, "analisis", "--por", por)
    i = next(i for i, x in enumerate(r) if x.startswith(f"по группам ({por}"))
    assert any(x.startswith(grupo) for x in r[i + 1:])


def test_analisis_modo_anki(ctx, fake_anki, run):
    from fakes import sembrar

    def rv(hace, ease):
        return {"id": int((H - timedelta(days=hace)).timestamp()) * 1000, "ease": ease, "type": 1}
    casos = {"el mal": [(30, 3), (12, 1), (11, 1), (10, 1), (9, 1), (8, 1)],
             "el bien": [(110, 3), (95, 3), (75, 3), (50, 3), (25, 3), (5, 3)]}
    palabras = []
    for es, revs in casos.items():
        palabras.append({"es": es, "anki_id": fake_anki.add_nota({"es": es})})
        fake_anki.tarjetas[-1].update(interval=30, reviews=[rv(*x) for x in revs])
    sembrar(ctx, [*palabras, "el nuevo"], vocab_modo="anki", anki_perfil="Usuario 1")
    r = lineas(run, "analisis")
    assert r[0].startswith("слов: 3; окно 30 дн.; режим anki") and any("ответов из Anki в журнале за окно нет" in x for x in r)
    assert run("anki", "repaso")[0] == 0   # настоящий путь: ответы Anki дописываются в журнал, расписание остается за Anki
    run("error", "lexico", "--palabra", "el mal")   # в режиме anki ошибка слова остается только в журнале ошибок
    r = lineas(run, "analisis")
    assert r[1] == "состояния: новые 1, учатся 1, зрелые 1; пометки поверх: слабые 1, пиявки 1, на паузе 0"
    assert r[2].startswith("удержание за 30 дн.: мало данных (ответов 7,")
    assert "1 | el mal | перевод | ES-RU: провалов 5 из 5 при ожидаемых 1.2; последний ответ fallo, 8 дн. назад" in r
    assert "2 | el bien | перевод | стабильность 285 дн.; провалов 0 из 5" in r   # состояние - по ответам из Anki
    assert "ошибки в упражнениях за 30 дн. (1 слов; в режиме anki - по журналу ошибок):" in r
    assert "1 | el mal | перевод | ошибок 1; последняя сегодня" in r
    assert ids(run)[1] == [1, 3, 2]   # пиявка, новое, запас


# --- para_ejercicio ---

def ids(run, *a):
    r = lineas(run, "para_ejercicio", *a)
    return r[0], [int(x.split(" | ")[0]) for x in r[1:]]


def test_para_ejercicio_cuotas(mundo, run, tdir):
    antes = arbol(tdir, SIN_LOG)
    cab, v = ids(run)
    assert arbol(tdir, SIN_LOG) == antes and cab == "слов для упражнения: 8 (к сроку 5, слабые 2, новые или пары 1)"
    assert v == [5, 6, 7, 8, 9, 1, 2, 20]   # к сроку по вспоминаемости, слабые (пиявка первой), новое - самое свежее
    assert lineas(run, "para_ejercicio")[7] == "2 | la estación | вокзал | слабое: провалов 3 из 3"
    assert ids(run, "-n", "4")[1] == [5, 6, 1, 20]
    assert len(set(v)) == 8


def test_para_ejercicio_pares(mundo, run, ctx):
    for atras in (3, 2):   # неверный ввод «la estación» вместо «el billete» дважды - путаница; слова одной ошибки парой не считаются
        ctx.clock = lambda a=atras: H - timedelta(days=a)
        store.write_cycle(ctx, lambda d: memoria.review(d, 1, "fallo", ctx, resp="la estación"))
    ctx.clock = lambda: H
    cab, v = ids(run)
    assert 1 in v and 2 not in v and len(v) == 8   # из пары берется одно слово, вторая половина уступает место
    assert "путается с la estación (id 2), вместе не даю" in [x for x in lineas(run, "para_ejercicio") if x.startswith("1 | ")][0]
    todo = lineas(run, "para_ejercicio", "--contraste")
    assert {1, 2} <= {int(x.split(" | ")[0]) for x in todo[1:]} and "пара с la estación (id 2): контраст" in "\n".join(todo)


def test_error_con_dos_palabras_no_hace_pareja(mundo, run):
    run("error", "lexico", "--palabra", "7", "8")
    run("error", "lexico", "--palabra", "7", "8")
    assert {7, 8} <= set(ids(run, "campo:20")[1])


def test_para_ejercicio_consulta_y_rechazos(mundo, run, ru_line):
    cab, v = ids(run, "playa")
    assert v == [7] and cab.endswith("по запросу: playa")
    assert ids(run, "es:debil")[1] == [1, 2]
    assert lineas(run, "para_ejercicio", "zzz") == ["подходящих слов нет: по запросу ничего не найдено или слова на паузе"]
    for a in (("tag:no_hay",), ("-n", "0"), ("-n", "99")):
        code, out = run("vocab", "para_ejercicio", *a)
        assert code == 10 and "Пример: tutor vocab para_ejercicio" in ru_line(out, 10)


def test_para_ejercicio_pausa(run, mundo):
    run("vocab", "pausa", "5")
    assert 5 not in ids(run)[1]
    assert ids(run, "es:pausa")[1] == []


def test_para_ejercicio_sin_palabras(run):
    assert lineas(run, "para_ejercicio") == ["подходящих слов нет"]


# --- etiquetar, nota, pausa ---

BANCOS = [{"es": "el capital", "ru": ["капитал"]}, {"es": "la capital", "ru": ["столица"]}]


def pal(ctx, pid=1):
    return next(p for p in store.load(ctx).vocab["palabras"] if p["id"] == pid)


def test_etiquetar(poner_palabras, run, ctx):
    poner_palabras({"es": "el billete", "ru": ["билет"]})
    code, out = run("vocab", "etiquetar", "billete", "+Marcha3::U5", "+comida")
    assert (code, out.strip()) == (0, "el billete (id 1): свои теги marcha3::u5, comida")
    assert run("vocab", "etiquetar", "1", "-marcha3")[1].strip() == "el billete (id 1): свои теги comida"   # подуровни уходят вместе
    assert pal(ctx)["etiquetas"] == ["comida"]
    assert run("vocab", "etiquetar", "1", "-comida")[1].strip() == "el billete (id 1): свои теги -"


@pytest.mark.parametrize("args,fragmento", [(("1", "verbo"), "тег с + (добавить) или - (убрать)"), (("1", "+verbo"), "системный тег"),
                                            (("1", "+a b!"), "только буквы"), (("1", "+x", "-x"), "и с +, и с -"),
                                            (("1", "+"), "тег с +")])
def test_etiquetar_rechazos(poner_palabras, run, ru_line, tdir, args, fragmento):
    poner_palabras({"es": "el billete", "ru": ["билет"]})
    antes = arbol(tdir, SIN_LOG)
    code, out = run("vocab", "etiquetar", *args)
    assert code == 10 and fragmento in ru_line(out, 10) and arbol(tdir, SIN_LOG) == antes


@pytest.mark.parametrize("cmd", [("etiquetar", "capital", "+x"), ("nota", "capital", "текст"), ("pausa", "capital")])
def test_omonimos_como_en_quitar(poner_palabras, run, tdir, cmd):
    poner_palabras(*BANCOS)
    antes = arbol(tdir, SIN_LOG)
    code, out = run("vocab", *cmd)
    assert code == 11 and out.startswith("несколько слов подходят: el capital, la capital; укажи слово с артиклем") and "или его id" in out
    assert arbol(tdir, SIN_LOG) == antes
    assert run("vocab", cmd[0], "la capital", *cmd[2:])[0] == 0 and run("vocab", cmd[0], "2", *cmd[2:])[0] == 0


def test_formas_omonimas_con_id(run, poner_palabras, ctx):
    f = lambda inf, t, p, fr: {"inf": inf, "tiempo": t, "persona": p, "forma": "di", "frase": fr}
    store.write_cycle(ctx, lambda d: [vocab.add_forma(d.vocab, x, "t", "f", None) for x in (
        f("decir", "imperativo", "tú", "¡___ la verdad!"), f("dar", "indefinido", "yo", "Ayer le ___ un regalo."))])
    code, out = run("vocab", "pausa", "di")
    assert code == 11 and "несколько форм подходят" in out and "id 1" in out and "укажи одну так: di decir, di dar" in out
    assert run("vocab", "pausa", "di", "dar")[0] == 0 and pal(ctx, 2)["suspendida"] is True


def test_desconocido(poner_palabras, run):
    poner_palabras({"es": "el billete", "ru": ["билет"]})
    assert run("vocab", "nota", "99", "x") == (11, "слова с номером 99 нет в словаре: возможно, его убрали (код 11)\n")
    assert run("vocab", "pausa", "tren") == (11, "такого слова нет в словаре: tren (код 11)\n")
    assert run("vocab", "nota", "--", "?!", "x")[0] == 10


def test_nota(poner_palabras, run, ctx):
    poner_palabras({"es": "el billete", "ru": ["билет"]})
    assert run("vocab", "nota", "1", "- как билль: счет за проезд") == (0, "el billete (id 1): заметка записана\n")
    assert pal(ctx)["nota"] == "- как билль: счет за проезд"
    assert run("vocab", "nota", "billete", "") == (0, "el billete (id 1): заметка убрана\n") and "nota" not in pal(ctx)
    code, out = run("vocab", "nota", "1", "я" * 1000)
    assert code == 10 and "длиннее" in out


def test_pausa(poner_palabras, run, ctx, cola_de):
    poner_palabras({"es": "el billete", "ru": ["билет"]}, {"es": "el tren", "ru": ["поезд"]})
    assert run("vocab", "pausa", "el", "billete") == (0, "el billete (id 1): на паузе, в повтор не идет\n")
    assert [i for i, _, _ in cola_de()] == [2] and pal(ctx)["suspendida"] is True
    assert "на паузе" in lineas(run, "buscar", "es:pausa")[1]
    assert run("vocab", "pausa", "1", "--quitar")[1].startswith("el billete (id 1): снято с паузы")
    assert sorted(i for i, _, _ in cola_de()) == [1, 2]


def test_genero(poner_palabras, run, ctx, cola_de, rev):
    from tutorlib import servidor
    ctx.clock = lambda: H
    poner_palabras({"es": "el mapa", "ru": ["карта"], "ejemplo": "Dobla el ___."}, {"es": "el/la estudiante", "ru": ["студент"]},
                   {"es": "los ojos", "ru": ["глаза"]})
    for ref in ("2", "3"):   # оба рода и множественное число - не карточка рода
        assert run("vocab", "genero", ref)[0] != 0
    rev(1, "ok")
    assert run("resultado", "indefinido", "fallo", "--error", "concordancia", "--palabra", "1")[0] == 0   # rec - на сейчас
    assert run("vocab", "genero", "mapa") == (0, "el mapa (id 1): карточка рода открыта, придет в ближайший повтор\n")
    assert memoria.tarjetas(pal(ctx)) == ("rec", "gen")
    assert 1 not in [i for i, _, _ in cola_de()]   # сегодня слово уже было: одна карточка слова в день
    ctx.clock = lambda: H + timedelta(days=1)
    assert cola_de()[0] == (1, "gen", True)   # вне лимита новых, первой
    v = servidor.tarjeta_vista(pal(ctx), "gen", 0, {"respuesta": "escribir"}, True)
    assert (v["frente"], v["reverso"], v["respuestas"], v["escribir"], v["traduccion"], v["ejemplo"]) == \
        ("mapa", "el mapa", ["el"], False, "карта", "Dobla el mapa.")
    rev(1, "ok", "gen")
    assert run("resultado", "indefinido", "fallo", "--error", "lexico", "--palabra", "1")[0] == 0
    assert store.load(ctx).vocab["repasos"][-1]["tarjeta"] == "rec"   # ошибка в упражнении - не о роде
    due = pal(ctx)["fsrs_gen"]["due"]
    assert run("vocab", "genero", "1")[1].startswith("el mapa (id 1): карточка рода придет в ближайший повтор")
    assert pal(ctx)["fsrs_gen"]["due"] == "2026-12-12T10:00:00+00:00" < due   # срок - сейчас, оценки FSRS нет
    assert run("vocab", "genero", "1", "--quitar")[0] == 0 and memoria.tarjetas(pal(ctx)) == ("rec",)


def test_genero_anki(poner_palabras, run, ctx):
    poner_palabras({"es": "el mapa", "ru": ["карта"]})
    store.write_cycle(ctx, lambda d: d.state["perfil"].update(vocab_modo="anki"))
    code, out = run("vocab", "genero", "1")
    assert code != 0 and "режиме Anki" in out and not pal(ctx).get("genero")


def test_consulta_con_guion_llega_a_la_busqueda(mundo, run):   # «-mente» - текст запроса, а не опция (код 10)
    assert run("vocab", "buscar", "-mente", "--limite", "3")[0] == 0
    assert run("vocab", "para_ejercicio", "-mente", "-n", "3")[0] == 0


def test_libre_para_menos():
    assert cli.libre(["vocab", "etiquetar", "1", "-x"]) == ["vocab", "etiquetar", "--", "1", "-x"]
    assert cli.libre(["vocab", "etiquetar", "--", "1", "-x"]) == ["vocab", "etiquetar", "--", "1", "-x"]
    assert cli.libre(["vocab", "buscar", "--limite", "3"]) == ["vocab", "buscar", "--limite", "3"]
    assert cli.libre(["vocab", "buscar", "-mente", "--limite", "3"]) == ["vocab", "buscar", "--limite", "3", "--", "-mente"]
    assert cli.libre(["vocab", "para_ejercicio", "-n", "4", "-mente", "--contraste"]) == \
        ["vocab", "para_ejercicio", "-n", "4", "--contraste", "--", "-mente"]
    assert cli.libre(["vocab", "para_ejercicio", "--contraste", "-n", "-2"]) == ["vocab", "para_ejercicio", "--contraste", "-n", "-2"]


def test_cabecera_solo_con_reserva(mundo, run):   # все слова из запаса: в шапке нет пустого "(; запас N)"
    assert ids(run, "andén")[0] == "слов для упражнения: 1 (запас 1); по запросу: andén"
