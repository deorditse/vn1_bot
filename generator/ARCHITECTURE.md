# Архитектура сервиса Generator

Документ описывает фактическую архитектуру каталога `generator`, точки входа,
основные сценарии выполнения и требования для переноса сервиса в другой проект.

## 1. Назначение

`generator` — Python/FastAPI-сервис для обработки фармацевтических инструкций и
генерации контента через LLM.

Сервис поддерживает четыре основных сценария:

1. Загрузка DOCX и преобразование документа в Markdown.
2. Преобразование сохранённого Markdown в HTML-инструкцию.
3. Генерация короткого AI-описания лекарственного или нелекарственного товара.
4. Пакетная генерация описаний из JSON либо XLS/XLSX с возвратом XLSX.

## 2. Технологический стек

Основной runtime:

```text
Python                  3.13 (Docker: 3.13.5-slim)
FastAPI                 HTTP API и OpenAPI
Uvicorn                 ASGI-сервер
Pydantic                входные/выходные модели и typed settings
Dynaconf + python-dotenv TOML-конфигурация и env overrides
LangChain               сообщения и единый интерфейс LLM
langchain-openai        OpenAI-совместимые chat models
LangGraph               Markdown → HTML workflow
HTTPX                   async HTTP, proxy и обращение к auth-service
Pandoc                  системная конвертация DOCX → Markdown
SQLite                  временное хранилище Markdown
openpyxl + xlrd         чтение XLS/XLSX и создание результата XLSX
SlowAPI                 rate limiting
PyYAML                  загрузка YAML-промптов
```

Сборка и эксплуатация:

```text
uv + uv.lock            установка и фиксация Python-зависимостей
Docker / Compose        production-контейнер и persistent volume
Ruff                    статическая проверка импортов
unittest/TestClient     автоматические тесты
```

LLM-провайдеры:

- OpenAI — основной рабочий провайдер, модель по умолчанию `gpt-4.1`;
- DeepSeek — реализован OpenAI-compatible адаптер, но текущими endpoints не
  вызывается;
- GigaChat — сохранён только закомментированный черновик и частью рабочего
  стека не является.

В сервисе нет PostgreSQL, Redis, Celery и отдельной очереди задач. Долгие
LLM-вызовы выполняются внутри HTTP-запроса. Конкретные минимальные версии
Python-пакетов зафиксированы в `pyproject.toml`, воспроизводимые версии — в
`uv.lock`. `Pydantic` и `langchain-core` используются напрямую, но сейчас
приходят транзитивно; при создании нового `pyproject.toml` их лучше объявить
явными зависимостями.

## 3. Общая схема

```text
Frontend
   │
   ▼
Nginx: /api/*
   │
   ▼
API Gateway :8000
   │  Авторизация и trusted user headers
   ▼
Generator :8010
   │
   ├── FastAPI routers
   ├── Application use cases
   ├── Domain contracts
   └── Infrastructure adapters
        ├── OpenAI / DeepSeek
        ├── Pandoc
        └── SQLite
```

Внутренний поток зависимостей:

```text
HTTP → API layer → Use Case → Domain contract → Infrastructure adapter
```

Между сервисами монорепозитория запрещены прямые Python-импорты. Gateway,
generator и auth-service взаимодействуют через HTTP.

## 4. Структура каталогов

```text
generator/
├── src/
│   ├── app/
│   │   ├── api/
│   │   │   ├── api.py
│   │   │   ├── errors.py
│   │   │   ├── routers/
│   │   │   │   └── generate.py
│   │   │   ├── schemas/
│   │   │   │   ├── generate.py
│   │   │   │   └── result.py
│   │   │   └── dependencies/
│   │   │       ├── gateway_auth.py
│   │   │       └── rate_limiting.py
│   │   ├── config/
│   │   │   ├── api_config.py
│   │   │   └── info.py
│   │   ├── policies/
│   │   │   ├── policies_loader.py
│   │   │   └── prompts/
│   │   ├── use_cases/
│   │   │   ├── ai_description/
│   │   │   │   ├── medicine.py
│   │   │   │   └── non_medicine.py
│   │   │   ├── docx_to_html_graph/
│   │   │   ├── generated_file_storage.py
│   │   │   └── generate_description.py
│   │   ├── run.py
│   │   └── version.py
│   ├── domain/
│   │   ├── auth.py
│   │   └── services/
│   │       ├── converter.py
│   │       └── generate.py
│   ├── infrastructure/
│   │   ├── converters/
│   │   │   └── docx_to_md_converter.py
│   │   ├── llm/
│   │   │   └── llm.py
│   │   └── debug/
│   │       └── observability.py
│   └── common/
│       ├── config/settings/
│       ├── logger/
│       ├── env.py
│       ├── enums.py
│       ├── errors.py
│       └── utils.py
├── tests/
├── docs/
├── .env.example
├── Dockerfile
├── docker-compose.yaml
├── Makefile
├── pyproject.toml
└── uv.lock
```

## 5. Ответственность слоёв

### `src/app/api`

HTTP-слой FastAPI:

- регистрирует endpoints;
- валидирует входные модели через Pydantic;
- получает текущего пользователя;
- применяет rate limiting;
- преобразует ошибки в единый HTTP-формат;
- вызывает application use cases.

Главный объект FastAPI находится в `src/app/api/api.py`.

### `src/app/use_cases`

Прикладные сценарии. Здесь находится orchestration бизнес-процессов:

- какой converter вызвать;
- какой prompt применить;
- какой LLM использовать;
- как сохранить или получить временный файл;
- как собрать итоговый XLSX или HTML.

Use case не должен самостоятельно читать секреты из файлов или реализовывать
HTTP-клиент внешнего сервиса.

### `src/domain`

Минимальный domain-слой:

- `User` и роли пользователя;
- `Converter` как `Protocol` для конвертации файла;
- `AiGenerator` как заготовка domain-контракта генератора.

### `src/infrastructure`

Реализация внешних интеграций:

- `DocxToMdConverter` запускает системный Pandoc;
- `LLMService` создаёт LangChain-клиенты OpenAI/DeepSeek;
- `observability.py` содержит опциональные средства наблюдаемости.

### `src/common`

Общая техническая инфраструктура сервиса:

- Dynaconf/Pydantic settings;
- получение переменных окружения;
- логирование;
- базовые исключения;
- enum и вспомогательные функции.

### `src/app/policies`

LLM-промпты и их загрузка. Большие инструкции не встраиваются в Python-код,
а хранятся отдельными Markdown/YAML-файлами.

## 6. HTTP API

### Внутренние endpoints Generator

| Метод и путь | Назначение |
|---|---|
| `POST /generate/file` | Загрузить DOCX, преобразовать в Markdown и вернуть `file_id` |
| `POST /generate/instruction` | Получить HTML-меню и HTML-контент по `file_id` |
| `POST /generate/ai_short_description` | Сгенерировать короткое AI-описание |
| `POST /generate-description` | Преобразовать JSON/XLS/XLSX в итоговый XLSX |

### Внешние пути через Nginx и API Gateway

```text
/api/generator/generate/file
/api/generator/generate/instruction
/api/generator/generate/ai_short_description
/api/generate-description
```

При прямом обращении к `localhost:8010` префикс `/api` не используется.

### Краткие API-контракты

```text
POST /generate/file
Content-Type: multipart/form-data
field: file=<DOCX>
response: {"file_id": "<uuid-hex>", "file_name": "instruction.docx"}

POST /generate/instruction
Content-Type: application/json
body: {"file_id": "<file_id>"}
response: {"html_menu": "...", "html_content": "..."}

POST /generate/ai_short_description
Content-Type: application/json
body: {
  "file_id": "<file_id>",                    # либо instruction_text
  "product_type": "medicine",                # либо non_medicine
  "non_medicine_category": "medical_device"  # обязательно для non_medicine
}
response: {"description": "..."}

POST /generate-description
Content-Type: application/json
body: {"id": "72128", "raw_description": "..."}
или multipart/form-data: file=<XLS/XLSX>
response: binary XLSX
```

Batch response содержит диагностические заголовки:

```text
X-VN1-Total-Rows
X-VN1-Success-Rows
X-VN1-Error-Rows
```

Все ошибки оборачиваются `src/app/api/errors.py` в общий JSON-контракт:

```json
{
  "success": false,
  "error": {
    "code": "validation_error",
    "message": "Request validation failed",
    "details": null
  },
  "request": {
    "id": "<x-request-id или сгенерированный UUID>",
    "method": "POST",
    "path": "/generate/file"
  },
  "service": "generator",
  "status": 422
}
```

В DEV для неожиданных исключений может добавляться очищенный `error.trace`.
OpenAI auth/rate-limit/network errors преобразуются соответственно в 502, 429
или 503. При `API_IS_READONLY=true` все `POST`, `PUT` и `DELETE` завершаются
ошибкой 503 до вызова endpoint.

## 7. Сценарий загрузки DOCX

```text
POST /generate/file
        │
        ▼
UploadFile.read()
        │
        ▼
UploadGeneratedFileUseCase
        │
        ▼
DocxToMdConverter
        │
        ▼
pandoc -t markdown_strict --wrap=none
        │
        ▼
normalize_markdown()
        │
        ▼
GeneratedFileStorage (SQLite)
        │
        ▼
{file_id, file_name}
```

Исходный DOCX постоянно не хранится. В SQLite сохраняется полученный Markdown.

## 8. Хранилище загруженных документов

`GeneratedFileStorage` использует SQLite.

Схема записи:

```text
file_id
owner_id
file_name
markdown
expires_at
```

Особенности:

- запись всегда привязана к пользователю через `owner_id`;
- у одного пользователя одновременно хранится одна активная запись;
- новая загрузка этого пользователя заменяет предыдущую;
- стандартный TTL равен `10800` секунд;
- просроченные строки удаляются при следующем `add()` или `get()`;
- используется SQLite WAL и `busy_timeout=5000`;
- в Docker база размещается в volume `generated_files`.

## 9. Генерация AI-описания лекарства

Реализация находится в:

```text
src/app/use_cases/ai_description/medicine.py
```

Поток:

```text
POST /generate/ai_short_description
        │
        ▼
GenerateFileRequest
        │
        ├── instruction_text
        │
        └── file_id → SQLite → Markdown
        │
        ▼
ShortDescriptionUseCase.generate_from_markdown()
        │
        ├── SystemMessage: generation/ai_information.yaml
        └── HumanMessage: Markdown инструкции
        │
        ▼
LLMService.openai()
        │
        ▼
GPT-4.1
        │
        ▼
normalize_generated_markdown()
        │
        ▼
{"description": "..."}
```

Запрос обязан содержать ровно один источник:

- `file_id`; или
- `instruction_text`.

Если `product_type=non_medicine`, обязательно передаётся категория:

```text
dietary_supplement
medical_nutrition
medical_device
hygiene
cosmetics
```

Для каждой категории используются отдельные prompt и input/output examples.

## 10. Генерация HTML-инструкции

Поток:

```text
file_id
   │
   ▼
SQLite → Markdown
   │
   ▼
LangGraph
   │
   ├── generate_content_html
   ├── validate_content_html
   └── generate_menu_html
   │
   ▼
{html_menu, html_content}
```

Граф находится в:

```text
src/app/use_cases/docx_to_html_graph/src/graph.py
```

Для LLM-нод настроен `RetryPolicy` с пятью попытками. Текущая функция
`validate_content_html` является заготовкой и фактически всегда возвращает
успешную валидацию.

## 11. Пакетная генерация XLSX

Endpoint `/generate-description` принимает один из вариантов:

1. JSON с `id` и `raw_description`.
2. XLS/XLSX с двумя колонками: идентификатор и сырая разметка.

Use case:

```text
src/app/use_cases/generate_description.py
```

Поток:

```text
JSON или XLS/XLSX
       │
       ▼
валидация размера и строк
       │
       ▼
асинхронная генерация, максимум 4 LLM-вызова одновременно
       │
       ├── до 3 попыток для каждой строки
       └── сохранение исходного порядка строк
       │
       ▼
XLSX с восемью сгенерированными полями
```

Ограничения:

- файл не больше 10 МБ;
- не больше 1000 строк;
- разметка одной строки не больше 100000 символов;
- общий объём разметки не больше 10000000 символов;
- rate limit endpoint — 5 запросов в минуту;
- ошибка одной строки не останавливает обработку остальных строк.

Этот сценарий использует отдельный секрет `OPENAI_DESCRIPTION_API_KEY`.

## 12. LLM-инфраструктура

`LLMService.openai()` создаёт `ChatOpenAI` со следующими значениями по умолчанию:

```text
model: gpt-4.1
max_tokens: 32000
HTTP timeout: 300 секунд
```

Прокси выбирается в таком порядке:

```text
PROXY
ALL_PROXY
HTTPS_PROXY
HTTP_PROXY
```

Также существует адаптер DeepSeek. Код GigaChat оставлен закомментированным.

## 13. Авторизация

### DEV

В `API_MODE=DEV` generator не проверяет Bearer-токен и возвращает встроенного
пользователя:

```text
id: dev-user
username: dev
roles: admin, vn1-user
```

### PROD

В production возможны два источника user context:

1. Trusted headers от API Gateway:
   - `X-VN1-User-Id`;
   - `X-VN1-Username`;
   - `X-VN1-User-Email`;
   - `X-VN1-User-Role`;
   - `X-VN1-User-Roles`.
2. Bearer-токен или cookie `vn1_access_token`, после чего generator вызывает
   `AUTH_CONTEXT_URL`.

Login и refresh в generator отсутствуют. Это ответственность auth-service и
API Gateway.

## 14. Конфигурация

Настройки собираются в следующем порядке:

```text
settings.toml
   ↓
settings.dev.toml или settings.prod.toml
   ↓
generator/.env и переменные окружения
```

Основные переменные:

```dotenv
API_MODE=DEV
API_PORT=8010
API_ROOT=/api
API_LOG_PATH=./logs
API_LOG_LEVEL=DEBUG
API_IS_READONLY=false

AUTH_CONTEXT_URL=http://localhost:8030/v1/auth/context
RATE_LIMIT_DEFAULT=5/minute

OPENAI_API_KEY=
OPENAI_DESCRIPTION_API_KEY=
DEEPSEEK_API_KEY=
GIGACHAT_API_KEY=

GENERATED_FILE_DB_PATH=./data/generated_files.sqlite3
GENERATED_FILE_TTL_SECONDS=10800

PROXY=
ALL_PROXY=
HTTP_PROXY=
HTTPS_PROXY=
```

`OPENAI_API_KEY` используется обычной генерацией, включая `medicine.py` и
Markdown → HTML.

`OPENAI_DESCRIPTION_API_KEY` используется пакетным endpoint
`/generate-description`.

`settings.py` вызывает `load_dotenv(..., override=True)`: значение из локального
`generator/.env` может перезаписать одноимённую переменную окружения процесса.
При переносе в окружение, где секреты инжектируются платформой, рекомендуется
изменить это на `override=False` либо вообще не размещать `.env` в production.

## 15. Локальный запуск

Требования:

- Python 3.13;
- `uv`;
- системный `pandoc`;
- API-ключ OpenAI для реальных LLM-запросов.

Запуск:

```bash
cd generator
cp .env.example .env
make run
```

По умолчанию:

```text
API:  http://localhost:8010
Docs: http://localhost:8010/docs
Mode: DEV
```

Фактическая команда из `Makefile`:

```bash
PYTHONPATH=src:../shared/python \
API_MODE=DEV \
API_PORT=8010 \
uv run python3 src/app/run.py
```

Production-like запуск:

```bash
make run-prod
```

Проверка кода:

```bash
make test
```

Она запускает:

```text
ruff check src
python -m compileall src
```

`make test` сейчас не запускает файлы из `tests/`. Полный локальный прогон:

```bash
PYTHONPATH=src:../shared/python \
uv run python -m unittest discover -s tests -p 'test_*.py'
```

В автономном проекте после переноса shared-пакетов в `src` часть
`PYTHONPATH=src:../shared/python` заменяется на `PYTHONPATH=src`.

## 16. Docker-запуск

Из корня текущего монорепозитория:

```bash
make prod
```

Пересборка только generator:

```bash
make restart SERVICE=backend-vn1
```

Контейнер запускает:

```bash
.venv/bin/uvicorn app.api.api:app \
  --host 0.0.0.0 \
  --port 8010
```

Docker-образ дополнительно устанавливает системный Pandoc.

Текущий `generator/docker-compose.yaml` является фрагментом общего Compose:

- `build.context` рассчитан на корень монорепозитория;
- `Dockerfile` копирует и `generator/`, и `shared/python/`;
- `depends_on: auth-service` ссылается на сервис из другого compose-файла;
- используется общая сеть с фиксированным именем `vn1`.

Для автономного запуска нужно изменить build context, перенести shared-пакеты,
добавить auth-service в новый Compose либо удалить `depends_on` и указать
доступный внешний `AUTH_CONTEXT_URL`.

## 17. Внешние зависимости и комплект для переноса

Простого копирования папки `generator` недостаточно. Проект импортирует два
shared-пакета из соседнего каталога:

```text
shared/python/vn1_markdown
shared/python/vn1_prompts
```

Они отвечают за:

- нормализацию сгенерированного Markdown;
- загрузку YAML/Markdown-промптов.

Для автономного проекта рекомендуется перенести их внутрь `src`:

```text
new-project/
├── src/
│   ├── app/
│   ├── common/
│   ├── domain/
│   ├── infrastructure/
│   ├── vn1_markdown/
│   └── vn1_prompts/
├── tests/
├── pyproject.toml
├── uv.lock
├── Dockerfile
├── docker-compose.yaml
├── Makefile
└── .env.example
```

После этого `../shared/python` можно удалить из `PYTHONPATH`.

### Обязательный комплект

Для переноса всей рабочей функциональности нужны:

```text
generator/src/                         весь runtime-код и все prompt-файлы
generator/tests/                       регрессионные тесты batch endpoint
generator/pyproject.toml               зависимости и настройки инструментов
generator/uv.lock                      воспроизводимое окружение
generator/.python-version              версия Python для локальной разработки
generator/.env.example                 шаблон переменных окружения
generator/Dockerfile                   основа production-образа
generator/docker-compose.yaml          service, network и SQLite volume
generator/Makefile                     команды запуска и проверки
shared/python/vn1_markdown/            нормализация ответа LLM
shared/python/vn1_prompts/              YAML prompt loader
```

Если новый репозиторий не использует общий каталог `shared/python`, два
shared-пакета следует перенести в `src/` и оставить их import names
`vn1_markdown` и `vn1_prompts`. Все содержимое
`src/app/policies/prompts/`, включая каталоги с русскими именами, обязательно:
пути к ним зашиты в use cases.

Не являются частью runtime и не нужны для базового переноса:

```text
generator/.env                         локальные секреты — создать заново
generator/data/, generator/logs/       runtime-данные
generator/.venv/, __pycache__/         локальное окружение и cache
generator/package-lock.json            Node.js runtime в generator отсутствует
generator/dump.sql                     текущим Python-кодом не используется
generator/docs/examples/               notebooks и демонстрационные артефакты
```

`docs/` можно перенести как справочный материал, но он не должен считаться
источником актуальных API-контрактов.

## 18. Dockerfile для автономного репозитория

Текущий Dockerfile использует корень монорепозитория как build context:

```dockerfile
COPY generator/pyproject.toml generator/uv.lock ./
COPY generator/src ./src
COPY shared/python /shared/python
```

После переноса shared-пакетов в `src` автономный вариант может выглядеть так:

```dockerfile
FROM python:3.13.5-slim

ARG PANDOC_VERSION=3.8
ARG TARGETARCH

RUN apt-get update && apt-get install -y \
    wget \
    ca-certificates \
    build-essential \
    clang \
    pkg-config \
 && case "${TARGETARCH}" in \
      amd64) PANDOC_ARCH=amd64 ;; \
      arm64) PANDOC_ARCH=arm64 ;; \
      *) echo "Unsupported architecture: ${TARGETARCH}" && exit 1 ;; \
    esac \
 && wget https://github.com/jgm/pandoc/releases/download/${PANDOC_VERSION}/pandoc-${PANDOC_VERSION}-1-${PANDOC_ARCH}.deb \
 && dpkg -i pandoc-${PANDOC_VERSION}-1-${PANDOC_ARCH}.deb \
 && rm pandoc-${PANDOC_VERSION}-1-${PANDOC_ARCH}.deb \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --no-dev

COPY src ./src
ENV PYTHONPATH=/app/src

CMD [".venv/bin/uvicorn", "app.api.api:app", "--host", "0.0.0.0", "--port", "8010"]
```

## 19. Порядок переноса в новый проект

1. Скопировать каталоги `app`, `domain`, `infrastructure` и `common`.
2. Перенести `vn1_markdown` и `vn1_prompts` внутрь нового `src` либо оформить
   их отдельным устанавливаемым пакетом.
3. Скопировать все prompt-файлы без изменения их относительных путей.
4. Перенести Pydantic/Dynaconf settings и подготовить `.env.example`.
5. Перенести зависимости из `pyproject.toml` и создать новый lock-файл.
6. Установить Pandoc локально и в Docker-образе.
7. Выбрать вариант авторизации: DEV user, собственный auth middleware или
   trusted headers от gateway.
8. Настроить путь SQLite и постоянный Docker volume.
9. Исправить Docker build context и `PYTHONPATH`.
10. Перенести тесты и проверить API-контракты.
11. Запустить `make test`.
12. Запустить сервис и проверить `/docs`.

## 20. Что не нужно переносить без проверки

### `langgraph.json`

В текущем файле есть опечатка `md_to_html_grapth`, а путь указывает на
отсутствующий файл `docx_to_html_grapth.py`. Обычный FastAPI-запуск не использует
этот конфиг. Он нужен только для отдельного запуска LangGraph tooling и перед
переносом должен быть исправлен.

### Старая документация

`docs/README.md` упоминает endpoint `/converter/docx`, которого в текущем router
нет. Ориентироваться следует на `src/app/api/routers/generate.py`.

### Неиспользуемые или незавершённые части

- `domain/services/generate.py` сейчас является заготовкой;
- `validate_content_html` пока не содержит реальной HTML-валидации;
- часть observability-кода опциональна;
- `api/schemas/result.py` не является основным форматом текущих HTTP-ответов.

## 21. Технические замечания

- В `pyproject.toml` версия проекта равна `1.1.0`, а в
  `src/app/version.py` указана `1.0.1`. В новом проекте лучше оставить один
  источник версии.
- Объект SQLite storage создаётся при импорте модуля, поэтому директория базы
  должна быть доступна на запись уже во время запуска приложения.
- Для короткого AI-описания router создаёт `DocxToMdConverter`, хотя при вызове
  `generate_from_markdown()` converter непосредственно не используется.
- Если новый сервис не будет работать за API Gateway, необходимо самостоятельно
  реализовать аутентификацию и ограничить доверенные `X-VN1-User-*` заголовки.
- Список CORS origins жёстко задан в `src/app/api/api.py`; домен нового frontend
  нужно добавить туда или вынести список в конфигурацию.
- `API_ROOT=/api` передаётся FastAPI как `root_path`, а не добавляется к путям
  router. Прямые endpoints остаются `/generate/*` и `/generate-description`.
- При горизонтальном масштабировании SQLite и локальный volume желательно
  заменить общим внешним хранилищем.

## 22. Минимальная проверка после переноса

```text
[ ] Python 3.13 выбран
[ ] uv sync завершается без ошибок
[ ] pandoc доступен в PATH
[ ] vn1_markdown импортируется
[ ] vn1_prompts импортируется
[ ] prompt-файлы присутствуют
[ ] каталог SQLite доступен на запись
[ ] OPENAI_API_KEY задан
[ ] OPENAI_DESCRIPTION_API_KEY задан при использовании batch endpoint
[ ] /docs открывается
[ ] POST /generate/file принимает DOCX
[ ] POST /generate/instruction возвращает HTML
[ ] POST /generate/ai_short_description возвращает description
[ ] POST /generate-description возвращает XLSX
[ ] make test проходит
[ ] unittest discover запускает и успешно завершает tests/
```
