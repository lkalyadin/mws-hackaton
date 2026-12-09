# MTS Chat Bot — MVP корпоративного чат-тренажёра навыков

Сотрудник входит по логину, выбирает навык и проходит тест в живом чате: без кнопок
«вопрос/ответ» и без бумажных тестов. Decision-модель классифицирует каждое сообщение,
tutor-модель объясняет теорию и проверяет ответы по рубрике, отдельная проверка помечает
«похоже на ИИ» (информационно, не блокер), грубость — временный бан без генерации ответа.

## Как это работает

```
браузер → Caddy (TLS) → FastAPI (uvicorn, 127.0.0.1:4610)
                        ├── PostgreSQL — схема mts_training + учебные схемы
                        └── OpenCode Go inference API:
                              systemone  — decision (intent/модерация) + ai_check
                              chat       — tutor (теория и оценка по рубрике)
                              v1/usage   — метры квот в админку
```

Поток одного сообщения: `decision` (классификация) → `ai_check` (метка ИИ) →
`tutor` (теория) или `evaluation` (рубрика) → атомарная запись результата
(`llm_calls` фиксирует каждый фактический вызов, включая ошибки и резерв).

**Вариативность заданий.** Вопрос — шаблон с вариантами конкретики (таблица, клиент,
дата); вариант подставляется при старте попытки детерминированно от её id — разным
студентам достаются разные задания.

**Скиллы.** 1 скилл = 1 проверяемый навык. Образовательный результат — список задач,
которые студент должен уметь решать; вопрос и каждый критерий рубрики ссылаются на
пункт результата. Единая структура `skills/<slug>/skill.yaml`, публикация со структурной
валидацией (`scripts/publish_skills.py`). В промпт модели попадает только активный скилл.

Учебные данные: Northwind (лицензия Ms-PL, текст в
`datasets/northwind/LICENSE-MS-PL.txt`), денормализованная выгрузка для нормальных форм
и SCD-лаборатория (снимки клиентов с «поздним» днём для backfill).

## Запуск

```bash
python3 -m venv --without-pip .venv && .venv/bin/python get-pip.py   # если нет ensurepip
.venv/bin/pip install -r requirements.txt

cp .env.example .env  # и заполнить (см. ниже)

.venv/bin/python scripts/migrate.py           # схема mts_training в PostgreSQL
MTS_DEMO_PASSWORD=... .venv/bin/python scripts/seed.py   # admin (с паролем) + student
.venv/bin/python scripts/load_northwind.py    # Northwind -> demo_northwind
.venv/bin/python scripts/load_northwind_wide.py          # выгрузка -> demo_northwind_wide
.venv/bin/python scripts/gen_scd.py            # снимки -> demo_scd
.venv/bin/python scripts/publish_skills.py     # скиллы (структура валидируется)

.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 4610
```

## Конфигурация и секреты

Все секреты и параметры окружения читаются из env-файла (по умолчанию
`~/.config/mts-chat-bot.env`, права 600; путь переопределяется `MTS_ENV_FILE`).
В репозитории секретов нет — см. `.env.example`:

| Переменная | Назначение |
|---|---|
| `OPENCODE_GO_API_KEY` | ключ подписки OpenCode Go (Bearer) |
| `SESSION_SECRET` | подпись cookie-сессий (без неё — временный ключ процесса) |
| `MTS_DB_DSN` | PostgreSQL; пароль libpq берёт из `~/.pgpass`, в DSN его нет |
| `MTS_ALLOWED_SCHEMAS` | allowlist схем для снимков каталога (только `information_schema`) |
| `MTS_BAN_SECONDS` | длительность бана за грубость (по умолчанию 30) |

Проверка на секреты перед публикацией: `git grep -inE '<pattern>'` по рабочему дереву
и `git rev-list --all` с grep по истории.

## Структура

```
app/          FastAPI: маршруты, конвейер хода, клиент OpenCode Go, SSE
skills/       навыки (единая структура, варианты заданий, критерии)
datasets/     Northwind + генераторы выгрузок и SCD
scripts/      миграции, seed, загрузка данных, публикация навыков
docs/         программа навыков (образовательные результаты → вопросы)
```

Подробные правила проекта и рецепт добавления скилла — `AGENTS.md`,
дидактическая программа — `docs/curriculum.md`.
