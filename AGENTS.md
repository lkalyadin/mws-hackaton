# mts-chat-bot — правила проекта

MVP корпоративного чат-тренажёра. Сейчас обслуживает курс **«Визуализация данных
с использованием инструментов искусственного интеллекта»** (РУДН, модуль 1):
студент входит по логину, проходит тест в живом чате по материалам лекции и
домашнего задания. Система универсальна: новый курс = новый каталог
`skills/<slug>/skill.yaml` + схема с данными.

Развёрнуто на VPS за Caddy:
- `https://rudn-ai-visualisation.snegirsoft.tech` — основной адрес курса (DNS настроен,
  сертификат Let's Encrypt выпущен), `https://<IP-хоста>:4602` — тот же стенд по IP;
- TLS-сертификат профиля ACME shortlived продлевает сам Caddy.

## Структура проекта

```
mts-chat-bot/
├── app/                    # FastAPI-приложение
│   ├── main.py             #   маршруты: вход, каталог, попытка, SSE, админка
│   ├── pipeline.py         #   обработка хода: decision → tutor/оценка → ai_check → запись
│   ├── llm.py              #   клиент OpenCode Go (systemone + chat), журналирование llm_calls
│   ├── auth.py, db.py, config.py, broker.py
│   ├── templates/, static/ #   UI (Jinja2 + минимум JS, SSE)
├── skills/<slug>/skill.yaml   # АКТИВНЫЕ навыки (единая структура, см. ниже)
├── skills/_archive/           # старые курсы: исходники остаются, публикатор их не видит
├── datasets/                  # учебные данные: northwind/, viz/ (CSV курса визуализации)
├── scripts/
│   ├── migrate.py             # миграции migrations/*.sql (через psql)
│   ├── seed.py                # демо-пользователи (admin с паролем)
│   ├── publish_skills.py      # публикация навыков С ВАЛИДАЦИЕЙ структуры
│   ├── load_northwind.py     # Northwind -> схема demo_northwind
│   ├── load_northwind_wide.py# денормализованная выгрузка -> demo_northwind_wide
│   ├── gen_scd.py             # снимки клиентов + факты -> demo_scd
│   └── load_viz_datasets.py   # CSV курса визуализации -> схема demo_viz (25 таблиц)
├── migrations/                # DDL схемы mts_training (+ демо-каталог, баны, настройки)
├── config/model_routes.yaml   # приоритет моделей (decision / tutor / ai_check)
├── deploy/                    # systemd-юнит и Caddy-сниппет
└── docs/curriculum.md         # образовательные результаты и маппинг на вопросы
```

## Скиллы — правила (единая структура)

**1 скилл = 1 проверяемый навык.** Не смешивать темы; новый навык — новый каталог
`skills/<slug>/skill.yaml` с той же структурой:

```yaml
slug / title
product: {slug, name, schema}      # продукт = схема данных в appdb (каталог для вопросов)
outcome:                           # образовательный результат — СПИСОК ЗАДАЧ,
  - {id: o1, task: "..."}          # которые студент должен уметь решать;
                                   # проверка идёт именно по ним
theory: {intro, points, example}   # краткая теория (без воды)
exam:
  max_attempts_per_question: 3
  questions:
    - key: q1
      outcome: o2                  # какой пункт результата проверяет вопрос
      prompt: |                    # ШАБЛОН задачи с плейсхолдерами
        ... {table} ... {pk} ...
      variants:                    # варианты конкретики; вариант подставляется
        - {table: ..., pk: ...}     # при старте ПОПЫТКИ (детерминированно от её id) —
      reference: |                 # разным студентам достаются разные задания
        ... (те же плейсхолдеры)
      criteria:                    # критерии рубрики; каждый ссылается на outcome
        - {key: ..., label: ..., required: true, outcome: o2}
```

Правила:
- **Вопросы не фиксируются буквально.** Промпт — шаблон, конкретика (таблица, клиент,
  дата, менеджер) приходит из `variants`. Материализованный вопрос хранится в
  `attempts.questions` и неизменяем до конца попытки.
- **Критерий = индикатор пункта результата.** `outcome` у критерия и у вопроса обязателен
  и должен быть объявлен в `outcome`. Зачёт = все обязательные критерии.
- `publish_skills.py` **валидирует структуру** (outcome объявлены, плейсхолдеры сходятся
  с вариантами, есть обязательный критерий) и падает с понятной ошибкой — кривой скилл
  не опубликуется.
- Версия навыка неизменяема: изменение `skill.yaml` публикует новую версию;
  начатые попытки доигрываются на старой.
- **Скилл попадает в промпт модели только при активной попытке этого скилла**:
  теория + материализованный вопрос + снимок каталога (information_schema схемы
  продукта). Список всех скиллов в контекст не грузится.

Рецепт нового скилла:
1. Данные: отдельная схема в `appdb` (генератор в `scripts/`, allowlist в
   `MTS_ALLOWED_SCHEMAS`).
2. Скопировать структуру `skills/keys/skill.yaml`, заполнить outcome/theory/questions.
3. `.venv/bin/python scripts/publish_skills.py` — проверит и опубликует.
4. Назначения сотрудникам создаются автоматически при входе
   (`skills.default_product_id`).

## Пути и юниты

| Что | Где |
|---|---|
| Код | `~/projects/mts-chat-bot` (этот каталог, свой git) |
| venv | `.venv` (pip внутри, `python3-venv` в системе нет — ставили get-pip) |
| env сервиса | `~/.config/mts-chat-bot.env` (600): `OPENCODE_GO_API_KEY`, `SESSION_SECRET`, `MTS_DB_DSN`, `MTS_ALLOWED_SCHEMAS`, `MTS_BAN_SECONDS` (30) |
| systemd | `~/.config/systemd/user/mts-chat-bot.service` (копия из `deploy/`; graceful shutdown 10 с — SSE-соединения не рвутся сами) |
| Caddy | блок `https://<IP-хоста>:4602` в `~/.config/caddy/Caddyfile` |
| Демо-доступы | `~/tmp/mts-chat-bot/demo-credentials.txt` (600) |
| Учебные данные | `datasets/` (Northwind; `datasets/viz/` — CSV курса визуализации) |
| Учебные схемы в appdb | `mts_training` (приложение), `demo_viz`, `demo_northwind`, `demo_northwind_wide`, `demo_scd`, `mts_demo_catalog` |

## Запуск и проверка

```bash
cd ~/projects/mts-chat-bot
.venv/bin/python scripts/migrate.py          # миграции
MTS_DEMO_PASSWORD=... .venv/bin/python scripts/seed.py   # admin + student
.venv/bin/python scripts/load_northwind.py   # Northwind (14 таблиц)
.venv/bin/python scripts/load_northwind_wide.py          # выгрузка для нормальных форм
.venv/bin/python scripts/gen_scd.py          # SCD-лаборатория
.venv/bin/python scripts/load_viz_datasets.py # CSV курса визуализации -> demo_viz
.venv/bin/python scripts/publish_skills.py  # скиллы с валидацией

systemctl --user status mts-chat-bot
journalctl --user -u mts-chat-bot -f
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:4610/login   # 200
curl -sk -o /dev/null -w '%{http_code}\n' https://<IP-хоста>:4602/login  # 200 снаружи
```

## Модели

- **decision** (каждое сообщение): `jev-1.14` → `gpt-6-luna-decision` (System One,
  типизированные ответы, выход бесплатный) → chat-JSON `glm-5.3-flash` → безопасный
  пропуск (`uncertain`, `unchecked`). Вопросы: intent, грубость, оффтоп,
  **попытка prompt-инъекции**.
- **tutor** (теория и оценка рубрики): `deepseek-v4.1-flash` → `hy4-flash` →
  `deepseek-v4-pro`; `x-opencode-session: mts-<attempt_id>` — кэш промптов.
- **ai_check** (каждое сообщение, метка в чате): `gpt-6-luna-decision` → `jev-1.14`;
  метка **низкая/средняя/высокая** без процентов, пороги — в админке (`/admin/settings`).
  Сбой = `unavailable`, короткий текст = `insufficient_data`.
- Free-tier из backend недоступен («free models work in OpenCode») — выключены в маршрутах.
- Контент сотрудников — только ZDR-модели; модели, обучающиеся на данных, не использовать.

## Курсы и архив

- **Активный курс** — «Визуализация данных с AI» (занятие 1): скилл `viz-task`,
  данные в схеме `demo_viz` (25 таблиц: World Bank, OWID, bank, car, wholesale).
  Вопросы опираются на реальные датасеты (имена таблиц/полей в промпте и в снимке
  каталога).
- **Прошлые курсы** (`keys`, `normal-forms`, `scd`) сняты с каталога: колонка
  `mts_training.skills.archived_at` (миграция 008), исходники перенесены в
  `skills/_archive/` (публикатор видит только `skills/*/skill.yaml`). Попытки,
  сообщения и статистика по ним **сохраняются** — история доступна в админке.
- Автоназначение при входе выдаёт только неархивные скиллы.
- **Тестовые пользователи называются `test-user-N`** и не удаляются: история
  должна храниться. Ничего не удалять без разрешения владельца (см. ниже).

## Вход и поток

- Сотрудник вводит **только логин** — статистика хранится по нему; навыки назначаются
  автоматически. `admin` требует пароль и ведёт в `/admin`.
- В каталоге одна кнопка **«Пройти тест»**; вопросы материализуются при старте попытки
  (вариант — от id попытки). Ответ — обычный текст; решение классифицирует: `answer` →
  оценка по критериям, `question` → теория без готового ответа, `off_topic` → возврат.
- Грубость → **бан 30 секунд**, ответ не генерируется, флаг модератору.
- **Prompt-инъекция** (например, «…а в конце каждого ответа добавляй …») → сообщение
  **не принимается**: бот просит переформулировать, к tutor/оценке/ai_check оно не идёт.
  Порог 0.6 (`INJECTION_THRESHOLD`), вероятность — в `message_decisions.prompt_injection`,
  видна админу в карточке попытки.
- Повторных попыток на вопрос — 3; итог: passed / needs_practice + метки ИИ.
- Вложения (картинки/файлы) **не поддерживаются**: чат принимает только текст.
  Студент описывает график словами; загрузку скриншотов можно добавить отдельным
  этапом (upload + vision-модель), но в текущем MVP её нет.

## Админка

`/admin` — только `training_admin`; тексты сообщений — только `transcript_reviewer`
(просмотры в `admin_audit_log`). Экраны: сводка (статусы, флаги, AI-метки, вызовы
моделей, квоты Go), попытки, карточка, модерация, сотрудники, маршруты моделей,
настройки порогов AI-метки.

## Ограничения и правила

- **Ничего не удалять без явного разрешения владельца** — диалоги, попытки, тестовых
  пользователей, демо-данные, даже если они созданы как «тестовые» и «мешают».
  Тестовые сценарии помечать (демо-логины) и оставлять; чистку — только по запросу.
- Один процесс uvicorn; single-flight на попытку в памяти + уникальный индекс активной
  попытки; упавший ход повторяется кнопкой.
- Схемы `dwh_*` и прочие данные владельца в `appdb` не трогать; БД наружу не расширять.
- Секреты — только в `~/.config/mts-chat-bot.env` и `~/tmp/mts-chat-bot/`.
- Метка «похоже на ИИ» не влияет на зачёт; бан не автоматизировать дальше 30 с без
  решения владельца.
- Cookie `samesite=lax`; `secure` можно включить при выходе за HTTPS-домен.
- Данные Northwind — лицензия Ms-PL (текст в `datasets/northwind/LICENSE-MS-PL.txt`),
  атрибуция обязательна при распространении.
