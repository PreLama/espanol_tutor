from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ("empezar", "clase", "explicar", "practicar", "repasar", "progreso", "ajustes")
TRIGGERS = {"empezar": ["знакомство"], "clase": ["на уроке было", "фото", "юните", "запиши слово"],
            "explicar": ["не понял"], "practicar": ["дай упражнения"],
            "repasar": ["повторим слова", "убери слово"], "progreso": ["как мой прогресс"],
            "ajustes": ["режим словаря", "больше испанского"]}
DELE = ("Тренирую чтение, письмо, грамматику и лексику. Аудирование и устную часть здесь "
        "не потренировать, для них есть официальные образцы Instituto Cervantes и siele.org")
SALUDO = ("Привет! Давай познакомимся, минут 10, можно прерваться когда угодно. "
          "Я ИИ и могу ошибаться: если расхожусь с преподавателем, верь ему и скажи мне. "
          "Ответы и фото обрабатывает Claude по твоей подписке, данные репетитора хранятся "
          "только в папке Espanol на этом Mac. Фото с чужими личными данными не присылай. "
          "Как тебя зовут и на каком уровне ты в школе?")
VERBATIM = {"empezar": [SALUDO,
                        "Это ориентир, а не экзамен: станет трудно или легко - скажи, поменяем уровень", DELE, "не только перевод",
                        "blob/stable/guias/anki.md", "смени режим словаря на anki"],
            "progreso": [DELE, "уровень по грамматике, не готовность к экзамену", "происхождение ошибок не придумывай"],
            "ajustes": [DELE],
            "clase": ["Записать в словарь?", "Запиши все"],
            # решение владельца 2026-12-12: блоки вместо «одного задания за раз», итог по теме за блок
            "practicar": ["блок 8-10 пунктов", "не меньше 80%", "Остались 11-20", "Пропущены: 7, 12", "lectura_a2"],
            "repasar": ["одним списком с номерами"], "explicar": ["перепишет в тетрадь", "выше уровня ученика без ссылки на урок"]}

def read(name):
    lines = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    end = lines.index("---", 1)
    return dict(line.split(": ", 1) for line in lines[1:end]), " ".join(lines[end + 1:])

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
    assert sorted(p.name for p in (ROOT / "skills").iterdir() if p.is_dir()) == sorted(SKILLS)
