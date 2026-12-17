# Для владельца

Разработка, выпуск и обслуживание репетитора.

## Разработка

- Тесты: `./tests/run.sh -q` (только синтетические данные; правила - `AGENTS.md` репозитория).
- Dev-папка `~/Espanol-dev` со своим `.tutor/` и плагином из рабочей копии; боевая папка никогда не указывает на рабочую копию:

```bash
mkdir -p ~/Espanol-dev/.tutor && claude plugin list --json > "$TMPDIR/lista.json"
```

```bash
~/.local/bin/uv run --no-project --python 3.12 scripts/instalar_settings.py --aislar "$TMPDIR/lista.json" ~/Espanol-dev
```

```bash
cd ~/Espanol-dev && claude --plugin-dir ~/Developer/español
```

- Установщик до выпуска проверяется переменными `ESPANOL_REPO` и `ESPANOL_REF`: `ESPANOL_REF=candidato bash -c "$(curl -fsSL https://raw.githubusercontent.com/PreLama/espanol_tutor/candidato/instalar.sh)"`.
- На машине владельца с его хуками и скиллами - строка установки с флагом изоляции: `bash -c "$(curl ...)" _ --aislar`. Он отключает в папке ученика все глобальные плагины. Если этого мало, отдельный профиль: `CLAUDE_CONFIG_DIR=~/.claude-tutor` в окружении запуска.

## Windows и Codex

- **Windows.** `instalar.ps1` ставит Git for Windows и запускает в Git Bash тот же `instalar.sh`; ветки - по `uname`, переменная `WIN`. `bin/tutor` и хук работают в Git Bash, поэтому установщик выключает в папке инструмент PowerShell (`CLAUDE_CODE_USE_POWERSHELL_TOOL=0`). PDF читает `pypdfium2`, DOCX, ODT, HTML и TXT - стандартная библиотека, DOC и RTF не читаются.
- **Проверка Windows.** На Mac она идет только на имитации. Настоящая - `.github/workflows/windows.yml`: установка в чистой Windows, повторный запуск, запись урока, хук и сервер MCP. Запускается при push в `main` и в ветки `candidato*`. `publicar.command` сдвигает `main` и `stable` одним push, поэтому сначала `git push origin HEAD:candidato`, дождаться зеленой проверки `windows`, потом выпуск. Окна выбора папки и само приложение она не проверяет.
- **Codex.** Плагин Codex не используется: он включается сразу во всех проектах, хук ждет ручного доверия, `bin/` не попадает в PATH. `scripts/instalar_codex.py` кладет в папку ученика `AGENTS.md` (шаблон `templates/agents_md_block.md` и `rules/tutor.md`), `.agents/skills/espanol` и `.codex/config.toml` с сервером MCP (`tutor.py mcp`), а код версии - в `~/.local/share/espanol/<sha12>`. Codex читает `.codex/config.toml` только в папке с доверием.
- **Codex без модели.** `codex mcp list` и `codex debug prompt-input hola` в папке ученика показывают, подключены ли сервер, правила и скиллы.

## Отзывы учеников

`tutor reporte` пишет отзыв в `.tutor/reportes.jsonl` папки ученика и открывает предзаполненную Google Form; ответы копятся в таблице формы. Подключение: форма без входа в аккаунт и без сбора почты, четыре текстовых поля (что случилось, чего ждал, режим, версия); в «Получить ссылку для предзаполнения» подставить любые значения и перенести адрес до `?` в `REPORTE_FORM`, номера `entry.N` по порядку полей - в `REPORTE_CAMPOS` (`scripts/tutorlib/ctx.py`). Пока поля пусты, отзыв только сохраняется. Репозиторий публичный: в issues отзывы переносятся вручную, без личных подробностей.

## Библиотека

`tutor libro lista` и соседние команды ищут по книгам ученика, если в папке занятий есть `libros/catalogo.json`; тогда в сводке состояния строка «Библиотека: есть».

Каталог собирает репетитор по скиллу `libro` («добавь книгу»): `tutor libro nuevos` создает `libros/`, открывает ее и перечисляет файлы вне каталога; `tutor libro ver <файл> <страница>` рисует страницу PDF в `.tutor/paginas/*.png` (у остальных форматов печатает текст), модель читает по ней оглавление; команда `libro agregar` с JSON книги проверяет поля, сливает запись по `ruta`, а юниты по `n` (чужие ключи и `cobertura_temas` сохраняются; JSON до 9000 символов, длинное оглавление - частями) и один раз вынимает текст в `libros/_texto/<ruta>.txt`. Форматы на Mac: PDF (PDFKit через `osascript`), EPUB без DRM (`zipfile`, «страница» - кусок раздела), DOCX, DOC, RTF, ODT, HTML, TXT (`textutil`, куски по 2500 символов); зависимостей нет, `uv` остается офлайн. В Windows и Linux PDF читает `pypdfium2` (с `pillow`), DOCX, ODT, HTML и TXT - стандартная библиотека, DOC и RTF не читаются. `tutor libro curso <книга> [<юнит>]` пишет `perfil.libro` (ruta), сводка показывает «Учебник: книга N. Название, юнит K»; юнит без книги - «Юнит учебника: K». Читаются поля:
- `libros[]`: `ruta` (путь от `libros/`; пути с `_` в начале, с `..` и абсолютные пропускаются), `titulo`, `nivel`, `tipo`, `claves`, `offset_paginas`, `unidades[]` с `n`, `titulo`, `paginas`, `contenido`, а также `ocr.texto_por_paginas` - текст книги, страницы разделены символом `\f`, часть k - страница PDF k;
- `cobertura_temas.temas[]`: `id` темы справочника и `fuentes[]` с `ruta`, `unidad`, `paginas`.

Книги выбираются по каталогу, текст - только внутри `libros/`; файлы и папки с `_` в начале - служебные.

## Выпуск

- Каждый коммит: полный `./tests/run.sh -q`.
- Перед сдвигом `stable`: ручные сценарии в dev-папке; при смене схемы - `tutor estado` новой версии на копии боевой папки и тест миграции на снимке прошлого релиза.
- После смены шагов установщика: приемка в виртуальной машине macOS той же версии, что у ученика.
- Запись выпуска сверху в `NOVEDADES.md`: кнопка обновления и первый чат после обновления покажут все записи новее той, что ученик видел в прошлый раз. В один выпуск можно положить несколько записей, `publicar.command` покажет их все.
- Сдвиг: `git push origin <sha>:stable`. Ученики узнают о выпуске в течение суток и ставят его кнопкой.
- Перед первым публичным push: `git ls-files` - нет `.tutor/`, `clases/`, `progreso.md`, `vocabulario.md`, `dashboard.html`, `libros/`, настоящих имен и слов в `tests/`.

## Бета

Первый выпуск для новых учеников. Порядок:

1. Установщик до сдвига `stable`: ветка-кандидат и строка установки с `ESPANOL_REF=candidato` (раздел «Разработка») на чистом Mac или в отдельной учетной записи macOS.
2. `tools/publicar.command`: тесты, push `main`, сдвиг `stable`.
3. Ученица ставит по памятке `1-instalar.html` на своем Mac без помощи; где застряла - место для правки памятки. На Mac владельца - только с `--aislar`.
4. Первая неделя: отзывы приходят в таблицу Google Form (`tutor reporte`), `tutor estado --diag` в ее папке показывает версию и последние ошибки.

## Откат

```bash
git switch stable && git revert --no-edit <sha> && git push origin stable
```

```bash
git switch main && git merge stable
```

Слияние нужно, чтобы следующий сдвиг `stable` шел вперед. После него `main` тоже содержит откат: чтобы вернуть изменение, нужен `git revert` этого revert-коммита. Откат доходит до ученика, только когда он нажмет «Обновить репетитора»: запись в `NOVEDADES.md` об откате и, если выпуск сломан, сообщение ученику напрямую. Выпуск, который поднял `major` схемы и уже мигрировал данные, откатывается вместе с данными из снимка.

## Восстановление из снимка

Удалить `.tutor/vocab.db-journal`, если он есть: это журнал прерванной записи, и SQLite откатил бы его на страницы восстановленной базы. Затем скопировать все файлы снимка из `.tutor/backups/<снимок>/` в `.tutor/` (`state.json`, `errores.jsonl` и словарь - `vocab.db`, в снимке `-premig` до переноса в базу - `vocab.json`). Если в снимке `vocab.json`, а не `vocab.db`, удалить `.tutor/vocab.db`: база читается раньше `vocab.json`. Откат на `vocab.json` нужен вместе с прежней версией плагина: новая перенесет словарь в базу при первой записи. Затем в сессии репетитора вызвать `tutor panel` - он пересоберет файлы прогресса. Если что-то не так, `tutor estado --diag` покажет версию плагина, схему данных и последние ошибки.

## Источники

Карта тем (`curriculum/temas.json`) опирается на структуру и уровни «Plan curricular del Instituto Cervantes» (PCIC, Instituto Cervantes): в поле `fuente` каждой темы указаны инвентарь, уровень и номер раздела (у тем чтения - MCER). Текст PCIC не воспроизводится: названия, описания и группировка тем свои. Темы словаря и подколоды Anki (`scripts/tutorlib/lexico.py`) повторяют названия 20 разделов инвентаря «Nociones específicas» PCIC; 21-й раздел, «Nociones generales», - для слов вне тем. Проект не связан с Instituto Cervantes и им не одобрен.

## Лицензия

MIT, полный текст в файле `LICENSE`. Код можно использовать, менять и распространять, в том числе в коммерческих проектах; в копиях и производных работах нужно сохранить строку `Copyright (c) 2026 Pretty Lama` и текст лицензии. Проект предоставляется «как есть», без гарантий.

Зависимость `fsrs` (py-fsrs, лицензия MIT) в репозиторий не входит: ее ставит `uv` при запуске.
