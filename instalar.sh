#!/bin/bash
# Установщик и «доктор» репетитора испанского (дизайн 7.1). Повторный запуск ничего не ломает.
# Строка установки: bash -c "$(curl -fsSL https://raw.githubusercontent.com/PreLama/espanol_tutor/stable/instalar.sh)"
set -u
echo "sudo не нужен"

# имена с префиксом: чужие REPO и REF из окружения ученика не меняют источник
REPO="${ESPANOL_REPO:-PreLama/espanol_tutor}"
REF="${ESPANOL_REF:-stable}"
# Windows: этот же файл запускает instalar.ps1 в Git Bash
WIN=""
case "$(uname -s)" in MINGW*|MSYS*) WIN=1; export PYTHONUTF8=1 ;; esac
UV="$HOME/.local/bin/uv${WIN:+.exe}"
PLUGIN="espanol@espanol"
CASA="$(cd "$HOME" && pwd -P)"

AISLAR=""
CARPETA=""
for a in "$@"; do
    if [ "$a" = "--aislar" ]; then AISLAR=1
    elif [ "${a#-}" != "$a" ]; then echo "неизвестный параметр $a: поддерживается только --aislar"; exit 1
    elif [ -z "$CARPETA" ]; then CARPETA="$a"
    fi
done

T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
LOG=$(mktemp "${TMPDIR:-/tmp}/espanol-instalar.XXXXXXXX")   # не mktemp -t: в Git Bash он понимает шаблон иначе
VER_LOG=$LOG   # путь для ученика: в Windows /tmp/... в Проводнике не открыть
[ -n "$WIN" ] && VER_LOG=$(cygpath -w "$LOG")

fallo() { echo "$1"; exit 1; }
# последние строки журнала на экран: путь к файлу сам по себе ученику ничего не объясняет
causa() { echo "что ответила программа:"; grep -v '^[[:space:]]*$' "$LOG" | tail -n "${1:-6}" | cut -c1-300; }

# 0. Архив выпуска: scripts/ и templates/ берутся отсюда
curl -fsSL "https://github.com/$REPO/archive/$REF.tar.gz" -o "$T/a.tgz" >>"$LOG" 2>&1 \
    && mkdir -p "$T/src" && tar -xzf "$T/a.tgz" -C "$T/src" >>"$LOG" 2>&1 \
    || fallo "0. нет связи с GitHub: проверь интернет и запусти снова"
A=""
for d in "$T/src"/*; do [ -d "$d" ] && A="$d"; done
[ -n "$A" ] || fallo "0. нет связи с GitHub: проверь интернет и запусти снова"
echo "0. архив $REF скачан"
# приложение проверяем до долгих шагов: без него установка все равно не закончится
hay_claude() {
    local d
    if [ -n "$WIN" ]; then
        # приложение из магазина, из установщика или уже работавший Claude Code
        for d in "$(cygpath -u "$LOCALAPPDATA")"/Packages/Claude_* "$(cygpath -u "$LOCALAPPDATA")/AnthropicClaude" "$HOME/.claude"; do
            [ -d "$d" ] && return 0
        done
        return 1
    fi
    [ -d "${CLAUDE_APP:-/Applications/Claude.app}" ] || [ -d "$HOME/Applications/Claude.app" ]
}
CON_CLAUDE="" CON_CODEX=""
hay_claude && CON_CLAUDE=1
[ -d "${CODEX_HOME:-$HOME/.codex}" ] && CON_CODEX=1   # папку создает первый запуск Codex
[ -n "$CON_CLAUDE$CON_CODEX" ] || fallo "0. нет приложения Claude: поставь его с https://claude.com/download и запусти снова; если занимаешься в Codex, открой его один раз и запусти снова"
pyrun() { local s="$1"; shift; "$UV" run --quiet --no-project --python 3.12 "$A/scripts/$s" "$@"; }
py() { pyrun instalar_settings.py "$@"; }

# установщики uv и Claude для Windows - скрипты PowerShell
pshell() { MSYS2_ARG_CONV_EXCL="*" powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -Command "[Console]::OutputEncoding = [Text.Encoding]::UTF8; $1"; }

# 1. Command Line Tools; в Windows git уже поставил instalar.ps1. Шаги 1, 3, 5 и 9 нужны только плагину Claude
if [ -n "$CON_CLAUDE" ]; then
if [ -z "$WIN" ] && ! xcode-select -p >/dev/null 2>&1; then
    echo "1. macOS поставит служебные инструменты, 5-15 минут"
    xcode-select --install >>"$LOG" 2>&1
    n=0
    until xcode-select -p >/dev/null 2>&1; do
        # 30 минут: отмена в окне macOS не должна оставлять установку висеть молча
        [ "$n" -lt "${CLT_INTENTOS:-90}" ] || fallo "1. служебные инструменты не поставились: нажми «Установить» в окне macOS и запусти установку снова"
        n=$((n + 1))
        sleep "${CLT_PAUSA:-20}"
    done
fi
# xcode-select отвечает и тогда, когда git не запускается: не принята лицензия Xcode
git --version >>"$LOG" 2>&1 || { causa; fallo "1. не запускается git: если стоит Xcode, открой его один раз и прими лицензию, потом запусти установку снова"; }
echo "1. служебные инструменты на месте"
fi

# 2. uv, Python 3.12 и кеш зависимостей tutor.py: первый вызов tutor пройдет без сети
ok_uv=1
if [ ! -x "$UV" ] && [ -n "$WIN" ]; then
    UV_INSTALL_DIR="$(cygpath -w "$HOME/.local/bin")" UV_NO_MODIFY_PATH=1 pshell 'irm https://astral.sh/uv/install.ps1 | iex' >>"$LOG" 2>&1 </dev/null || ok_uv=0
elif [ ! -x "$UV" ]; then
    # сначала файл, потом запуск: сбой curl виден по коду, а не прячется за sh
    curl -LsSf https://astral.sh/uv/install.sh -o "$T/uv.sh" >>"$LOG" 2>&1 \
        && env UV_INSTALL_DIR="$HOME/.local/bin" UV_NO_MODIFY_PATH=1 sh "$T/uv.sh" >>"$LOG" 2>&1 || ok_uv=0
fi
if [ "$ok_uv" = 1 ] && [ -x "$UV" ] && "$UV" python install 3.12 >>"$LOG" 2>&1; then
    mkdir -p "$T/vacio"
    (cd "$T/vacio" && env -u TUTOR_DIR "$UV" run --quiet --script "$A/scripts/tutor.py" estado --diag) >>"$LOG" 2>&1
    case $? in 0|10|11|12|13) ;; *) ok_uv=0 ;; esac
else
    ok_uv=0
fi
[ "$ok_uv" = 1 ] || { causa; fallo "2. не удалось подготовить uv и Python: проверь интернет и запусти снова"; }
echo "2. uv и Python 3.12 готовы"

if [ -n "$CON_CLAUDE" ]; then
# 3. CLI claude (9.3 f: CLI приложения лежит в версионном каталоге, его не ищем)
# старый CLI (2.1.47 и раньше) не знает marketplace add --scope, а на старой macOS не запускается вовсе: годность проверяет --help
sirve() { [ -n "$1" ] && [ -x "$1" ] && "$1" plugin marketplace add --help 2>>"$LOG" </dev/null | grep -q -e --scope; }
CLAUDE=""
LOCAL_CLI="$HOME/.local/bin/claude${WIN:+.exe}"
for c in "$(command -v claude 2>/dev/null)" "$LOCAL_CLI"; do sirve "$c" && { CLAUDE="$c"; break; }; done
if [ -z "$CLAUDE" ]; then
    echo "3. ставлю свежую командную строку Claude, несколько минут"
    if [ -n "$WIN" ]; then
        pshell 'irm https://claude.ai/install.ps1 | iex' >>"$LOG" 2>&1 </dev/null
    else
        curl -fsSL https://claude.ai/install.sh -o "$T/claude.sh" >>"$LOG" 2>&1 && bash "$T/claude.sh" >>"$LOG" 2>&1 </dev/null
    fi
    sirve "$LOCAL_CLI" && CLAUDE="$LOCAL_CLI"
fi
if [ -z "$CLAUDE" ]; then
    V="$(sw_vers -productVersion 2>/dev/null)"
    case "${V%%.*}" in 10|11|12) fallo "3. на этом Mac стоит macOS $V, а Claude Code работает с macOS 13: обнови систему и запусти установку снова" ;; esac
    causa
    fallo "3. не поставилась командная строка Claude: проверь интернет и запусти установку снова (подробности: $VER_LOG)"
fi
echo "3. приложение Claude на месте"
fi

# 4. Папка ученика: окно macOS; без графики - вопрос в Терминале
sincronizada() {
    local p
    p="$(cd "$1" 2>/dev/null && pwd -P)" || p="$1"   # $HOME и путь сравниваются оба без симлинков
    if [ -n "$WIN" ]; then   # OneDrive часто забирает себе Рабочий стол и Документы
        case "$p/" in */OneDrive*/*|*/Dropbox*/*|*/iCloudDrive/*) return 0 ;; esac
        return 1
    fi
    case "$p/" in "$CASA/Library/Mobile Documents/"*|"$CASA/Library/CloudStorage/"*|"$CASA/Desktop/"*|"$CASA/Documents/"*) return 0 ;; esac
    return 1
}
# кнопка, которую нажал ученик; окно без кнопки отмены, Esc его не закрывает; сбой окна - пустая строка
boton() {
    local m="${1//\"/}"   # кавычка и \ в имени папки сломали бы строку AppleScript
    m="${m//\\/}"
    if [ -n "$WIN" ]; then   # у MessageBox только «Да» и «Нет»: что они значат, сказано в тексте
        m="${m//[\'‘’‚‛]/}"   # PowerShell считает кавычками и типографские
        [ "$(pshell "Add-Type -AssemblyName System.Windows.Forms; [Windows.Forms.MessageBox]::Show('$m' + [char]10 + [char]10 + 'Да - $3. Нет - $2.', 'Репетитор испанского', 'YesNo')" 2>>"$LOG" | tr -d '\r')" = Yes ] \
            && echo "$3" || echo "$2"
        return
    fi
    osascript -e "button returned of (display dialog \"$m\" buttons {\"$2\", \"$3\"} default button 2 with title \"Репетитор испанского\")" 2>>"$LOG"
}
ventana_carpeta() {
    if [ -n "$WIN" ]; then
        local r
        r="$(pshell "Add-Type -AssemblyName System.Windows.Forms; \$d = New-Object Windows.Forms.FolderBrowserDialog; \$d.Description = 'Выбери папку для занятий испанским или создай новую'; \$d.SelectedPath = \$env:USERPROFILE; if (\$d.ShowDialog() -eq 'OK') { \$d.SelectedPath } else { [Console]::Error.WriteLine('-128'); exit 1 }")" || return 1
        cygpath -u "${r%$'\r'}"
        return
    fi
    osascript -e 'POSIX path of (choose folder with prompt "Выбери папку для занятий испанским или создай новую кнопкой «Новая папка»" default location (path to home folder))'
}
preguntar_carpeta() {
    printf "Где хранить занятия? Перетащи сюда папку или напиши ее имя и нажми Enter (просто Enter - папка Espanol в домашней папке): "
    { read -r CARPETA </dev/tty; } 2>/dev/null || CARPETA=""
    echo
    CARPETA="${CARPETA//\"/}"   # Windows берет перетащенный путь в кавычки
    [ -n "$WIN" ] || CARPETA="${CARPETA//\\/}"   # путь, перетащенный в Терминал, приходит с \ перед пробелами
    CARPETA="${CARPETA%"${CARPETA##*[![:space:]]}"}"   # и с пробелом в конце
}
elegir_carpeta() {
    local d
    while :; do
        if ! d="$(ventana_carpeta 2>"$T/osa")"; then
            grep -q -- "-128" "$T/osa" && fallo "4. папка не выбрана, установка остановлена: запусти ее снова и выбери папку"
            preguntar_carpeta   # окно не открылось: нет графического сеанса
            return
        fi
        d="$(cd "$d" && pwd -P)" || { echo "4. не удалось открыть выбранную папку, выбери другую"; continue; }
        if [ "$d" = "$CASA" ]; then
            [ "$(boton "В самой домашней папке заниматься нельзя: репетитор считал бы своими все твои файлы. Создать в ней папку Espanol?" "Выбрать другую" "Создать Espanol")" = "Создать Espanol" ] || continue
            d="$HOME/Espanol"
        fi
        if sincronizada "$d"; then
            [ "$(boton "Эта папка может синхронизироваться с iCloud, OneDrive или Dropbox: тогда записи репетитора иногда раздваиваются. Надежнее папка прямо в домашней папке." "Выбрать другую" "Все равно здесь")" = "Все равно здесь" ] || continue
        fi
        # непустая папка без репетитора: заниматься в ней или в отдельной папке внутри
        if [ ! -d "$d/.tutor" ] && [ -n "$(ls -A "$d" 2>/dev/null | grep -v -x -e .DS_Store -e .localized)" ]; then
            case "$(boton "В папке «${d##*/}» уже есть файлы. Репетитор их не тронет и добавит свои рядом. Заниматься в ней или создать внутри отдельную папку Espanol?" "Создать Espanol внутри" "Заниматься здесь")" in
                "Заниматься здесь") ;;
                "Создать Espanol внутри") d="$d/Espanol" ;;
                *) continue ;;
            esac
        fi
        CARPETA="$d"
        return
    done
}
if [ -z "$CARPETA" ]; then
    echo "4. выбери в окне папку для занятий: в ней репетитор будет хранить уроки, слова и прогресс"
    elegir_carpeta
fi
CARPETA="${CARPETA:-Espanol}"
[ -n "$WIN" ] && case "$CARPETA" in ?:*) CARPETA="$(cygpath -u "$CARPETA")" ;; esac   # C:\Users\... - абсолютный путь
case "$CARPETA" in
    "~") CARPETA="$HOME" ;;
    "~/"*) CARPETA="$HOME/${CARPETA#\~/}" ;;
    /*) ;;
    *) CARPETA="$HOME/$CARPETA" ;;
esac
mkdir -p "$CARPETA" && CARPETA="$(cd "$CARPETA" && pwd)" || fallo "4. не удалось создать папку $CARPETA"
# .tutor в домашней папке сделал бы папкой ученика весь дом
[ "$(cd "$CARPETA" && pwd -P)" != "$CASA" ] || fallo "4. заниматься прямо в домашней папке нельзя: запусти установку снова и выбери или создай отдельную папку"
mkdir -p "$CARPETA/.tutor" "$CARPETA/libros" || fallo "4. не удалось создать папку $CARPETA"
sincronizada "$CARPETA" && echo "4. папка в облаке (iCloud, OneDrive, Dropbox), на Рабочем столе или в Документах: данные могут раздвоиться, лучше ~/Espanol"
if git -C "$CARPETA" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "4. папка внутри git-репозитория: данные ученика могут попасть в коммит"
fi
echo "4. папка $CARPETA"

# 5. Плагин: только через CLI в local scope; запасного пути нет (9.3 g)
cd "$CARPETA" || fallo "5. нет доступа к папке $CARPETA"
NO_PLUGIN="5. плагин не поставился: запусти установку снова, а если не помогло - пришли эти строки тому, кто дал тебе репетитора (подробности: $VER_LOG)"
# репозиторий открытый: ключи SSH не нужны, а медленной сети мало двух минут по умолчанию
export CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1 CLAUDE_CODE_PLUGIN_GIT_TIMEOUT_MS=300000
novedades() {
    # что нового: записи NOVEDADES.md новее той, что ученик уже видел (хук хранит ее заголовок); без нее - первая
    # shortcut: заголовок берется sed из JSON, заголовки без кавычек; при кавычках в заголовке будет одна запись
    VISTO=$(sed -n 's/.*"nota": "\([^"]*\)".*/\1/p' "$CARPETA/.tutor/actualizacion.json" 2>/dev/null)
    [ -n "$VISTO" ] && grep -qxF "## $VISTO" "$A/NOVEDADES.md" 2>/dev/null || VISTO=""
    # LC_ALL=C: awk macOS сравнивает строки по локали, и в UTF-8 разные кириллические заголовки равны
    [ -f "$A/NOVEDADES.md" ] && LC_ALL=C awk -v v="$VISTO" '/^## /{if (substr($0, 4) == v || (v == "" && n)) exit
        if (!n++) print "что нового:"; next} n && NF' "$A/NOVEDADES.md"
}
if [ -z "$CON_CLAUDE" ]; then
    [ ! -f "$CARPETA/.codex/config.toml" ] || novedades
elif "$CLAUDE" plugin list --json >"$T/l.json" 2>>"$LOG" && py --comprobar "$T/l.json" "$CARPETA"; then
    "$CLAUDE" plugin marketplace update espanol >>"$LOG" 2>&1 \
        && "$CLAUDE" plugin update "$PLUGIN" --scope local >>"$LOG" 2>&1 || { causa; fallo "$NO_PLUGIN"; }
    echo "5. плагин обновлен"
    novedades
else
    "$CLAUDE" plugin marketplace add "$REPO#$REF" --scope local >>"$LOG" 2>&1 \
        && "$CLAUDE" plugin install "$PLUGIN" --scope local >>"$LOG" 2>&1 || { causa; fallo "$NO_PLUGIN"; }
    echo "5. плагин поставлен"
fi

# 6. Блок CLAUDE.md и настройки папки (autoUpdate выключен, разрешение, изоляция)
set --
if [ -n "$AISLAR" ] && [ -n "$CON_CLAUDE" ]; then
    if "$CLAUDE" plugin list --json >"$T/p.json" 2>>"$LOG"; then
        set -- --aislar "$T/p.json"
    else
        echo "6. список плагинов не получен, изоляция пропущена"
    fi
fi
py --repo "$REPO" --ref "$REF" "$@" "$CARPETA" || exit 1
echo "6. настройки папки записаны"
if [ -n "$CON_CODEX" ]; then
    # у ученика Claude сбой части Codex не отменяет кнопку, памятки и проверку плагина
    if pyrun instalar_codex.py --tgz "$T/a.tgz" --src "$A" --uv "$UV" "$CARPETA"; then
        echo "6. Codex подключен: открой в нем эту папку, разреши доверять ей и напиши hola"
    elif [ -z "$CON_CLAUDE" ]; then
        exit 1
    fi
fi

# данные ученика не создаются и не мигрируют: это делает первая запись в сессии

# 7. Кнопка «Обновить репетитора»
BOTON=command
[ -n "$WIN" ] && BOTON=cmd
B="$CARPETA/Обновить репетитора.$BOTON"
rm -f "$B"   # новый файл: без карантина и чужих атрибутов старого
# значения через ENVIRON и index/substr: в sed и gsub & \ # в REPO или REF были бы разметкой
REPO="$REPO" REF="$REF" FLAG="${AISLAR:+--aislar}" awk '
function sub_all(s, k, v,   o, i) { o = ""; while ((i = index(s, k)) > 0) { o = o substr(s, 1, i - 1) v; s = substr(s, i + length(k)) } return o s }
{ print sub_all(sub_all(sub_all($0, "__REPO__", ENVIRON["REPO"]), "__REF__", ENVIRON["REF"]), "__AISLAR__", ENVIRON["FLAG"]) }' \
    "$A/templates/actualizar.$BOTON" >"$B" && chmod +x "$B" || fallo "7. кнопка не записалась: проверь, что папка $CARPETA доступна для записи"
echo "7. кнопка «Обновить репетитора» в папке"
M="$CARPETA/Памятки"
# старые имена без номеров (до нумерации) убираются, чтобы не было двух копий
mkdir -p "$M" && rm -f "$M/Установка и обновление.html" "$M/Что говорить репетитору.html" "$M/Anki.html" \
    && cp "$A/guias/1-instalar.html" "$M/1. Установка и обновление.html" \
    && cp "$A/guias/2-frases.html" "$M/2. Что говорить репетитору.html" && cp "$A/guias/3-anki.html" "$M/3. Anki.html" \
    || fallo "8. памятки не записались: проверь, что папка $CARPETA доступна для записи"
echo "8. памятки в папке Памятки"

# 9. Итог
if [ -n "$CON_CLAUDE" ]; then
NO_VISTO="9. не смог проверить установку: покажи это тому, кто ставил репетитора (подробности: $VER_LOG)"
"$CLAUDE" plugin list --json >"$T/l.json" 2>>"$LOG" || fallo "$NO_VISTO"
rc=0
py --comprobar "$T/l.json" "$CARPETA" || rc=$?
case $rc in
    0) ;;
    1) fallo "$NO_PLUGIN" ;;
    *) fallo "$NO_VISTO" ;;
esac
fi
rm -f "$LOG"
echo "готово"
