import dataclasses
import json

import pytest

from conftest import REPO
from tutorlib import curriculum, estado, store
from tutorlib.errores import SUBTIPOS
from tutorlib.perfil import OBJETIVOS


def carpeta_grande(ctx, cfg) -> None:   # худший размер папки для бюджета additionalContext
    d = store.blank()
    largo = "я" * cfg.FIELD_MAX
    d.state["perfil"].update(nombre=largo, escuela=largo, estudia=largo, trabajo=largo,
                             objetivos=list(OBJETIVOS), nivel="B2", onboarding=None)
    t0 = "2026-12-10T10:00:00Z"
    ids = list(curriculum.load(REPO / "tests/fixtures/temas_min.json"))
    for i, tid in enumerate(ids):
        d.state["temas"][tid] = {"estado": "practicando", "bases": ["probado"],
                                 "res": [{"t": t0, "r": "ok", "pl": i < 10}] * 5}
    assert len(ids) >= 10   # лесенка: 10 результатов
    for i in range(50):
        pid = f"p:pers{i}"
        d.state["personales"][pid] = {"es": ("x" * cfg.FIELD_MAX)[:-len(str(i))] + str(i), "ru": None,
                                      "nivel": "B2", "t": t0}
        d.state["temas"][pid] = {"estado": "practicando", "bases": ["clase"], "res": []}
    for i in range(3000):
        d.vocab["palabras"].append({"id": i + 1, "es": f"la cosa{i}", "ru": ["перевод"], "ejemplos": [],
                                    "fuente": "clase 2026-12-11", "tags": [], "t": t0, "clase_id": None,
                                    "fsrs": None, "dir": "es_ru", "primer_repaso": None, "anki_id": None,
                                    "anki_borrada": False})
    d.vocab["next_id"] = 3001
    d.errores += [{"t": t0, "sub": "uso", "tema": ids[i % len(ids)], "clase_id": None} for i in range(2000)]
    store.commit(ctx, d)


FRASE = ("Репетитор еще загружается: закрой окно и открой Claude заново через пару минут. "
         "Если не помогло, запусти «Обновить репетитора» в папке Espanol.")
ANCLAS = ["4-6 строк", "Задания идут блоком", "кроме лесенки", "8-10 пунктов", "80%", "только ошибки",
          "перепишет в тетрадь", "tutor error forma@indefinido_irregular", "живым сюжетом", "lectura_a2", "не знаю, расскажи или пришли фото", "tutor estado --diag",
          "vosotros", "ya / todavía no", "móvil", "в Испании говорят", "laísmo", "RAE 2010",
          "hablo/habló", "hable/hablé", "está/esta", "tú/tu", "sí/si", "él/el", "año/ano", "papá/papa",
          "в стиле экзамена", "siele.org", "при коде 10", "не говори «записано»",
          "по одному", "по просьбе ученика", "в одинарных кавычках",
          # решение владельца 2026-12-12: одно слово - перевод, запись в словарь только после «да»
          "1-3 слова на испанском или одно слово на русском", "просьба о переводе", "подходит как ответ на открытый вопрос",
          "hola, gracias, vale, sí, no", "просьба к репетитору", "при любом `espanol`",
          "Записать в словарь?", "запиши все", "Тогда пункт не засчитается", "ошибкой ученика не считай"]

def test_reglas_cubren_5_4():
    md = (REPO / "rules/tutor.md").read_text()
    assert [a for a in ANCLAS if a not in md] == []
def test_reglas_dan_subtipos():   # без списка модель придумывает подтип и получает код 10
    md = (REPO / "rules/tutor.md").read_text()
    assert ", ".join(f"`{x}`" for x in SUBTIPOS) in md
def test_bloque_regla_de_emergencia():
    t = (REPO / "templates/claude_md_block.md").read_text()
    assert FRASE in t and "кодом 12" in t and "нет правил репетитора" in t and "дословно" in t
    assert not any(l.startswith("- ") for l in t.splitlines())   # правила дает хук: их пересказ в блоке был дублем
@pytest.mark.parametrize("rel", ["rules/tutor.md", "rules/tutor.json", "templates/claude_md_block.md",
                                 *(str(p.relative_to(REPO)) for p in sorted(REPO.glob("skills/*/SKILL.md")))])
def test_tipografia(rel):   # выбор билдера: без буквы е с точками и длинных тире
    assert not set((REPO / rel).read_text()) & {chr(0x451), chr(0x401), chr(0x2014), chr(0x2013)}
def test_contexto_cabe(ctx, cfg):
    ctx = dataclasses.replace(ctx, plugin=REPO)
    carpeta_grande(ctx, cfg)
    out = json.loads(estado.hook(ctx, json.dumps({"hook_event_name": "SessionStart", "source": "startup"})))
    ac = out["hookSpecificOutput"]["additionalContext"]
    assert (REPO / "rules/tutor.md").read_text().rstrip() in ac and len(ac) < cfg.CONTEXT_MAX
def test_estado_cabe_entero(ctx, cfg):   # правила растут, а сводка состояния не должна резаться
    ctx = dataclasses.replace(ctx, plugin=REPO)
    carpeta_grande(ctx, cfg)
    out = json.loads(estado.hook(ctx, json.dumps({"hook_event_name": "SessionStart", "source": "startup"})))
    assert estado.compacto(ctx, store.load(ctx)) in out["hookSpecificOutput"]["additionalContext"]
