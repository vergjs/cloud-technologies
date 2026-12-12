# Лабораторная 3. CI/CD и откат

GitHub Actions проверяет API на PostgreSQL, собирает образы для Linux ARM64 из лабы 2, сканирует их и публикует в GHCR. На стенде сервис работает в отдельном Compose-проекте `lab3`. Страница задач доступна на [127.0.0.1:18083](http://127.0.0.1:18083). Состояние хранится в томе `lab3_pgdata`. [Результаты проверок](REPORT.md).

## Поднять стенд локально

Команды выполняются из корня репозитория. Для macOS с Homebrew нужны Colima, docker, docker-buildx, docker-compose, Python 3, jq и Trivy. В примерах используются отдельные команды плагинов Homebrew.

```bash
colima start --profile lab3 --cpu 4 --memory 4 --disk 24
export DOCKER_CONTEXT=colima-lab3
# При первом запуске создать lab-3/.env из .env.example и задать свой DB_PASSWORD.
docker-buildx build --load -f lab-2/backend/Dockerfile -t lab3-backend:initial .
docker-buildx build --load -f lab-2/frontend/Dockerfile \
  --build-context nginxinc/nginx-unprivileged:1.30.6-alpine3.24=docker-image://nginxinc/nginx-unprivileged:1.31.7-alpine3.24-slim \
  -t lab3-frontend:fixed .
lab-3/scripts/scan.sh lab3-backend:initial backend
lab-3/scripts/scan.sh lab3-frontend:fixed frontend
lab-3/scripts/release.py deploy local-v1 lab3-backend:initial lab3-frontend:fixed
```

Команда deploy ожидает готовности контейнеров, проверяет через nginx идентификатор релиза в ответах `/health` и `/api/tasks`, затем сохраняет рабочую пару образов в `lab-3/.run/release.json`. Для следующих локальных версий используйте новые теги. Для остановки всей выделенной VM с сохранением данных выполните `colima stop --profile lab3`.

## Пайплайны

| Учебный пример | Рабочий вариант |
|---|---|
| Плавающие версии runner и checkout | Версия Ubuntu, архитектура ARM64, actions по SHA |
| Каждая сборка с `--no-cache` | Кеш pip и раздельный кеш слоёв backend/frontend |
| Только локальный тег `latest` | Тег полного SHA коммита, деплой по digest |
| Сборка без тестов и сканирования | Тесты API, затем проверка обоих образов. Любой CRITICAL блокирует публикацию |

[Плохой workflow](../.github/workflows/lab3-bad.yml) можно запустить push в ветку `demo/lab3-bad` или вручную после появления workflow в основной ветке. Он только собирает образ на временной машине. [Рабочий workflow](../.github/workflows/lab3.yml) проверяет PR в main. При push в `feat/lab3-cicd` или `main` успешное сканирование открывает публикацию и деплой. В Jobs видны вывод тестов, количество находок по каждому образу, digest и ответы curl с версией. Пароль постоянной БД хранится только в `lab-3/.env` на стенде.

## Подключить GitHub Actions к стенду

1. Запустить профиль Colima и создать локальный файл окружения, как описано выше. Копия репозитория с проверенными скриптами должна быть доступна по постоянному пути.
2. Подключить сервер к своей сети Tailscale, включить Remote Login для пользователя стенда. Создать OAuth-клиент Tailscale с правом записи Auth Keys и тегом `tag:lab3-ci`. Разрешить этому тегу TCP 22 только до IP-адреса стенда. Для деплоя используется обычный OpenSSH внутри сети.
3. Создать отдельную пару ключей Ed25519 для Actions. Добавить её **публичный** ключ в `~/.ssh/authorized_keys` с параметрами `restrict,command="/абсолютный/путь/lab-3/scripts/ssh-release.sh"`. Скрипт разрешает деплой только пары digest из пакетов команды и команду отката. Ограничения относятся только к этому ключу.
4. В GitHub создать environment `lab3-mac`, разрешить деплой из `main` и `feat/lab3-cicd`. Переменная `LAB3_SSH_TARGET` — `пользователь@имя-хоста-в-tailnet`. Секреты — `TS_CLIENT_ID`, `TS_CLIENT_SECRET`, приватный ключ `LAB3_DEPLOY_KEY` и `LAB3_KNOWN_HOSTS`. Для последнего взять имя хоста из `LAB3_SSH_TARGET` и публичную часть хостового ключа из `/etc/ssh/ssh_host_ed25519_key.pub` в формате строки known_hosts.
5. Для публикации workflow использует краткоживущий `GITHUB_TOKEN` с правом записи пакетов. Для закрытых пакетов отдельно авторизовать пользователя стенда в GHCR с правом `read:packages`. К моменту деплоя должны работать Colima и Tailscale.

## Показать блокировку релиза

В ветке с включённым деплоем сначала изменить в тесте создания задачи ожидаемый статус с 201 на 200. После разрешённого push сохранить красный прогон и пропущенные jobs. Вернуть тест и в шаге Build backend временно добавить `build-args: PYTHON_IMAGE=python:3.12.2-bookworm`. Сохранить красный шаг Trivy и пропущенную публикацию. Убрать переопределение и повторить запуск. Записать в отчёт ссылки на три прогона, скриншоты, числа HIGH/CRITICAL и ответ деплоя. Обновление базы Trivy может изменить результат.

Для локального сравнения собрать тот же Dockerfile с `--build-arg PYTHON_IMAGE=python:3.12.2-bookworm`, присвоить тег `lab3-backend:baseline` и передать его в `lab-3/scripts/scan.sh lab3-backend:baseline backend-baseline`. Подробный JSON сохраняется в `lab-3/.run/scan/`.

## Задание со звёздочкой: сбой и откат релиза

Во время проверки API будет недоступен до ручного отката. Дождаться завершения деплоя и взять образы текущей версии из файла состояния. Команды работают и с локальными тегами, и с digest из GHCR. Если контрольная задача уже есть, пропустить POST. Эксперимент затрагивает только проект lab3.

```bash
export DOCKER_CONTEXT=colima-lab3
curl -fsS -X POST -H 'Content-Type: application/json' \
  -d '{"text":"Проверка отката lab3"}' http://127.0.0.1:18083/api/tasks
curl -fsS http://127.0.0.1:18083/health
curl -fsS http://127.0.0.1:18083/api/tasks
backend=$(jq -er '.current[1]' lab-3/.run/release.json)
frontend=$(jq -er '.current[2]' lab-3/.run/release.json)
docker-buildx build --load --build-arg BASE="$backend" \
  -t lab3-backend:broken-ghcr - < lab-3/Dockerfile.broken
lab-3/scripts/release.py deploy broken-ghcr lab3-backend:broken-ghcr "$frontend"
```

Ожидаемый результат — ошибка запуска бэкенда и ненулевой код выхода. Проверить журнал и ответ nginx, затем вручную вернуть рабочий релиз.

```bash
docker logs --tail 2 lab3-backend-1
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18083/health
lab-3/scripts/release.py rollback
```

Сравнить `instance_id` в обоих ответах с версией до сбоя. В `/api/tasks` найти контрольную задачу и сверить `id`, `text` и `created_at`. [Результаты двух проверок](REPORT.md#задание-со-звёздочкой-откат-релиза-и-сохранность-данных).

При неудачном деплое rollback применяет последнюю проверенную пару образов. После успешного деплоя он переключает на предшествующую проверенную пару. База и её том общие для версий внутри проекта. Блокировка файла сериализует параллельные операции. Таймер включает запуск Compose, ожидание готовности и оба HTTP-запроса.
