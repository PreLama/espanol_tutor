#!/bin/bash
# Выпуск новой версии: тесты, push main, сдвиг stable на вершину main.
# Двойной щелчок в Finder. Ничего не коммитит: все должно быть закоммичено заранее.
set -u
cd "$(dirname "$0")/.." || exit 1

stop() { echo; echo "СТОП: $1"; read -rp "Enter - закрыть окно"; exit 1; }

[ "$(git branch --show-current)" = main ] || stop "текущая ветка не main"
[ -z "$(git status --porcelain)" ] || { git status --short; stop "есть незакоммиченные изменения"; }

git fetch -q origin || stop "git fetch не прошел"
git merge-base --is-ancestor origin/main HEAD || stop "origin/main ушел вперед: сначала git pull"
git merge-base --is-ancestor origin/stable HEAD || stop "stable не предок main: сначала git merge origin/stable"

NOVOE=$(git log --oneline origin/stable..HEAD)
[ -n "$NOVOE" ] || stop "в main нет ничего нового относительно stable"
git diff --quiet origin/stable HEAD -- NOVEDADES.md && stop "нет новой записи в NOVEDADES.md"

echo "Полный прогон тестов..."
./tests/run.sh -q || stop "тесты упали"

echo
echo "Коммиты, которые получат ученики:"
echo "$NOVOE"
echo
echo "Запись NOVEDADES.md, которую увидят ученики:"
awk '/^## /{n++} n==1' NOVEDADES.md
echo
echo "Ручные сценарии в dev-папке пройдены? Миграция проверена, если менялась схема?"
read -rp "Выпустить $(git rev-parse --short HEAD) в stable? Введи yes: " OK
[ "$OK" = yes ] || stop "отменено"

git push origin main || stop "push main не прошел"
git push origin HEAD:stable || stop "сдвиг stable не прошел"

echo
echo "Готово: stable = $(git rev-parse --short HEAD). Ученики увидят обновление в течение суток."
read -rp "Enter - закрыть окно"
