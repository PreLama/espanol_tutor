#!/bin/bash
# Обновить репетитора: та же установка для папки, в которой лежит этот файл
DIR="$(cd "$(dirname "$0")" && pwd)"
[ -d "$DIR/.tutor" ] || { echo "эта кнопка работает только из папки ученика: верни ее в папку Espanol и нажми снова"; exit 1; }
S="$(curl -fsSL https://raw.githubusercontent.com/__REPO__/__REF__/instalar.sh)" || { echo "нет связи с GitHub: подключись к интернету и нажми снова"; exit 1; }
ESPANOL_REPO="__REPO__" ESPANOL_REF="__REF__" bash -c "$S" _ __AISLAR__ "$DIR"
