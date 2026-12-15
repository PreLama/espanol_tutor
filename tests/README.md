# Тесты

Запуск: `./tests/run.sh [путь] -q` (pytest на Python 3.12 и fsrs 6.3.4 через uv). Все тесты на синтетических данных во временных папках: без `~/Espanol`, без сети и без AnkiConnect.

| Папка | Что проверяет | Время |
|---|---|---|
| `unit/` | модули `scripts/tutorlib` в процессе: контекст `ctx`, поддельный Anki из `fakes.py` | ~6 с |
| `shell/` | `bin/tutor`, хук SessionStart и `tutor.py` отдельным процессом с поддельным `uv` | ~18 с |
| `install/` | `instalar.sh`, `instalar_settings.py` и `instalar_codex.py` с поддельными `claude`, `uv`, `curl`; Windows - имитация Git Bash | ~18 с |
| `contract/` | тексты и данные репозитория: правила, скиллы, памятки, README, учебный план, манифест, типографика | ~6 с |

Общие фикстуры - в `conftest.py`, поддельный AnkiConnect - в `fakes.py`, учебный план для тестов - в `fixtures/temas_min.json`. Папка `tests` есть в `pythonpath` (`pytest.ini`), поэтому `from conftest import ...` и `from fakes import ...` работают из любой подпапки.

Новый тест кладется в папку по тому, как он запускает код, а не по модулю. Перед коммитом - полный прогон `./tests/run.sh -q`.
