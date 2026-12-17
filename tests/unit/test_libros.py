import json
import sys
from pathlib import Path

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


@pytest.mark.parametrize("argv, frase", [(["unidad", "9"], "книги 9 нет"), (["unidad", "zzz"], "книга не найдена"),
                                         (["unidad", "uno", "7"], "юнита 7 нет"), (["pagina", "1", "99"], "страницы 99 нет")])
def test_referencias_malas(biblio, run, ru_line, argv, frase):   # неверный номер или название: код 10 и подсказка, не traceback
    code, out = run("libro", *argv)
    assert code == 10 and frase in ru_line(out, 10)


def test_catalogo_sin_lista(ctx, run, ru_line):
    (ctx.root / "libros").mkdir()
    (ctx.root / "libros/catalogo.json").write_text('{"libros": {}}', encoding="utf-8")
    assert "без списка libros" in ru_line(run("libro", "lista")[1], 10)


def test_estado_dice_biblioteca(ctx, biblio):
    assert "Библиотека: есть" in estado.compacto(ctx, store.load(ctx))
    (biblio / "catalogo.json").unlink()
    assert "Библиотека" not in estado.compacto(ctx, store.load(ctx))


# --- запись каталога: nuevos, ver, agregar, curso ---

def _pdf(path, paginas):
    """Маленький PDF с текстовым слоем: по странице на строку paginas."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [" + " ".join(f"{4 + 2 * i} 0 R" for i in range(len(paginas))) + f"] /Count {len(paginas)} >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, t in enumerate(paginas):
        s = f"BT /F1 24 Tf 72 700 Td ({t}) Tj ET"
        objs += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>",
                 f"<< /Length {len(s)} >>\nstream\n{s}\nendstream"]
    out, offs = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{n} 0 obj\n{o}\nendobj\n".encode()
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF\n".encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(out)


PAG = ["Unidad uno: saludos y presentaciones en clase", "Unidad dos: la ciudad, por y para en la calle"]
LIBRO = {"ruta": "aula.pdf", "titulo": "Aula de prueba", "nivel": "A2", "tipo": "curso_alumno",
         "unidades": [{"n": 1, "titulo": "Saludos", "paginas": "1", "contenido": "presentarse"},
                      {"n": "2", "titulo": "La ciudad", "paginas": "2", "contenido": "por y para"}]}
macos = pytest.mark.skipif(sys.platform != "darwin", reason="PDFKit есть только в macOS")


def test_candado_de_word_no_es_libro(ctx):
    (ctx.root / "libros").mkdir()
    for n in ("~$rcha3.docx", "Marcha3.docx"):   # ~$ - замок открытого в Word файла
        (ctx.root / "libros" / n).write_bytes(b"x")
    assert libros._pdfs(ctx.root / "libros") == ["Marcha3.docx"]


def test_nuevos_sin_pdf_abre_carpeta(ctx, run, monkeypatch):
    abiertas = []
    monkeypatch.setattr(libros.render, "abrir", lambda p: abiertas.append(p) or True)
    code, out = run("libro", "nuevos")
    assert code == 0 and abiertas == [ctx.root / "libros"] and (ctx.root / "libros").is_dir() and "«готово»" in out


@macos
def test_nuevos_ver_agregar(ctx, run):
    _pdf(ctx.root / "libros/aula.pdf", PAG)
    _pdf(ctx.root / "libros/_archivo/viejo.pdf", PAG)
    code, out = run("libro", "nuevos")
    assert code == 0 and out.splitlines()[:2] == ["новые книги:", "aula.pdf | 2 стр. | текст: есть"] and "viejo" not in out
    code, out = run("libro", "ver", "aula.pdf", "2")
    png = Path(out.rsplit(" ", 1)[1].strip())
    assert code == 0 and "PDF стр. 2 из 2" in out and png.read_bytes()[:4] == b"\x89PNG" and png.parent == ctx.root / ".tutor/paginas"
    assert run("libro", "ver", "aula.pdf", "3")[0] == 10
    code, out = run("libro", "agregar", "--json", json.dumps(LIBRO))
    assert (code, out) == (0, "Книга записана: 1. Aula de prueba, юнитов: 2, текст: есть.\n")
    assert run("libro", "buscar", "ciudad")[1].splitlines()[1] == "1. Aula de prueba | PDF стр. 2 | Unidad dos: la ciudad, por y para en la calle"
    assert run("libro", "nuevos")[1].startswith("новых книг нет")
    assert run("libro", "ver", "aula", "1")[0] == 0   # книга каталога - и по названию


def test_pdf_y_textos_fuera_de_mac(ctx, run, monkeypatch, ru_line):   # Windows: pypdfium2 и стандартная библиотека
    import pypdfium2  # noqa: F401   до подмены платформы: библиотеку он загружает под настоящую систему
    monkeypatch.setattr(libros.sys, "platform", "linux")
    base = ctx.root / "libros"
    _pdf(base / "aula.pdf", PAG)
    assert run("libro", "nuevos")[1].splitlines()[:2] == ["новые книги:", "aula.pdf | 2 стр. | текст: есть"]
    png = Path(run("libro", "ver", "aula.pdf", "2")[1].rsplit(" ", 1)[1].strip())
    assert png.read_bytes()[:4] == b"\x89PNG" and run("libro", "ver", "aula.pdf", "3")[0] == 10
    assert run("libro", "agregar", "--json", json.dumps(LIBRO))[0] == 0
    assert "PDF стр. 2 | Unidad dos: la ciudad" in run("libro", "buscar", "ciudad")[1]
    (base / "roto.pdf").write_bytes(b"no es pdf")
    assert "не открылся" in ru_line(run("libro", "ver", "roto.pdf", "1")[1], 10)
    import zipfile
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    with zipfile.ZipFile(base / "a.docx", "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{w}"><w:body><w:p><w:r><w:t>Unidad </w:t></w:r><w:r><w:t>uno</w:t></w:r></w:p><w:p><w:r><w:t>El niño</w:t></w:r></w:p></w:body></w:document>')
    assert run("libro", "ver", "a.docx", "1")[1].splitlines()[1:] == ["Unidad uno", "El niño"]
    (base / "b.txt").write_bytes("El niño".encode("cp1252"))
    (base / "c.html").write_text("<style>p{}</style><p>El niño</p>", encoding="utf-8")
    (base / "d.rtf").write_text("{\\rtf1 x}")
    assert all(run("libro", "ver", f, "1")[1].splitlines()[1:] == ["El niño"] for f in ("b.txt", "c.html"))
    assert "PDF или DOCX" in ru_line(run("libro", "ver", "d.rtf", "1")[1], 10)


def test_agregar_scan_y_fusion(ctx, run, monkeypatch):
    base = ctx.root / "libros"
    base.mkdir()
    (base / "aula.pdf").write_bytes(b"%PDF")
    (base / "catalogo.json").write_text(json.dumps({"libros": [{"ruta": "aula.pdf", "titulo": "Viejo", "claves": "p. 9"}],
                                                    "cobertura_temas": {"temas": []}}), encoding="utf-8")
    monkeypatch.setattr(libros, "_osa", lambda *a: [100, 30])   # 100 страниц и 30 символов - скан
    code, out = run("libro", "agregar", "--json", json.dumps(LIBRO))
    assert code == 0 and "текст: нет, скан" in out and not (base / "_texto/aula.pdf.txt").exists()
    cat = json.loads((base / "catalogo.json").read_text(encoding="utf-8"))
    assert cat["cobertura_temas"] == {"temas": []} and len(cat["libros"]) == 1
    assert cat["libros"][0]["claves"] == "p. 9" and cat["libros"][0]["titulo"] == "Aula de prueba" and cat["libros"][0]["unidades"][0]["n"] == "1"


@pytest.mark.parametrize("payload, frase", [({"titulo": "x"}, "ruta: обязательное поле"), ({**LIBRO, "ruta": "otro.pdf"}, "такого файла"),
                                            ({**LIBRO, "ruta": "../aula.pdf"}, "такого файла"), ({**LIBRO, "nivel": "Z9"}, "nivel"),
                                            ({**LIBRO, "autor": "x"}, "неизвестное поле"), ({**LIBRO, "unidades": [{"titulo": "x"}]}, "unidades[0]"),
                                            ({**LIBRO, "tipo": "novela"}, "tipo: допустимо"), ({**LIBRO, "unidades": "1-3"}, "нужен список"),
                                            ([LIBRO], "нужен объект"), ("{ruta", "не разобран")])
def test_agregar_rechaza(ctx, run, payload, frase):
    (ctx.root / "libros").mkdir()
    (ctx.root / "libros/aula.pdf").write_bytes(b"%PDF")
    code, out = run("libro", "agregar", "--json", payload if isinstance(payload, str) else json.dumps(payload))
    assert code == 10 and frase in out and not (ctx.root / "libros/catalogo.json").exists()


def test_agregar_no_pisa_catalogo_roto(ctx, run):
    (ctx.root / "libros").mkdir()
    (ctx.root / "libros/aula.pdf").write_bytes(b"%PDF")
    (ctx.root / "libros/catalogo.json").write_text("{", encoding="utf-8")
    assert run("libro", "agregar", "--json", json.dumps(LIBRO))[0] == 10
    assert (ctx.root / "libros/catalogo.json").read_text(encoding="utf-8") == "{"


def test_curso_en_estado(ctx, biblio, run):
    assert "Учебник" not in estado.compacto(ctx, store.load(ctx))
    run("clase", "--json", '{"unidad": "4"}')
    assert "Юнит учебника: 4" in estado.compacto(ctx, store.load(ctx))   # юнит без книги тоже виден
    assert run("libro", "curso", "uno", "2") == (0, "Учебник: книга 1. Libro Uno de prueba, юнит 2: записано\n")
    assert "Учебник: книга 1. Libro Uno de prueba, юнит 2" in estado.compacto(ctx, store.load(ctx))
    run("clase", "--json", '{"unidad": "3"}')   # «мы на юните 3» - та же книга
    assert "curso: Учебник: книга 1. Libro Uno de prueba, юнит 3" in run("estado")[1]


def _epub(path, capitulos, drm=False):
    import zipfile
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OEBPS/libro.opf"/></rootfiles></container>')
        items = "".join(f'<item id="c{i}" href="c{i}.xhtml"/>' for i in range(len(capitulos)))
        spine = "".join(f'<itemref idref="c{i}"/>' for i in reversed(range(len(capitulos))))   # порядок чтения - spine, не manifest
        z.writestr("OEBPS/libro.opf", f'<package xmlns="http://www.idpf.org/2007/opf"><manifest>{items}</manifest><spine>{spine}</spine></package>')
        for i, c in enumerate(capitulos):
            z.writestr(f"OEBPS/c{i}.xhtml", f"<html><head><style>p {{}}</style></head><body><h1>Unidad {i}</h1><p>{c}</p></body></html>")
        if drm:
            z.writestr("META-INF/encryption.xml", "<encryption/>")


def test_epub(ctx, run):
    _epub(ctx.root / "libros/nuevo.epub", ["la ciudad, por y para en la calle " * 3, "saludos y presentaciones en clase " * 3])
    code, out = run("libro", "nuevos")
    assert code == 0 and out.splitlines()[1] == "nuevo.epub | 2 стр. | текст: есть"
    code, out = run("libro", "ver", "nuevo.epub", "1")
    assert code == 0 and out.splitlines() == ["nuevo.epub, часть 1 из 2:", "Unidad 1", ("saludos y presentaciones en clase " * 3).strip()]
    code, out = run("libro", "agregar", "--json", json.dumps({**LIBRO, "ruta": "nuevo.epub"}))
    assert code == 0 and "текст: есть" in out
    assert "1. Aula de prueba | часть 2 |" in run("libro", "buscar", "ciudad")[1]


def test_epub_drm(ctx, run, ru_line):
    _epub(ctx.root / "libros/drm.epub", ["x"], drm=True)
    assert "DRM" in ru_line(run("libro", "ver", "drm.epub", "1")[1], 10)


@macos
def test_rtf_y_roto(ctx, run, ru_line):
    (ctx.root / "libros").mkdir()
    (ctx.root / "libros/apuntes.rtf").write_text("{\\rtf1 " + "Unidad uno, saludos y presentaciones\\par " * 200 + "}", encoding="utf-8")
    code, out = run("libro", "nuevos")
    assert code == 0 and "apuntes.rtf | 3 стр. | текст: есть" in out
    (ctx.root / "libros/roto.epub").write_bytes(b"no es zip")
    ru_line(run("libro", "ver", "roto.epub", "1")[1], 10)


def test_agregar_une_unidades_y_no_toma_textos(biblio, run, monkeypatch):
    (biblio / "cursos/uno.pdf").write_bytes(b"%PDF")
    assert "uno.txt" not in run("libro", "nuevos")[1]   # текст OCR рядом с книгой - не новая книга
    monkeypatch.setattr(libros, "_osa", lambda *a: [3, 999])
    parte = {"ruta": "cursos/uno.pdf", "titulo": "Libro Uno de prueba", "unidades": [{"n": "2", "titulo": "La plaza"}, {"n": "3", "titulo": "Comer"}]}
    assert run("libro", "agregar", "--json", json.dumps(parte))[0] == 0
    us = json.loads((biblio / "catalogo.json").read_text(encoding="utf-8"))["libros"][0]["unidades"]
    assert [(u["n"], u["titulo"], u.get("contenido")) for u in us] == [("1", "Saludos", "presentarse, ser y estar"),
                                                                       ("2", "La plaza", "por y para en la ciudad"), ("3", "Comer", None)]
    code, out = run("libro", "agregar", "--json", json.dumps({**parte, "ruta": "cursos/uno.txt"}))
    assert code == 10 and "такого файла" in out
    code, out = run("libro", "agregar", "--json", json.dumps({**parte, "titulo": "x" * 9000}))
    assert code == 10 and "9000" in out
