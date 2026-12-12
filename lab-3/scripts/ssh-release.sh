#!/bin/sh
# Forced command для отдельного ключа стенда. Colima запускается от того же пользователя.
set -eu
export PATH="/opt/homebrew/bin:/usr/bin:/bin"
export DOCKER_CONTEXT=colima-lab3
: "${SSH_ORIGINAL_COMMAND:?ожидается команда деплоя}"
exec python3 "$(dirname "$0")/release.py"
