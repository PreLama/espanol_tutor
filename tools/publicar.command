#!/bin/bash
# Выпуск новой версии: тесты, push main, сдвиг stable на вершину main.
# Двойной щелчок в Finder. Ничего не коммитит: все должно быть закоммичено заранее.
# Запуск с рабочей ветки вливает ее в main (только fast-forward).
set -u
cd "$(dirname "$0")/.." || exit 1
clear

stop() { echo; echo "СТОП: $1"; read -rp "Enter - закрыть окно"; exit 1; }

[ -z "$(git status --porcelain)" ] || { git status --short; stop "есть незакоммиченные изменения"; }

# Ключ SSH в агент один раз: дальше fetch и push пароль не спрашивают до перезагрузки
HOST=$(git remote get-url origin | sed 's/.*@//; s/:.*//')
KEY=$(ssh -G "$HOST" 2>/dev/null | awk '/^identityfile /{print $2; exit}')
KEY=${KEY/#\~/$HOME}
if [ -f "$KEY" ] && ! ssh-add -l 2>/dev/null | grep -qF "$(ssh-keygen -lf "$KEY" | awk '{print $2}')"; then
    ssh-add -q "$KEY" 2>/dev/null || stop "ключ SSH не добавлен"
fi

git fetch -q origin || stop "git fetch не прошел"

BR=$(git branch --show-current)
if [ "$BR" != main ]; then
    git switch -q main && git merge -q --ff-only "$BR" \
        || stop "ветка $BR не вливается в main без конфликтов: влей ее вручную"
    echo "Ветка $BR влита в main."
fi

git merge-base --is-ancestor origin/main HEAD || stop "origin/main ушел вперед: сначала git pull"
git merge-base --is-ancestor origin/stable HEAD || stop "stable не предок main: сначала git merge origin/stable"

NOVOE=$(git log --oneline origin/stable..HEAD)
[ -n "$NOVOE" ] || stop "в main нет ничего нового относительно stable"
git diff --quiet origin/stable HEAD -- NOVEDADES.md && stop "нет новой записи в NOVEDADES.md"

echo "Тесты..."
LOG=$(mktemp)
./tests/run.sh -q >"$LOG" 2>&1 || { tail -40 "$LOG"; stop "тесты упали"; }
echo "Тесты прошли."

echo
echo "Коммиты:"
echo "$NOVOE"
echo
echo "Запись для учеников:"
# все записи новее верхней записи stable: в выпуск их может уйти несколько; LC_ALL=C - awk macOS сравнивает по локали
TOP=$(git show origin/stable:NOVEDADES.md 2>/dev/null | grep -m1 '^## ')
LC_ALL=C awk -v top="$TOP" '/^## /{if ($0 == top) exit; n++} n' NOVEDADES.md
echo
read -rp "Выпустить $(git rev-parse --short HEAD) в stable? Введи yes: " OK
[ "$OK" = yes ] || stop "отменено"

git push -q --atomic origin HEAD:main HEAD:stable || stop "push не прошел"

echo
echo "Готово: stable = $(git rev-parse --short HEAD). Ученики увидят обновление в течение суток."
read -rp "Enter - закрыть окно"
