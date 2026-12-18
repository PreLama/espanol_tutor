import json
import pytest
from conftest import REPO

SKILLS = ("empezar", "clase", "explicar", "practicar", "repasar", "progreso", "ajustes", "reportar", "libro")
TRIGGERS = {"empezar": ["знакомство"], "clase": ["на уроке было", "фото", "юните", "запиши слово"],
            "explicar": ["не понял"], "practicar": ["дай упражнения"],
            "repasar": ["повторим слова", "я повторил", "помню хуже", "убери слово"], "progreso": ["как мой прогресс"],
            "ajustes": ["режим словаря", "больше испанского", "поставь anki"],
            "reportar": ["сообщить о проблеме", "предложить улучшение"],
            "libro": ["добавь книгу", "учебник", "юните"]}
DELE = ("Тренирую чтение, письмо, грамматику и лексику. Аудирование и устную часть здесь "
        "не потренировать, для них есть официальные образцы Instituto Cervantes и siele.org")
SALUDO = ("Привет! Давай познакомимся, минут 15-20, можно прерваться когда угодно. "
          "Я ИИ и могу ошибаться: если расхожусь с преподавателем, верь ему и скажи мне. "
          "Ответы и фото обрабатывает Claude или ChatGPT, смотря где ты занимаешься, по твоей подписке; данные репетитора хранятся "
          "только в папке занятий на этом компьютере. Фото с чужими личными данными не присылай. "
          "Как тебя зовут и на каком уровне ты в школе?")
VERBATIM = {"empezar": [SALUDO,
                        "Это ориентир, а не экзамен: станет трудно или легко - скажи, поменяем уровень", DELE, "не только перевод",
                        "Памятки → 3. Anki", "смени режим словаря на anki",
                        "Prompt suggestions", "Начинаем?", "«Задание N.»", "ни «Tarea»"],
            "progreso": [DELE, "уровень по грамматике, не готовность к экзамену", "происхождение ошибок не придумывай"],
            "ajustes": [DELE, "`builtin`", "`trato=vy`", "`genero=f`", "`tutor anki instalar` с timeout 600000"],
            "clase": ["Записать в словарь?", "Запиши все", "только из списков `tutor vocab campos`", "Это уже записано.", "ученику не показывай", "Пример без формы в {} не сохранен"],
            # решение владельца 2026-12-12: блоки вместо «одного задания за раз», итог по теме за блок
            "practicar": ["блок 8-10 пунктов", "не меньше 80%", "Остались 11-20", "Пропущены: 7, 12", "lectura_a2", "пункт и его варианты - на одном языке", "существительные без артикля", "Артикль - часть ответа", "только буквами испанского алфавита"],
            "repasar": ["`tutor panel --ir repaso`", "`tutor vocab analisis`", "`tutor anki repaso`", "скриншот не проси"], "reportar": ["Отправляю?", "Без имени ученика"], "explicar": ["перепишет в тетрадь", "выше уровня ученика без ссылки на урок"]}

def read(name):
    lines = (REPO / "skills" / name / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    end = lines.index("---", 1)
    # пробелы схлопываются: дословные тексты в скиллах идут абзацами через пустую строку
    return dict(line.split(": ", 1) for line in lines[1:end]), " ".join(" ".join(lines[end + 1:]).split())

@pytest.mark.parametrize("name", SKILLS)
def test_skill_frontmatter(name):
    fm, body = read(name)
    assert set(fm) == {"name", "description"}  # disable-model-invocation не ставится
    assert fm["name"] == name
    d = fm["description"]
    assert 0 < len(d) <= 160 and ": " not in d and " #" not in d  # простой YAML-скаляр
    assert d[0] == "«" or d[0].isalpha()
    assert all(t in d.lower() for t in TRIGGERS[name])
    assert all(s in body for s in VERBATIM.get(name, []))

def test_only_these_skills():
    assert sorted(p.name for p in (REPO / "skills").iterdir() if p.is_dir()) == sorted(SKILLS)

def test_practicar_nombra_todos_los_contrastes():   # список контрастных тем берется из справочника
    temas = json.loads((REPO / "curriculum/temas.json").read_text(encoding="utf-8"))
    temas = temas["temas"] if isinstance(temas, dict) else temas
    _, body = read("practicar")
    assert [t["id"] for t in temas if t["tipo"] == "contraste" and f"`{t['id']}`" not in body] == []
