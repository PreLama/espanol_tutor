#!/bin/bash
# Обновить репетитора: та же установка для папки, в которой лежит этот файл
DIR="$(cd "$(dirname "$0")" && pwd)"
S="$(curl -fsSL https://raw.githubusercontent.com/__REPO__/__REF__/instalar.sh)" || { echo "нет связи с GitHub: подключись к интернету и нажми снова"; exit 1; }
REPO="__REPO__" REF="__REF__" bash -c "$S" _ __AISLAR__ "$DIR"
