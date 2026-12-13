import json

import pytest

from tutorlib import estado, libros, store

UNO = {"ruta": "cursos/uno.pdf", "titulo": "Libro Uno de prueba", "nivel": "A1", "tipo": "curso_alumno", "claves": "en_el_libro (p. 9)",
       "offset_paginas": "0: igual que el PDF", "ocr": {"texto_por_paginas": "cursos/uno.txt"},
       "unidades": [{"n": "1", "titulo": "Saludos", "paginas": "1-2", "contenido": "presentarse, ser y estar"},
                    {"n": "2", "titulo": "La ciudad", "paginas": "3", "contenido": "por y para en la ciudad"}]}
DOS = {"ruta": "gramatica/dos.pdf", "titulo": "Libro Dos, gramática", "nivel": "B1", "tipo": "gramatica", "claves": "no_hay",
       "unidades": []}
FUERA = {"ruta": "gramatica/fuera.pdf", "titulo": "Fuera de la carpeta", "ocr": {"texto_por_paginas": "../secreto.txt"}}
CATALOGO = {"libros": [UNO, DOS, FUERA, {"ruta": "_archivo/viejo.pdf", "titulo": "Archivo viejo"},
                       {"ruta": "../otro.pdf", "titulo": "Ruta mala"}, "no es libro"],
            "cobertura_temas": {"temas": [{"id": "por_para", "fuentes": [{"ruta": "cursos/uno.pdf", "unidad": "2", "paginas": "PDF 3"},
                                                                       {"ruta": "_archivo/viejo.pdf", "unidad": "9", "paginas": "PDF 1"}]}]}}
PAGINAS = ["Portada del libro\nSGEL", "Me llamo Ana.\nSoy de Madrid y estoy bien.", "Voy por la calle\npara comprar pan.\n\n   "]


@pytest.fixture
def biblio(ctx):
    base = ctx.root / "libros"
    (base / "cursos").mkdir(parents=True)
    (base / "catalogo.json").write_text(json.dumps(CATALOGO, ensure_ascii=False), encoding="utf-8")
    (base / "cursos/uno.txt").write_text("\f".join(PAGINAS), encoding="utf-8")
    (ctx.root / "secreto.txt").write_text("SECRETO", encoding="utf-8")
    return base


@pytest.mark.parametrize("argv", [["lista"], ["tema", "por_para"], ["unidad", "uno"], ["buscar", "ser"], ["pagina", "1", "1"]])
def test_sin_biblioteca(run, argv):
    assert run("libro", *argv) == (0, libros.NO_HAY + "\n")


def test_lista_solo_rabochij_nabor(biblio, run):
    code, out = run("libro", "lista")
    lines = out.splitlines()
    assert code == 0 and lines[:3] == ["1. Libro Uno de prueba | A1 | curso_alumno | ключи: en_el_libro | текст: есть",
                                       "2. Libro Dos, gramática | B1 | gramatica | ключи: no_hay | текст: нет",
                                       "3. Fuera de la carpeta | - | - | ключи: - | текст: нет"]
    assert lines[3] == libros.AYUDA and "viejo" not in out and "Ruta mala" not in out


def test_tema(biblio, run):
    code, out = run("libro", "tema", "por_para")
    assert code == 0 and out.splitlines()[1] == "1. Libro Uno de prueba | 2 | PDF 3" and "viejo" not in out and "не сверены" in out
    assert run("libro", "tema", "por", "para")[1] == out   # текст вместо id - лучшая тема справочника
    code, out = run("libro", "tema", "presente")
    assert code == 0 and out.startswith("presente: в каталоге источников нет")


def test_unidad(biblio, run, ru_line):
    code, out = run("libro", "unidad", "uno")
    assert code == 0 and out.splitlines()[1:] == ["нумерация: 0: igual que el PDF", "1 «Saludos» стр. 1-2", "2 «La ciudad» стр. 3"]
    code, out = run("libro", "unidad", "libro uno", "2")
    assert code == 0 and out.splitlines()[-1] == "por y para en la ciudad"
    code, out = run("libro", "unidad", "libro")   # две книги: номера в подсказке
    ru_line(out, 10)
    assert "1. Libro Uno" in out and "2. Libro Dos" in out
    ru_line(run("libro", "unidad", "1", "7")[1], 10)
    ru_line(run("libro", "unidad", "9")[1], 10)


def test_buscar(biblio, run):
    code, out = run("libro", "buscar", "por")
    assert code == 0 and out.splitlines() == ["1. Libro Uno de prueba | юнит 2 «La ciudad» | стр. 3",
                                              "1. Libro Uno de prueba | PDF стр. 3 | Voy por la calle"]   # «portada» не слово «por»
    assert run("libro", "buscar", "madrid", "ESTOY")[1] == "1. Libro Uno de prueba | PDF стр. 2 | Soy de Madrid y estoy bien.\n"
    assert run("libro", "buscar", "zzz")[1] == "совпадений нет\n"


def test_pagina(biblio, run, ru_line):
    code, out = run("libro", "pagina", "uno", "3")
    assert code == 0 and out.splitlines()[1:] == ["Voy por la calle", "para comprar pan."] and "стр. 3 из 3" in out
    ru_line(run("libro", "pagina", "uno", "4")[1], 10)
    ru_line(run("libro", "pagina", "uno", "tres")[1], 10)
    code, out = run("libro", "pagina", "fuera", "1")   # путь к тексту вне libros/ не читается
    assert code == 0 and "SECRETO" not in out and "текста по страницам нет" in out


def test_catalogo_roto(ctx, run, ru_line):
    (ctx.root / "libros").mkdir()
    (ctx.root / "libros/catalogo.json").write_text("{", encoding="utf-8")
    ru_line(run("libro", "lista")[1], 10)


def test_estado_dice_biblioteca(ctx, biblio):
    assert "Библиотека: есть" in estado.compacto(ctx, store.load(ctx))
    (biblio / "catalogo.json").unlink()
    assert "Библиотека" not in estado.compacto(ctx, store.load(ctx))
