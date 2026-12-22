---
name: ndfl-portal
description: Работа с проектом «НДФЛ-помощник» (репозиторий ndfl-portal, сайт https://vict63.ru/) — FastAPI-портал по НДФЛ: структура проекта, запуск и проверка сервиса, внесение изменений, обновление README, подготовка к публикации на GitHub. Использовать при любой задаче в этой папке: правка backend/frontend/чат-ботов, проверка ошибок, коммит и пуш.
---

# Проект «НДФЛ-помощник» (ndfl-portal)

Веб-портал по НДФЛ: лента новостей КонсультантПлюс, два чат-бота по НК РФ
(ст. 217 локально; ст. 210/224 через локальный детерминированный бот),
детерминированный калькулятор налога, раздел транскрипций видео.

- Репозиторий: https://github.com/VictoriaBMa/ndfl-portal (ветка `main`)
- Рабочий сайт: https://vict63.ru/ (deploy на VPS Beget, там отдельная копия `data/portal.db`)
- Локально: http://localhost:8000
- Стек: Python 3.10+ / FastAPI / SQLite / HTML+JS без фреймворков / Docker

## Структура (что где лежит)

| Путь | Что это |
|---|---|
| `backend/main.py` | FastAPI: lifespan (загрузка .env, init_db, планировщик новостей 21:00), раздача `frontend/`, статика `/assets` |
| `backend/config.py` | мини-загрузчик `.env` (работает и без Docker) |
| `backend/database.py` | SQLite `data/portal.db`, схема: news, news_days, transcriptions, chat_messages; `TRANSCRIPTS_DIR` |
| `backend/routers/news.py` | `/api/news`, `/api/news/fetch` (ручной запуск краулера), `/api/news/add` |
| `backend/routers/transcribe.py` | `/api/transcribe/inbox`, список транскрипций, `/api/transcribe/text/{id}`, `/api/transcribe/process` |
| `backend/routers/chat.py` | `/api/chat` (bot: "217" \| "rates" \| "all"), `/api/chat/calculate` |
| `chatbot/local_bot.py` | бот 1: полностью локальный поиск по выдержкам ст. 217 (папка `docs/1-й чат бот`) |
| `chatbot/rates_local_bot.py` | бот 2 как используется страницей: детерминированный «Маршрутизатор ставок» (ст. 210/224, базы `docs/2-й чат бот`) |
| `chatbot/rates_bot.py` | GLM-версия бота 2 через ИИ-шлюз — сохранена, но роутером НЕ используется |
| `chatbot/calculator.py` | калькулятор НДФЛ, прогрессивная шкала п. 1 ст. 224, `YEAR_LIMITS` по годам |
| `scraper/source.py` | краулер https://www.consultant.ru/legalnews/, ключевые слова НДФЛ/зарплата/МРОТ |
| `transcribe/worker.py` | планируемый конвейер ffmpeg + faster-whisper (файл с планом-докстрингом) |
| `frontend/index.html` | вся страница портала (tabs: Новости / Транскрипции / Чат) |
| `docs/` | базы знаний ботов и статьи НК — **нужны в рантайме**, их пути захардкожены в коде (русские имена папок!) |
| `inbox/`, `archive/`, `data/transcripts/` | видео на обработку / обработанные / готовые тексты |
| `2026-12-10-портал-ндфл-диалог-план.md` | исходный план проекта, статусы этапов |

## Запуск и проверка

Окружение Windows, venv уже в `.venv/`. В Git Bash:

```bash
# запуск сервера вручную (для проверки правок)
"C:/Users/Виктория/ndfl-portal/.venv/Scripts/python.exe" -m uvicorn backend.main:app --port 8000

# проверки «живости» (из другого терминала или после)
curl http://localhost:8000/api/health        # {"status":"ok"}
curl http://localhost:8000/api/news          # лента по дням
curl -X POST http://localhost:8000/api/chat -H "Content-Type: application/json" \
     -d '{"message":"НДФЛ с компенсации","bot":"217"}'
curl -X POST http://localhost:8000/api/chat/calculate -H "Content-Type: application/json" \
     -d '{"income":1000000,"year":2026}'     # прогрессивный расчёт
```

- Локальная копия базы: `data/portal.db` — она НЕ коммитится и отличается от VPS.
- `start.bat` — кнопка запуска для пользователя (отдельное окно + браузер); не редактировать без спроса.
- Docker: `docker compose up --build` (локальная проверка изоляции путей и volume `data`).

## Внесение изменений

1. Стиль кода — следовать существующему: русские докстринги-пояснения, комментарии «почему»,
   без лишних абстракций. Новые endpoints — по файлу на модуль в `backend/routers/`.
2. Инварианты:
   - Калькулятор — только детерминированный код (`chatbot/calculator.py`); языковая модель
     никогда не считает цифры, только объясняет норму.
   - `.env` с ключами никогда не коммитится; шаблон — `.env.example` (без секретов).
   - Пути к базам знаний в `docs/` захардкожены с русскими именами — при переименовании
     менять ссылки в `chatbot/local_bot.py` и `chatbot/rates_bot.py`.
   - Схему БД менять только в `backend/database.py` (`init_db`, CREATE IF NOT EXISTS).
   - Frontend один `index.html` — правки и API-вызовы там же; backend отдаёт его с no-cache.
3. База не входит в git; проверки с данными делать на копии или на read-only запросах.

## Проверка ошибок

```bash
# синтаксис всех модулей python
"C:/Users/Виктория/ndfl-portal/.venv/Scripts/python.exe" -m compileall -q backend chatbot scraper transcribe

# импорт приложения (ловит ошибки роутеров) + быстрый smoke-тест
"C:/Users/Виктория/ndfl-portal/.venv/Scripts/python.exe" -I -c "from backend.main import app; print(app.title)"
```

Тестов в проекте нет — минимум: compileall + импорт + поднятый сервер с curl-проверками
из раздела «Запуск». Задетые модули проверить точечно (краулер `scraper/source.py` —
только через `POST /api/news/fetch`, он стучится в живой сайт).

## Обновление README

`README.md` — лицо репозитория; править при изменении структуры, API, запуска, статусов.
Держать актуальными: таблицу структуры, таблицу API, раздел «Запуск», таблицу статусов
этапов внизу. Адрес рабочей площадки — **https://vict63.ru/** (в шапке и в «Запуск»);
localhost:8000 — только как локальная копия для разработки.

## Публикация (коммит и пуш)

1. `git status` + `git diff --staged` — убедиться, что не попадают:
   `.env`, `data/*.db`, `*.zip`, `*.mp4`, случайно скачанные изображения.
2. Коммит: сообщение по-русски, суть одним предложением в заголовке.
   В конце тела коммита — строка:
   `Co-Authored-By: Claude Code <noreply@anthropic.com>`
3. Пуш: `git push` (ветка `main`, она же default на GitHub). Поле Website репозитория —
   `https://vict63.ru/` (не менять на localhost).
4. Изменения, влияющие на README/структуру/этапы, пушить вместе с правкой README.
