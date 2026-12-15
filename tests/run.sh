#!/bin/sh
# Единая команда тестов: pytest на Python 3.12 с fsrs==6.3.4 через uv; pypdfium2 и pillow - чтение PDF вне macOS
cd "$(dirname "$0")/.." || exit 1
UV=
for c in "$HOME/.local/bin/uv" /opt/homebrew/bin/uv "$(command -v uv 2>/dev/null)"; do
    if [ -n "$c" ] && [ -x "$c" ]; then UV=$c; break; fi
done
if [ -z "$UV" ]; then
    echo "uv не найден: установи его: curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
    exit 127
fi
exec "$UV" run --python 3.12 --no-project --with 'pytest>=8,<9' --with 'fsrs==6.3.4' --with 'pypdfium2==5.15.2' --with 'pillow==13.0.0' python -m pytest "$@"
