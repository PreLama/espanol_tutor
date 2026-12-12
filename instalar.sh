#!/bin/bash
# Установщик и «доктор» репетитора испанского (дизайн 7.1). Повторный запуск ничего не ломает.
# Строка установки: bash -c "$(curl -fsSL https://raw.githubusercontent.com/PreLama/espanol_tutor/stable/instalar.sh)"
set -u
echo "sudo не нужен"

REPO="${REPO:-PreLama/espanol_tutor}"
REF="${REF:-stable}"
CLAUDE_APP="${CLAUDE_APP:-/Applications/Claude.app}"
UV="$HOME/.local/bin/uv"

AISLAR=""
CARPETA=""
for a in "$@"; do
    if [ "$a" = "--aislar" ]; then AISLAR=1
    elif [ -z "$CARPETA" ]; then CARPETA="$a"
    fi
done

T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
LOG=$(mktemp -t espanol-instalar)

fallo() { echo "$1"; exit 1; }

# 0. Архив выпуска: scripts/ и templates/ берутся отсюда
curl -fsSL "https://github.com/$REPO/archive/$REF.tar.gz" -o "$T/a.tgz" >>"$LOG" 2>&1 \
    && mkdir -p "$T/src" && tar -xzf "$T/a.tgz" -C "$T/src" >>"$LOG" 2>&1 \
    || fallo "0. нет связи с GitHub: проверь интернет и запусти снова"
A=""
for d in "$T/src"/*; do [ -d "$d" ] && A="$d"; done
[ -n "$A" ] || fallo "0. нет связи с GitHub: проверь интернет и запусти снова"
echo "0. архив $REF скачан"
py() { "$UV" run --quiet --no-project --python 3.12 "$A/scripts/instalar_settings.py" "$@"; }

# 1. Command Line Tools
if ! xcode-select -p >/dev/null 2>&1; then
    echo "1. macOS поставит служебные инструменты, 5-15 минут"
    xcode-select --install >>"$LOG" 2>&1
    until xcode-select -p >/dev/null 2>&1; do sleep 20; done
fi
echo "1. служебные инструменты на месте"

# 2. uv, Python 3.12 и кеш зависимостей tutor.py: первый вызов tutor пройдет без сети
ok_uv=1
if [ ! -x "$UV" ]; then
    curl -LsSf https://astral.sh/uv/install.sh 2>>"$LOG" | env UV_INSTALL_DIR="$HOME/.local/bin" UV_NO_MODIFY_PATH=1 sh >>"$LOG" 2>&1 || ok_uv=0
fi
if [ "$ok_uv" = 1 ] && [ -x "$UV" ] && "$UV" python install 3.12 >>"$LOG" 2>&1; then
    mkdir -p "$T/vacio"
    (cd "$T/vacio" && env -u TUTOR_DIR "$UV" run --quiet --script "$A/scripts/tutor.py" estado --diag) >>"$LOG" 2>&1
    case $? in 0|10|11|12|13) ;; *) ok_uv=0 ;; esac
else
    ok_uv=0
fi
[ "$ok_uv" = 1 ] || fallo "2. не удалось подготовить uv и Python: проверь интернет и запусти снова"
echo "2. uv и Python 3.12 готовы"

# 3. Приложение Claude и CLI claude (9.3 f: CLI приложения лежит в версионном каталоге, его не ищем)
[ -d "$CLAUDE_APP" ] || fallo "3. нет приложения Claude: поставь его с https://claude.com/download и запусти снова"
CLAUDE="$(command -v claude 2>/dev/null)"
[ -n "$CLAUDE" ] || { [ -x "$HOME/.local/bin/claude" ] && CLAUDE="$HOME/.local/bin/claude"; }
if [ -z "$CLAUDE" ]; then
    curl -fsSL https://claude.ai/install.sh 2>>"$LOG" | bash >>"$LOG" 2>&1
    [ -x "$HOME/.local/bin/claude" ] && CLAUDE="$HOME/.local/bin/claude"
fi
echo "3. приложение Claude на месте"

# 4. Папка ученика
if [ -z "$CARPETA" ]; then
    printf "Папка ученика (Enter - Espanol): "
    read -r CARPETA </dev/tty 2>/dev/null || CARPETA=""
    echo
fi
CARPETA="${CARPETA:-Espanol}"
case "$CARPETA" in
    "~/"*) CARPETA="$HOME/${CARPETA#\~/}" ;;
    /*) ;;
    *) CARPETA="$HOME/$CARPETA" ;;
esac
mkdir -p "$CARPETA/.tutor" || fallo "4. не удалось создать папку $CARPETA"
case "$CARPETA" in
    "$HOME/Library/Mobile Documents/"*|"$HOME/Desktop/"*|"$HOME/Documents/"*)
        echo "4. папка в iCloud, на Рабочем столе или в Документах: данные могут раздвоиться, лучше ~/Espanol" ;;
esac
if git -C "$CARPETA" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    echo "4. папка внутри git-репозитория: данные ученика могут попасть в коммит"
fi
echo "4. папка $CARPETA"

# 5. Плагин: только через CLI в local scope; запасного пути нет (9.3 g)
cd "$CARPETA" || fallo "4. нет доступа к папке $CARPETA"
NO_PLUGIN="5. плагин не поставился: проверь интернет и запусти установку снова (подробности: $LOG)"
[ -n "$CLAUDE" ] || fallo "$NO_PLUGIN"
if "$CLAUDE" plugin list --json >"$T/l.json" 2>>"$LOG" && py --comprobar "$T/l.json" "$CARPETA"; then
    "$CLAUDE" plugin marketplace update espanol >>"$LOG" 2>&1 \
        && "$CLAUDE" plugin update espanol@espanol --scope local >>"$LOG" 2>&1 || fallo "$NO_PLUGIN"
    echo "5. плагин обновлен"
else
    "$CLAUDE" plugin marketplace add "$REPO#$REF" --scope local >>"$LOG" 2>&1 \
        && "$CLAUDE" plugin install espanol@espanol --scope local >>"$LOG" 2>&1 || fallo "$NO_PLUGIN"
    echo "5. плагин поставлен"
fi

# 6. Блок CLAUDE.md и настройки папки (autoUpdate, разрешение, изоляция)
set --
if [ -n "$AISLAR" ]; then
    if "$CLAUDE" plugin list --json >"$T/p.json" 2>>"$LOG"; then
        set -- --aislar "$T/p.json"
    else
        echo "6. список плагинов не получен, изоляция пропущена"
    fi
fi
py --repo "$REPO" --ref "$REF" "$@" "$CARPETA" || exit 1
echo "6. настройки папки записаны"

# 7. Данные ученика не создаются и не мигрируют: это делает первая запись в сессии

# 8. Кнопка «Обновить репетитора»
B="$CARPETA/Обновить репетитора.command"
sed -e "s#__REPO__#$REPO#g" -e "s#__REF__#$REF#g" -e "s#__AISLAR__#${AISLAR:+--aislar}#g" \
    "$A/templates/actualizar.command" >"$B" && chmod +x "$B"
echo "8. кнопка «Обновить репетитора» в папке"

# 9. Итог
"$CLAUDE" plugin list --json >"$T/l.json" 2>>"$LOG" && py --comprobar "$T/l.json" "$CARPETA" || fallo "$NO_PLUGIN"
echo "готово"
echo "открой Claude → Code → папка Espanol → Доверять → напиши hola"
echo "если ответил обычный Claude, закрой и открой заново"
echo "если пришло сообщение о лимите подписки, подожди несколько часов, сохраненное не пропадет"
