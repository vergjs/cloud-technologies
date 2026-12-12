# Отчёт по лабораторной 3: CI/CD

Для сервиса задач из [лабы 0](../lab-0/) настроили сборку и развёртывание через GitHub Actions. Проверили три сценария в одной ветке. Сначала намеренно сломали тест, затем собрали уязвимый образ и только после исправления выпустили релиз. В [задании со звёздочкой](#задание-со-звёздочкой-откат-релиза-и-сохранность-данных) проверили, как вернуть рабочую версию, если сбой произошёл уже на стенде.

## Стенд

Проверки проводили 11–12 декабря 2026 года.

| Компонент | Конфигурация |
|---|---|
| Тесты и сборка | GitHub Actions, `ubuntu-24.04-arm`, Python 3.12.16 |
| Тестовая БД | PostgreSQL 16.15 в отдельном сервисном контейнере задания `test` |
| Образы | Dockerfile из [лабы 2](../lab-2/), Buildx, Linux ARM64, реестр GHCR |
| Сервер | macOS ARM64, отдельная виртуальная машина Colima 0.10.3, профиль `lab3` |
| Приложение | [Compose-проект lab3](compose.yml), nginx → Gunicorn и Flask → PostgreSQL |
| Доступ | nginx на `127.0.0.1:18083`, деплой по SSH через Tailscale |

Фронтенд и бэкенд находятся в сети `frontend-net`. Бэкенд обращается к БД по имени `db` во внутренней сети `backend-net`. Наружу опубликован только порт nginx на интерфейсе обратной связи. Поэтому после деплоя запросы выполняются на самом сервере и проходят тем же путём, что и запросы страницы задач.

## Плохой и хороший пайплайны

В [учебном примере](../.github/workflows/lab3-bad.yml) одно задание собирает бэкенд и выводит список образов. Этого достаточно, чтобы заметить ошибку Dockerfile. Если приложение собирается, но возвращает неверный код HTTP, такой пайплайн завершится успешно.

```yaml
runs-on: ubuntu-latest
steps:
  - uses: actions/checkout@v4
  - run: docker build --no-cache -f lab-2/backend/Dockerfile -t todo:latest .
  - run: docker image ls todo
```

В [рабочем варианте](../.github/workflows/lab3.yml) разделили тесты, сборку с публикацией и деплой. Зависимости `needs: test` и `needs: images` задают порядок выполнения.

| Что мешало проверке или повторной сборке | Что изменили |
|---|---|
| `ubuntu-latest` и `checkout@v4` могут измениться между запусками | Указали выпуск Ubuntu и закрепили actions по полным SHA |
| `--no-cache` заставляет повторять установку зависимостей | Кеш pip зависит от `requirements.txt`. Для слоёв BuildKit выделены отдельные кеши `lab3-backend` и `lab3-frontend` |
| Проверялась только сборка бэкенда | Сначала запускаются три теста API с PostgreSQL, затем собираются оба образа |
| Состав пакетов не проверялся | Trivy проверяет каждый образ до публикации. Одной записи CRITICAL достаточно, чтобы остановить выпуск |
| По тегу `latest` нельзя определить коммит | В GHCR тегом служит SHA коммита. Для запуска сохраняются две точные ссылки на образы с `@sha256` |

### Как проверяли API

[Тесты](tests/test_api.py) вызывают приложение через `app.test_client()`. Запросы к PostgreSQL выполняются в отдельной БД задания. Это позволяет создавать и удалять записи без доступа к данным стенда.

| Тест | Что должно произойти |
|---|---|
| `test_health_checks_database` | `GET /health` возвращает 200, `db` равен `ok`, заголовок `X-Instance-Id` совпадает с заданной версией |
| `test_empty_task` | При отправке строки из одного пробела API возвращает 400 |
| `test_task_lifecycle` | Создание возвращает 201, пробелы по краям текста удалены, запись есть в списке. Первое удаление возвращает 200, повторное — 404 |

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

### Сборка, проверка и публикация

Buildx загружает результаты сборки в Docker на машине GitHub Actions под тегами `lab3-backend:ci` и `lab3-frontend:ci`. [Скрипт проверки](scripts/scan.sh) сохраняет каждый образ через `docker save`, передаёт архив Trivy и подсчитывает HIGH и CRITICAL по JSON. Порог проверяется по тому же файлу командой `trivy convert`.

```bash
status=0
for service in backend frontend; do
  lab-3/scripts/scan.sh "lab3-$service:ci" "$service" || status=1
done
exit "$status"
```

Если бэкенд не прошёл проверку, цикл всё равно доходит до фронтенда. Единица в `status` сохраняется, даже когда второй образ прошёл проверку. Поэтому в журнале второго прогона есть обе оценки, а публикация пропущена.

После успешной проверки шаг `Publish scanned images` присваивает этим же образам теги с SHA коммита и отправляет их в GHCR без повторной сборки. Из `RepoDigests` выбираются ссылки на опубликованные образы. Задание `deploy` получает их через выходные параметры `images`.

## Результаты обычной части

### Первый прогон. Ошибка в тесте создания задачи

После push коммита `fda1eb6` прошли два из трёх тестов. В `test_task_lifecycle` создание задачи вернуло HTTP 201 при ожидаемом 200 (`AssertionError: 201 != 200`). Задание `test` завершилось с кодом 1. Задания `images` и `deploy` получили статус `skipped`. [Прогон GitHub Actions](https://github.com/vergjs/cloud-technologies/actions/runs/48853978082) · [Лог тестов](https://github.com/vergjs/cloud-technologies/actions/runs/48853978082/job/150226650712)

![Тест упал, сборка и деплой пропущены](docs/screenshots/01-test.png)

### Второй прогон. Блокировка публикации в Trivy

На коммите `975c0f0` все три теста прошли, оба образа собрались. Trivy нашёл в бэкенде на `python:3.12.2-bookworm` 3531 HIGH и 249 CRITICAL, во фронтенде — 10 HIGH и 0 CRITICAL. Проверка завершилась с кодом 1 из-за CRITICAL в бэкенде. Шаг `Publish scanned images` и задание `deploy` получили статус `skipped`. [Прогон GitHub Actions](https://github.com/vergjs/cloud-technologies/actions/runs/48854655344) · [Лог сборки и Trivy](https://github.com/vergjs/cloud-technologies/actions/runs/48854655344/job/150229310673)

![Тесты прошли, задание images упало, деплой пропущен](docs/screenshots/02-trivy.png)

### Третий прогон. Публикация и деплой

В коммите `0bb4d5e` убрали переопределение `PYTHON_IMAGE`. Сборка снова использует `python:3.12.16-slim-trixie` из Dockerfile лабы 2. Все три теста прошли. Trivy проверил оба образа, после чего GitHub Actions опубликовал их в GHCR с тегом полного SHA коммита. Весь прогон занял 3 минуты 54 секунды. [Прогон GitHub Actions](https://github.com/vergjs/cloud-technologies/actions/runs/48855681484) · [Сборка, Trivy и публикация](https://github.com/vergjs/cloud-technologies/actions/runs/48855681484/job/150232944708)

| Образ в GitHub Actions | HIGH до | HIGH после | CRITICAL до | CRITICAL после |
|---|---:|---:|---:|---:|
| Backend | 3531 | 56 | 249 | 0 |
| Frontend | 10 | 10 | 0 | 0 |

![Все три задания завершились успешно](docs/screenshots/03-deploy.png)

Runner подключился к стенду по SSH через Tailscale и передал скрипту деплоя SHA коммита и два digest. После запуска Compose скрипт выполнил curl через nginx. В обоих ответах `instance_id` совпадает с SHA коммита, а `db` подтверждает выполнение запроса к PostgreSQL. [Журнал деплоя](https://github.com/vergjs/cloud-technologies/actions/runs/48855681484/job/150234681405)

```text
GET /health -> {"db":"ok","instance_id":"0bb4d5e632932676f03d5425d4e2ba347a2dc4d3","status":"ok"}
GET /api/tasks -> {"instance_id":"0bb4d5e632932676f03d5425d4e2ba347a2dc4d3","tasks":[{"created_at":"2026-12-11T14:04:25.296294+00:00","id":1,"text":"Проверка отката lab3"}]}
```

### Локальное сравнение образов в Trivy

В GitHub Actions во всех трёх прогонах уже была настроена замена базового образа nginx. Чтобы отдельно оценить эффект этой замены, локально собрали фронтенд сначала с базой из лабы 2, затем с обновлённой базой.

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

## Задание со звёздочкой: откат релиза и сохранность данных

В [лабе 2](../lab-2/REPORT.md) проверяли, как Docker перезапускает сервис после разового сбоя. Здесь ошибка заложена в команду запуска нового образа. При каждом перезапуске процесс выполняет ту же команду и снова завершается. Чтобы восстановить API, нужно сменить версию.

### Что считали успешным откатом

До сбоя создали задачу `Проверка отката lab3`. Для сравнения сохранили её `id`, текст и время создания. После сбоя запустили откат вручную. Результат проверяли на трёх уровнях.

1. **Контейнеры.** Compose дождался готовности сервисов. Для опубликованной версии дополнительно сверили ссылки на оба образа через `docker inspect`.
2. **Версия и БД.** В ответах `/health` и `/api/tasks` поле `instance_id` должно совпасть с идентификатором рабочей версии. В `/health` также проверяется `db=ok`.
3. **Данные.** В списке задач должна остаться исходная запись с тем же временем создания. Эту проверку выполнили отдельно по выводу `curl`. Сам скрипт содержимое задач не сравнивает.

### Как выбирается версия для отката

[release.py](scripts/release.py) хранит в `lab-3/.run/release.json` для каждой версии три значения — идентификатор релиза, образ бэкенда и образ фронтенда. Перед запуском нового релиза скрипт записывает его в `pending`. Последняя проверенная версия остаётся в `current`, пока не пройдут обе HTTP-проверки.

```python
if args.operation == "rollback":
    target = current if state.get("pending") else state.get("previous")
    if not target:
        parser.error("нет проверенной версии для отката")
```

| Состояние перед командой `rollback` | Какую версию выберет скрипт |
|---|---|
| Новый релиз не запустился, есть `pending` | `current` — последнюю рабочую пару |
| Релиз прошёл проверки, ошибку заметили позже | `previous` — пару, которая работала до обновления |
| Подходящей версии ещё нет | Завершится с ошибкой до запуска Compose |

В обоих опытах проверяли первый случай. Если бы после неудачного деплоя всегда выбирали `previous`, скрипт пропустил бы последнюю исправную версию.

Для деплоя и отката используется одна функция `apply`. Она передаёт в [compose.yml](compose.yml) переменные `BACKEND_IMAGE`, `FRONTEND_IMAGE` и `RELEASE_ID`. Compose запускается с `--no-build --wait --wait-timeout 65`. Бэкенд получает `RELEASE_ID` как `INSTANCE_ID`, поэтому по ответу API можно проверить, какая версия действительно обслуживает запросы.

Операции используют общую блокировку файла `.run/lock`. После проверки скрипт записывает новое состояние во временный файл и заменяет им `release.json`. При успешном откате запись `pending` исчезает.

### Как воспроизвели сбой

В [Dockerfile.broken](Dockerfile.broken) взяли рабочий образ бэкенда и заменили команду запуска.

```dockerfile
ARG BASE=lab3-backend:initial
FROM ${BASE}
CMD ["python", "-c", "raise SystemExit('lab3: startup failed')"]
```

Вместо Gunicorn запускается процесс Python, который печатает сообщение и завершается с ошибкой. Для двух опытов использовали разные базы. Сначала взяли локальный тег `initial`, затем передали в `BASE` точную ссылку на опубликованный бэкенд. Оба неисправных образа собирали локально.

### Первый опыт. Откат к локальным образам

В релизе `initial` контрольная задача получила `id=1`. Для релиза `broken` заменили только бэкенд. В журнале дважды видно сообщение об ошибке запуска.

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

### Второй опыт. Откат к опубликованному релизу

12 декабря после успешного деплоя `0bb4d5e` взяли рабочую пару образов из `lab-3/.run/release.json`. Значения совпали с digest, полученными при публикации в третьем прогоне.

```text
ghcr.io/vergjs/cloud-technologies-backend@sha256:fd420bd1717acc099411b42474d7eaa262b205d2f806dbf6ceb0595f097a726a
ghcr.io/vergjs/cloud-technologies-frontend@sha256:24251fccb2f2fe58e78238a8ab4db0fd668b5b38c17718700aae4d594675cfa1
```

Из опубликованного бэкенда собрали локальный образ с командой, завершающей процесс при запуске. Фронтенд продолжал работать на прежнем digest. После сбоя скрипт сохранил предыдущую рабочую версию как `current`, а неудачную попытку записал в `pending`. [Команды для повторения](README.md#задание-со-звёздочкой-сбой-и-откат-релиза)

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

После отката оба запроса вернули HTTP 200. Через `docker inspect` сверили оба digest с опубликованной парой и проверили статус `healthy` у всех трёх контейнеров.

### Сколько заняло восстановление

| Опыт | Ответ nginx при сбое | Версия после отката | Время команды `rollback` |
|---|---|---|---:|
| Локальные образы | 504 Gateway Timeout | `initial` | 6,22 с |
| Образы из GHCR | 502 Bad Gateway | `0bb4d5e` | 6,25 с |

В первом опыте nginx не дождался ответа вовремя, во втором вернул ошибку шлюза. В обоих случаях причину сбоя подтвердили по журналу бэкенда и сообщению Compose о состоянии `unhealthy`.

Время измеряли через `time.monotonic()` внутри `release.py`. Отсчёт начинается после выбора версии и заканчивается после запуска Compose, ожидания готовности, двух HTTP-запросов и записи состояния. Образы уже были на стенде. **6,25 с — время выполнения отката.** Полный простой дольше, поскольку до запуска команды успели проверить журнал и получить 502.

### Что произошло с данными

У всех версий приложения один сервис `db`. Его конфигурация унаследована из [Compose-файла лабы 2](../lab-2/docker-compose.yml), а именованный том относится к проекту `lab3`. Проверили точку монтирования.

```text
$ docker --context colima-lab3 inspect lab3-db-1 --format '{{range .Mounts}}{{.Name}} {{.Destination}}{{end}}'
lab3_pgdata /var/lib/postgresql/data
```

После обоих откатов API возвращал задачу с `id=1` и временем создания `2026-12-11T14:04:25.296294+00:00`. После следующего деплоя из `main` повторили проверку.

```text
$ curl -fsS http://127.0.0.1:18083/api/tasks | jq -c '.tasks[] | select(.id==1 and .text=="Проверка отката lab3")'
{"created_at":"2026-12-11T14:04:25.296294+00:00","id":1,"text":"Проверка отката lab3"}
```

Откат меняет версии приложения и оставляет содержимое PostgreSQL на месте. Если новый релиз успеет изменить схему БД, совместимость старого приложения с этой схемой придётся проверять отдельно.

## Проверка после слияния в main

В [прогоне для PR №5](https://github.com/vergjs/cloud-technologies/actions/runs/48981355514) прошли тесты и проверка образов. Для события `pull_request` публикация и деплой отключены. После [слияния](https://github.com/vergjs/cloud-technologies/pull/5) запустился [отдельный прогон для eadfa3d](https://github.com/vergjs/cloud-technologies/actions/runs/48981803458). Все три задания завершились успешно.

```text
lab3-backend:ci HIGH=56 CRITICAL=0
lab3-frontend:ci HIGH=10 CRITICAL=0
```

Сверили версию в ответе nginx и состояние запущенных контейнеров.

```text
$ curl -fsS http://127.0.0.1:18083/health
{"db":"ok","instance_id":"eadfa3dcb597bd04f6f92f1e5ce210e1051fe708","status":"ok"}
$ docker --context colima-lab3 inspect lab3-backend-1 lab3-frontend-1 lab3-db-1 --format '{{.Name}} {{.State.Health.Status}} {{.Config.Image}}'
/lab3-backend-1 healthy ghcr.io/vergjs/cloud-technologies-backend@sha256:ba5f61ebb245be951c7abff1d4aedb7ed4615a4e907e1c34d721854a7a032a59
/lab3-frontend-1 healthy ghcr.io/vergjs/cloud-technologies-frontend@sha256:e1e245c2a7da22c6db4dadcf63ab2017a66bc7b6d41be985092252ac7bc8b4a4
/lab3-db-1 healthy postgres:16.15-alpine3.24
```

Оба образа совпали с записью `current` в `release.json`. В `previous` осталась версия `c6e3c07` из ветки перед слиянием. По `instance_id` видно, что сервис уже отвечает от имени коммита слияния.

## Что проверено

- [x] Ошибка теста остановила сборку и деплой.
- [x] При 249 CRITICAL в бэкенде проверились оба образа, публикация и деплой были пропущены.
- [x] После исправления оба образа прошли порог Trivy и были опубликованы в GHCR.
- [x] После слияния в `main` на стенде запустилась версия `eadfa3d`.
- [x] При двух сбоях запуска ручной откат восстановил API. Контрольная запись сохранилась.

## Что стоит учесть

- Сборку из учебного пайплайна проверили локально. Скриншоты GitHub Actions относятся к рабочему пайплайну.
- Порог выпуска установлен по CRITICAL. Находки HIGH остаются в отчёте. При обновлении базы Trivy числа могут измениться.
- В обоих опытах образы уже были загружены. Время скачивания из GHCR при пустом кеше не измеряли.
- Проверяли сбой запуска бэкенда. Восстановление повреждённого тома и откат миграций БД в опыт не входили.
