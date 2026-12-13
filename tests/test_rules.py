import dataclasses
import json

import pytest

from conftest import REPO, carpeta_grande
from tutorlib import estado, store
from tutorlib.errores import SUBTIPOS


FRASE = ("Репетитор еще загружается: закрой окно и открой Claude заново через пару минут. "
         "Если не помогло, запусти «Обновить репетитора» в папке занятий.")
ANCLAS = ["справка в 4-6 строк", "Задания идут блоком", "кроме лесенки", "8-10 пунктов", "`ok` - верно не меньше 80% пунктов", "затем только ошибки",
          "перепишет в тетрадь", "tutor error forma@indefinido_irregular", "живым сюжетом", "lectura_a2", "не знаю, расскажи или пришли фото", "tutor estado --diag",
          "vosotros, и в императиве", "ya / todavía no", "móvil, ordenador", "в Испании говорят", "laísmo, loísmo", "RAE 2010",
          "hablo/habló", "hable/hablé", "está/esta", "tú/tu", "sí/si", "él/el", "año/ano", "papá/papa",
          "в стиле экзамена", "siele.org", "при коде 10", "не говори «записано»",
          "по одному, каждый после ответа предыдущего", "по просьбе ученика", "в одинарных кавычках",
          # решение владельца 2026-12-12: одно слово - перевод, запись в словарь только после «да»
          "1-3 слова на испанском или одно слово на русском", "просьба о переводе", "подходит как ответ на открытый вопрос",
          "hola, gracias, vale, sí, no", "просьба к репетитору", "при любом `espanol`",
          "`anki actualizar`, `panel`", "кроме помеченных в скиллах «дословно»",
          "Записать в словарь?", "запиши все", "Тогда пункт не засчитается", "ошибкой ученика не считай",
          # решение владельца 2026-12-13: много новых слов за день - предупреждение, не отказ
          "мозг обычно не успевает столько обработать", "предложи до 25 в день", "Настаивает - выполни"]

def test_reglas_cubren_5_4():
    md = (REPO / "rules/tutor.md").read_text()
    assert [a for a in ANCLAS if a not in md] == []
def test_reglas_umbral_de_palabras(cfg):   # число в правиле и порог строки clase - одно
    assert f"больше {cfg.PALABRAS_DIA_AVISO} слов" in (REPO / "rules/tutor.md").read_text()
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
    carpeta_grande(ctx)
    out = json.loads(estado.hook(ctx, json.dumps({"hook_event_name": "SessionStart", "source": "startup"})))
    ac = out["hookSpecificOutput"]["additionalContext"]
    assert (REPO / "rules/tutor.md").read_text().rstrip() in ac and len(ac) < cfg.CONTEXT_MAX
def test_estado_cabe_entero(ctx, cfg):   # правила растут, а сводка состояния не должна резаться
    ctx = dataclasses.replace(ctx, plugin=REPO)
    carpeta_grande(ctx)
    out = json.loads(estado.hook(ctx, json.dumps({"hook_event_name": "SessionStart", "source": "startup"})))
    assert estado.compacto(ctx, store.load(ctx)) in out["hookSpecificOutput"]["additionalContext"]
