"""Тема слова (раздел PCIC «Nociones específicas»), закрытые списки тегов, свободные теги; трудные слова."""
import re
from datetime import datetime, timezone

from tutorlib import memoria, store, textin
from tutorlib.ctx import Config

# Названия разделов - как в PCIC, «9. Nociones específicas. Inventario. A1-A2»; 21 - слова вне тем («Nociones generales»).
CAMPOS = {
    1: ("Individuo: dimensión física", "тело, внешность"),
    2: ("Individuo: dimensión perceptiva y anímica", "чувства, характер, восприятие"),
    3: ("Identidad personal", "имя, возраст, происхождение, документы личности"),
    4: ("Relaciones personales", "семья, друзья, отношения"),
    5: ("Alimentación", "еда, напитки, кухня"),
    6: ("Educación", "учеба, школа, языки"),
    7: ("Trabajo", "работа, профессии"),
    8: ("Ocio", "досуг, спорт, хобби"),
    9: ("Información y medios de comunicación", "СМИ, телефон, интернет, переписка"),
    10: ("Vivienda", "дом, квартира, аренда, мебель"),
    11: ("Servicios", "банк, почта, полиция, госорганы, трамитес"),
    12: ("Compras, tiendas y establecimientos", "покупки, магазины, деньги, одежда"),
    13: ("Salud e higiene", "здоровье, врач, гигиена"),
    14: ("Viajes, alojamiento y transporte", "поездки, транспорт, отели"),
    15: ("Economía e industria", "экономика, финансы, производство"),
    16: ("Ciencia y tecnología", "наука, техника"),
    17: ("Gobierno, política y sociedad", "власть, политика, общество, законы"),
    18: ("Actividades artísticas", "искусство, музыка, кино, литература"),
    19: ("Religión y filosofía", "религия, философия"),
    20: ("Geografía y naturaleza", "природа, погода, география, животные"),
    21: ("Nociones generales", "вне тем: время, количество, оценка, связки, общие глаголы"),
}
CATEGORIAS = ("verbo", "sustantivo", "adjetivo", "adverbio", "expresion", "conector")
DIFICULTADES = ("irregular", "reflexivo", "genero_excepcion", "falso_amigo", "regimen")
NIVELES = ("nivel_a1", "nivel_a2", "nivel_b1", "nivel_b2")
CERRADAS = CATEGORIAS + DIFICULTADES + NIVELES


def es_campo(campo: object) -> bool:
    return type(campo) is int and campo in CAMPOS   # не bool, не 4.0, не список


def nombre(campo: int) -> str:
    # двоеточие в Anki не разделитель, но «::» рядом с ним читалось бы как уровень колоды
    return f"{campo:02d} {CAMPOS[campo][0].replace(': ', ', ')}"


MAZO_VERBOS = "Verbos"


def mazo(base: str, p: dict) -> str:
    if p.get("forma"):
        return f"{base}::{MAZO_VERBOS}"
    return f"{base}::{nombre(p['campo'])}" if es_campo(p.get("campo")) else base


def problemas(w: dict, path: str) -> list[str]:
    """Тема и теги необязательны (слово без них уйдет в очередь разметки), но если есть - только из списков."""
    out = []
    if "campo" in w and not es_campo(w["campo"]):
        out.append(f"- {path}.campo: номер темы 1-21, список - tutor vocab campos")
    tags = w.get("tags") or []
    malos = [t for t in tags if not isinstance(t, str) or t not in CERRADAS]
    if malos:
        out.append(f"- {path}.tags: только {', '.join(CERRADAS)}")
    for grupo, nombre_g in ((CATEGORIAS, "часть речи"), (NIVELES, "уровень")):
        if sum(t in grupo for t in tags) > 1:
            out.append(f"- {path}.tags: {nombre_g} - один тег")
    return out


def sin_marcar(p: dict) -> bool:
    if p.get("forma"):   # у формы глагола темы и уровня нет: разметка ей не нужна
        return False
    tags = p.get("tags") or []
    return not es_campo(p.get("campo")) or not any(t in CATEGORIAS for t in tags) or not any(t in NIVELES for t in tags)


def dificiles(d, limite: int = Config.LAPSOS_DIFICIL) -> list[dict]:   # limite - только для режима anki; передается ctx.cfg.LAPSOS_DIFICIL
    """Anki: забыто limite раз и больше. Свои карточки: слабые по memoria.analisis_palabra, пиявки первыми."""
    if store.is_anki(d.state["perfil"]):
        n = {p["id"]: p.get("anki_lapsos") or 0 for p in d.vocab["palabras"]}
        out = [p for p in d.vocab["palabras"] if n.get(p["id"], 0) >= limite]
        return sorted(out, key=lambda p: (-n[p["id"]], textin.dup_key(p["es"])[0]))
    por = memoria.por_palabra(d.vocab["repasos"])
    ahora = datetime.now(timezone.utc)   # слабость от часов не зависит, ahora нужен только для rr сейчас
    pv = {}
    for p in d.vocab["palabras"]:
        if p["id"] in por:
            a = memoria.analisis_palabra(p, por[p["id"]], ahora)
            if "debil" in a["tags"]:
                pv[p["id"]] = min(c["p"] for c in a["tarjetas"].values())
    out = [p for p in d.vocab["palabras"] if p["id"] in pv]
    return sorted(out, key=lambda p: (pv[p["id"]], textin.dup_key(p["es"])[0]))


ETIQUETA_MAX = 60
_ETIQUETA = re.compile(r"\w+")


def etiqueta(s: object) -> str:
    """Свободный тег: строчные, пробел и дефис - _, «йо» - е, уровни через :: (marcha3::u5). Ошибка - textin.Invalid."""
    if not isinstance(s, str):
        raise textin.Invalid("тег: нужен текст")
    partes = ["_".join(textin.search_key(x).replace("\u0451", "е").replace("-", " ").split()) for x in s.split("::")]
    if not all(_ETIQUETA.fullmatch(x) for x in partes):
        raise textin.Invalid(f"тег {s}: только буквы, цифры и _, уровни через ::")
    out = "::".join(partes)
    if len(out) > ETIQUETA_MAX:
        raise textin.Invalid(f"тег {s}: длиннее {ETIQUETA_MAX} символов")
    return out


def poner_etiquetas(p: dict, nuevas: list) -> list[str]:
    p["etiquetas"] = list(dict.fromkeys([*(p.get("etiquetas") or []), *map(etiqueta, nuevas)]))
    return p["etiquetas"]


def quitar_etiquetas(p: dict, viejas: list) -> list[str]:
    """Убирает теги и их подуровни: quitar marcha3 снимает и marcha3::u5."""
    q = [etiqueta(x) for x in viejas]
    p["etiquetas"] = [e for e in p.get("etiquetas") or [] if not any(e == x or e.startswith(x + "::") for x in q)]
    return p["etiquetas"]
