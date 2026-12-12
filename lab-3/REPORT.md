# Отчёт по лабораторной 3

Локальные проверки 11 декабря 2026 года выполнены на Mac ARM64 в отдельной VM Colima 0.10.3. Compose-проект — `lab3`, фронтенд — `127.0.0.1:18083`, данные — `lab3_pgdata`.

## Первый прогон GitHub Actions

После push коммита `fda1eb6` прошли два из трёх тестов. В `test_task_lifecycle` создание задачи вернуло HTTP 201 при ожидаемом 200 (`AssertionError: 201 != 200`). Задание `test` завершилось с кодом 1. Задания `images` и `deploy` получили статус `skipped`. [Прогон GitHub Actions](https://github.com/vergjs/cloud-technologies/actions/runs/48853978082) · [Лог тестов](https://github.com/vergjs/cloud-technologies/actions/runs/48853978082/job/150226650712)

![Тест упал, сборка и деплой пропущены](docs/screenshots/01-test.png)

## Второй прогон GitHub Actions

На коммите `975c0f0` все три теста прошли, оба образа собрались. Trivy нашёл в бэкенде на `python:3.12.2-bookworm` 3531 HIGH и 249 CRITICAL, во фронтенде — 10 HIGH и 0 CRITICAL. Проверка завершилась с кодом 1 из-за CRITICAL в бэкенде. Шаг `Publish scanned images` и задание `deploy` получили статус `skipped`. [Прогон GitHub Actions](https://github.com/vergjs/cloud-technologies/actions/runs/48854655344) · [Лог сборки и Trivy](https://github.com/vergjs/cloud-technologies/actions/runs/48854655344/job/150229310673)

![Тесты прошли, задание images упало, деплой пропущен](docs/screenshots/02-trivy.png)

## Третий прогон GitHub Actions

В коммите `0bb4d5e` убрали переопределение `PYTHON_IMAGE`. Сборка снова использует `python:3.12.16-slim-trixie` из Dockerfile лабы 2. Все три теста прошли. Trivy проверил оба образа, после чего GitHub Actions опубликовал их в GHCR с тегом полного SHA коммита. Весь прогон занял 3 минуты 54 секунды. [Прогон GitHub Actions](https://github.com/vergjs/cloud-technologies/actions/runs/48855681484) · [Сборка, Trivy и публикация](https://github.com/vergjs/cloud-technologies/actions/runs/48855681484/job/150232944708)

| Образ в GitHub Actions | HIGH до | HIGH после | CRITICAL до | CRITICAL после |
|---|---:|---:|---:|---:|
| Backend | 3531 | 56 | 249 | 0 |
| Frontend | 10 | 10 | 0 | 0 |

![Все три задания завершились успешно](docs/screenshots/03-deploy.png)

Runner подключился по SSH через Tailscale к Mac и передал скрипту деплоя два digest. После запуска Compose скрипт выполнил curl через nginx. В обоих ответах `instance_id` совпадает с SHA коммита, а `db` подтверждает выполнение запроса к PostgreSQL. [Журнал деплоя](https://github.com/vergjs/cloud-technologies/actions/runs/48855681484/job/150234681405)

```text
GET /health -> {"db":"ok","instance_id":"0bb4d5e632932676f03d5425d4e2ba347a2dc4d3","status":"ok"}
GET /api/tasks -> {"instance_id":"0bb4d5e632932676f03d5425d4e2ba347a2dc4d3","tasks":[{"created_at":"2026-12-11T14:04:25.296294+00:00","id":1,"text":"Проверка отката lab3"}]}
```

## Проверка кода и сборка

В [плохом пайплайне](../.github/workflows/lab3-bad.yml) используется плавающая версия checkout, сборка без кеша, тег latest. Сборка пропускает тесты API и проверку уязвимостей. В [хорошем пайплайне](../.github/workflows/lab3.yml) actions закреплены по SHA, включены кеши pip и BuildKit. Тесты запускаются с отдельной PostgreSQL. Следующая job получает управление только после успешных тестов и собирает оба Dockerfile из лабы 2. Сканирование обоих образов предшествует публикации. Подробный порядок запуска и таблица практик приведены в [README](README.md).

Локально для тестов создан временный кластер PostgreSQL. В копии теста ожидался HTTP 200 при создании задачи. Реальный API возвращает 201. Ниже фрагмент вывода при запуске тестов и результат с правильным ожиданием:

```text
test_task_lifecycle (test_api.TasksAPI.test_task_lifecycle) ... FAIL
AssertionError: 201 != 200
Ran 3 tests in 0.018s
FAILED (failures=1)

$ python -m unittest discover -s lab-3/tests -v
test_empty_task (test_api.TasksAPI.test_empty_task) ... ok
test_health_checks_database (test_api.TasksAPI.test_health_checks_database) ... ok
test_task_lifecycle (test_api.TasksAPI.test_task_lifecycle) ... ok
Ran 3 tests in 0.014s
OK
```

Оба workflow прошли локальный `actionlint`, shell-скрипты — `shellcheck`. Сборка учебного пайплайна без кеша также проверена локально:

```text
$ docker-buildx build --load --no-cache -f lab-2/backend/Dockerfile -t todo:latest .
$ docker image ls todo
IMAGE         ID             DISK USAGE   CONTENT SIZE   EXTRA
todo:latest   d74d3a073b65        243MB         52.7MB
```

## Локальное сравнение образов в Trivy

Trivy 0.77.0 проверял сохранённые ARM64-образы. Порог — любая находка CRITICAL, включая находки без исправления. В таблице количество записей по установленным пакетам. Один CVE может относиться к нескольким пакетам.

| Образ | Изменение | HIGH | CRITICAL | Код выхода |
|---|---|---:|---:|---:|
| Backend до исправления | Полная база python:3.12.2-bookworm | 3531 | 249 | 1 |
| Backend после | Тот же Dockerfile с python:3.12.16-slim-trixie | 56 | 0 | 0 |
| Frontend из лабы 2 | nginx-unprivileged:1.30.6-alpine3.24 | 28 | 5 | 1 |
| Frontend после | nginx-unprivileged:1.31.7-alpine3.24-slim | 10 | 0 | 0 |

```text
$ lab-3/scripts/scan.sh lab3-backend:baseline backend-baseline
lab3-backend:baseline HIGH=3531 CRITICAL=249
$ lab-3/scripts/scan.sh lab3-backend:initial backend-initial
lab3-backend:initial HIGH=56 CRITICAL=0
$ lab-3/scripts/scan.sh lab3-frontend:initial frontend
lab3-frontend:initial HIGH=28 CRITICAL=5
$ lab-3/scripts/scan.sh lab3-frontend:fixed frontend-fixed
lab3-frontend:fixed HIGH=10 CRITICAL=0
```

Обновление Python и переход на slim убрали лишние пакеты полного Debian-образа. Во фронтенде четыре CRITICAL относились к nginx, одна — к brotli-libs. Для лабы 3 BuildKit подставляет новую базу в исходный Dockerfile фронтенда через build-context. Оба образа прошли порог CRITICAL. Из 56 оставшихся HIGH бэкенда 47 записей без версии исправления в базе Trivy. Во фронтенде есть HIGH с доступными обновлениями Alpine, в том числе в busybox и библиотеках OpenSSL. Исключения для CVE не задавались.

## 3★. Откат и данные

### Первая проверка на локальных образах

Сначала развернули рабочий релиз initial и создали задачу с id 1. Затем запустили другой образ бэкенда с командой, которая завершает процесс с ошибкой. Ниже фрагмент фактического вывода.

```text
$ lab-3/scripts/release.py deploy broken lab3-backend:broken lab3-frontend:initial
dependency failed to start: container lab3-backend-1 is unhealthy
$ docker logs --tail 2 lab3-backend-1
lab3: startup failed
lab3: startup failed
$ curl --max-time 5 -sS -o /dev/null -w 'GET /health: %{http_code}\n' http://127.0.0.1:18083/health
GET /health: 504

$ lab-3/scripts/release.py rollback
GET /health -> {"db":"ok","instance_id":"initial","status":"ok"}
GET /api/tasks -> {"instance_id":"initial","tasks":[{"created_at":"2026-12-11T14:04:25.296294+00:00","id":1,"text":"Проверка отката lab3"}]}
rollback: initial, 6.22 с
```

Откат занял **6,22 с** от начала применения проверенной пары образов до окончания обеих HTTP-проверок. Том БД пережил сбой и откат. Затем развернули релиз local-v1 с исправленным образом nginx:

```text
$ lab-3/scripts/release.py deploy local-v1 lab3-backend:initial lab3-frontend:fixed
GET /health -> {"db":"ok","instance_id":"local-v1","status":"ok"}
GET /api/tasks -> {"instance_id":"local-v1","tasks":[{"created_at":"2026-12-11T14:04:25.296294+00:00","id":1,"text":"Проверка отката lab3"}]}
deploy: local-v1, 11.89 с
```

В workflow тег версии соответствует полному SHA коммита, а Mac получает неизменяемые digest бэкенда и фронтенда. В локальном прогоне использовались отдельные теги initial, broken и fixed. Скрипт хранит последнюю проверенную пару, предшествующую пару и сведения о незавершённом деплое.

### Откат к опубликованному релизу 12 декабря 2026 года

Взяли рабочую пару образов из `lab-3/.run/release.json`. Значения совпали с digest, полученными при публикации в третьем прогоне.

```text
ghcr.io/vergjs/cloud-technologies-backend@sha256:fd420bd1717acc099411b42474d7eaa262b205d2f806dbf6ceb0595f097a726a
ghcr.io/vergjs/cloud-technologies-frontend@sha256:24251fccb2f2fe58e78238a8ab4db0fd668b5b38c17718700aae4d594675cfa1
```

Из опубликованного бэкенда собрали локальный образ с командой, завершающей процесс при запуске. Фронтенд продолжал работать на прежнем digest. После сбоя скрипт сохранил предыдущую рабочую версию как `current`, а неудачную попытку записал в `pending`. [Команды для повторения](README.md#3-сбой-и-откат)

```text
$ export DOCKER_CONTEXT=colima-lab3
$ backend=$(jq -r '.current[1]' lab-3/.run/release.json)
$ frontend=$(jq -r '.current[2]' lab-3/.run/release.json)
$ docker-buildx build --load --build-arg BASE="$backend" -t lab3-backend:broken-ghcr - < lab-3/Dockerfile.broken
$ lab-3/scripts/release.py deploy broken-ghcr lab3-backend:broken-ghcr "$frontend"
dependency failed to start: container lab3-backend-1 is unhealthy
$ docker logs --tail 2 lab3-backend-1
lab3: startup failed
lab3: startup failed
$ curl --max-time 12 -sS -o /dev/null -w 'GET /health: %{http_code}\n' http://127.0.0.1:18083/health
GET /health: 502

$ lab-3/scripts/release.py rollback
GET /health -> {"db":"ok","instance_id":"0bb4d5e632932676f03d5425d4e2ba347a2dc4d3","status":"ok"}
GET /api/tasks -> {"instance_id":"0bb4d5e632932676f03d5425d4e2ba347a2dc4d3","tasks":[{"created_at":"2026-12-11T14:04:25.296294+00:00","id":1,"text":"Проверка отката lab3"}]}
rollback: 0bb4d5e632932676f03d5425d4e2ba347a2dc4d3, 6.25 с
```

**Откат занял 6,25 с** с начала применения рабочей версии до завершения обеих HTTP-проверок. Образы уже были на Mac. Повторные запросы к `/health` и `/api/tasks` вернули HTTP 200. Задача с id 1 сохранила текст и время создания. Через `docker inspect` проверили оба digest и статус `healthy` у всех трёх контейнеров.
