# Архитектура frontend-приложения VN1

Документ описывает фактическую архитектуру каталога `frontend`, принятые
архитектурные решения, пользовательские потоки, интеграцию с backend и порядок
переноса приложения в другой проект.

## 1. Назначение приложения

`frontend` — одностраничное web-приложение для следующих сценариев:

1. Авторизация пользователя.
2. Загрузка DOCX и генерация HTML-инструкции.
3. Генерация краткого AI-описания лекарства или нелекарственного товара.
4. Пакетная генерация товарных описаний из XLS/XLSX или формы.
5. Переход к базе знаний через Telegram-бота.

Приложение не содержит backend business logic и не обращается к `generator`
напрямую. Все обычные backend-запросы идут через API Gateway.

## 2. Технологический стек

```text
React                   19.2
TypeScript              5.9, strict mode
Vite                    7.2
React Router            7.18
Redux Toolkit           2.12
RTK Query               2.12
Ant Design              6.4
Less + CSS Modules
lucide-react            иконки
react-markdown          Markdown rendering
npm + package-lock.json
Node.js                 22 в Docker
Nginx                   production static server
```

## 3. Общая схема системы

```text
Browser
   │
   ├── /                 → frontend static SPA
   ├── /auth/*           → auth-service
   └── /api/*            → api-gateway
                              │
                              ├── generator
                              ├── skills
                              └── другие backend-сервисы
```

Production routing:

```text
Frontend
   │
   ▼
Root Nginx
   ├── /              → frontend:80
   ├── /api/*         → api-gateway:8000
   └── /auth/*        → auth-service:8030/v1/auth/*
```

Development routing:

```text
Vite :5173
   ├── /api/*  → http://localhost:8000/*
   └── /auth/* → http://localhost:8030/v1/auth/*
```

## 4. Основное архитектурное решение

Код организован по упрощённой Feature-Sliced архитектуре:

```text
app → pages → widgets → features → entities → shared
```

Фактически слой `entities` сейчас отсутствует, потому что в проекте пока нет
достаточного количества переиспользуемых доменных сущностей.

Правила зависимостей:

- `shared` не импортирует верхние слои;
- `features` не зависит от `pages`;
- `pages` собирает полный пользовательский сценарий;
- `app` инициализирует providers, routing, layout и глобальные стили;
- повторно используемый API и UI располагаются в `shared`;
- импорты между слоями выполняются через aliases;
- public API slice оформляется через `index.ts`.

Aliases:

```text
@app       → src/app
@pages     → src/pages
@features  → src/features
@widgets   → src/widgets
@shared    → src/shared
```

## 5. Структура проекта

```text
frontend/
├── src/
│   ├── app/
│   │   ├── main.tsx
│   │   ├── layout/
│   │   │   ├── AppLayout.tsx
│   │   │   └── AppDrawer.tsx
│   │   ├── providers/
│   │   │   ├── StoreProvider.tsx
│   │   │   ├── store.ts
│   │   │   ├── StateSchema.ts
│   │   │   └── createReducerManager.ts
│   │   ├── router/
│   │   │   ├── AppRouter.tsx
│   │   │   ├── RequireAuth.tsx
│   │   │   └── config/routeConfig.tsx
│   │   └── styles/
│   │       ├── theme.ts
│   │       └── global.less
│   ├── pages/
│   │   ├── login/
│   │   ├── instruction/
│   │   ├── descriptionGenerator/
│   │   └── knowledgeBase/
│   ├── features/
│   │   └── auth/
│   ├── widgets/
│   │   ├── Page/
│   │   └── page-loader/
│   └── shared/
│       ├── api/
│       ├── assets/
│       ├── const/
│       ├── lib/
│       ├── types/
│       └── ui/
├── public/
├── docs/
├── .env.example
├── Dockerfile
├── docker-compose.yaml
├── Makefile
├── index.html
├── package.json
├── package-lock.json
├── tsconfig.json
└── vite.config.ts
```

## 6. Инициализация приложения

Точка входа:

```text
src/app/main.tsx
```

Иерархия providers:

```text
React.StrictMode
   └── Ant Design ConfigProvider
       └── Redux StoreProvider
           └── BrowserRouter
               └── AuthProvider
                   └── AppRouter
```

До render вызывается `applyAppDesignTokens()`, которая переносит design tokens
в CSS custom properties.

Архитектурное решение: глобальные providers подключаются только в `app`, а
страницы получают готовый контекст и не инициализируют инфраструктуру повторно.

## 7. Routing

Маршруты централизованы в:

```text
src/app/router/config/routeConfig.tsx
```

Активные маршруты:

| Route | Страница | Защищён |
|---|---|---|
| `/login` | LoginPage | нет |
| `/instruction` | InstructionPage | да |
| `/description-generator` | DescriptionGeneratorPage | да |
| `/knowledge-base` | KnowledgeBasePage | да |
| `/` | redirect на `/instruction` | да |
| `*` | redirect на `/instruction` | да |

Все route-level страницы загружаются через `React.lazy()`. `AppRouter` оборачивает
их в `Suspense` с общим `PageLoader`.

Защита маршрутов реализована единым компонентом `RequireAuth`.

`AppLayout` содержит:

- верхний заголовок текущей страницы;
- боковой Drawer с навигацией;
- профиль и logout;
- `<Outlet />` для текущей страницы.

Для корректного прямого перехода на SPA route production Nginx обязан возвращать
`index.html` при 404 frontend-сервера.

## 8. Авторизация

Авторизация реализована как feature:

```text
src/features/auth/
├── api/
│   ├── authApi.ts
│   └── types.ts
└── model/
    └── AuthProvider.tsx
```

Источник истины — `AuthProvider` и профиль пользователя, полученный через
`GET /auth/me`.

Токены в localStorage не сохраняются. Browser отправляет auth cookies благодаря:

```text
credentials: include
```

Основные endpoints:

```text
POST /auth/login
POST /auth/logout
POST /auth/refresh
GET  /auth/me
```

### Production auth flow

```text
App startup
   │
   ▼
AuthProvider.loadProfile()
   │
   ▼
GET /auth/me
   │
   ├── success → user → protected application
   └── failure → user=null → /login
```

### Автоматический refresh

Все обычные RTK Query запросы проходят через `baseQueryWithReauth`:

```text
API request
   │
   ├── success → вернуть результат
   │
   └── 401
       │
       ▼
       POST /auth/refresh
       │
       ├── success → повторить исходный запрос
       └── failure → POST /auth/logout
                     + event vn1:auth-required
                     + AuthProvider очищает user
```

Событие `vn1:auth-required` связывает низкоуровневый API layer и AuthProvider,
не создавая обратной зависимости `shared → features`.

### DEV auth

При `import.meta.env.DEV` используется локальный пользователь `dev-user`, а
`RequireAuth` пропускает пользователя без backend-проверки.

DEV logout сохраняет флаг `vn1:dev-auth-logged-out` в `sessionStorage` и очищает
RTK Query cache. Guard при этом всё равно остаётся отключённым в dev mode.

## 9. API layer

Единая база RTK Query:

```text
src/shared/api/baseApi/baseApi.ts
```

Конфигурация:

```text
reducerPath: api
baseQuery: baseQueryWithReauth
tagTypes:
  - USER_INFO
  - INSTRUCTION
```

Каждый feature/page добавляет свои endpoints через `injectEndpoints()`:

```text
baseApiSlice
   ├── authApi
   ├── instructionApi
   └── descriptionGeneratorApi
```

Архитектурное решение: не создавать отдельный Redux store или отдельный API
client для каждой страницы. Все REST-запросы используют одну RTK Query base API.

Исключение — streaming API. Для SSE используется нативный `fetch`, потому что
необходимо напрямую читать `ReadableStream` и обрабатывать фрагменты ответа.

## 10. Redux и локальное состояние

Глобальный Redux store сейчас хранит только RTK Query state:

```text
StateSchema
└── api
```

UI-состояние страниц хранится локально через `useState`, `useMemo`, `useRef` и
специализированные hooks.

Это означает:

- server state и REST mutations находятся в RTK Query;
- состояние формы и workflow находится рядом со страницей;
- auth profile находится в React Context;
- настройки интерфейса выборочно сохраняются в browser storage.

В проекте есть `createReducerManager` и `DynamicModuleLoader` для динамического
подключения Redux reducers, но сейчас ни одна страница не подключает собственный
reducer. Эта инфраструктура является подготовленной точкой расширения.

## 11. Страница генерации инструкции

Основная модель сценария:

```text
src/pages/instruction/model/useInstructionGenerator.ts
```

Пользователь может выбрать источник:

1. DOCX-файл.
2. Текст инструкции.
3. XLS/XLSX-файл для пакетной генерации описаний.

Для DOCX доступны:

- HTML-инструкция;
- AI-описание;
- оба результата последовательно.

Для текста доступно только AI-описание.

### Полный DOCX flow

```text
Пользователь выбирает DOCX
       │
       ▼
POST /api/generator/generate/file
       │
       ▼
file_id
       │
       ├── POST /api/generator/generate/instruction
       │       └── html_menu + html_content
       │
       └── POST /api/generator/generate/ai_short_description
               └── description
```

Если выбраны оба результата, запросы выполняются последовательно:

```text
upload → HTML generation → AI description generation
```

Они не выполняются параллельно.

### Text flow

```text
instruction_text
       │
       ▼
POST /api/generator/generate/ai_short_description
       │
       ▼
description
```

### Excel batch flow на странице инструкций

```text
XLS/XLSX без заголовка: id | разметка | нужен рецепт (Да/Нет) + тип товара
       │
       ▼
POST /api/generator/description-batches
       │
       ├── GET  /api/generator/description-batches/{job_id} (polling)
       ├── POST /api/generator/description-batches/{job_id}/cancel
       └── GET  /api/generator/description-batches/{job_id}/result
```

Состояние Excel-сценария изолировано в
`src/pages/instruction/model/useExcelDescriptionGenerator.ts`: выбранный файл,
тип товара, job status/counters, polling, stop, reset и скачивание результата.
Ограничения UI: один XLS/XLSX до 10 МБ и без строки заголовков; backend проверяет
лимит до 1000 строк и фиксированный порядок колонок: `id`, сырая разметка,
признак рецепта `Да`/`Нет`.
DOCX/Текст продолжают использовать `useInstructionGenerator` и старые endpoints.

### Состояния workflow

Hook хранит:

- выбранный файл;
- полученный `fileId`;
- введённый текст;
- выбранный режим ввода;
- настройки генерации;
- HTML-результат;
- AI-описание;
- loading/error/cancel state;
- состояние кнопки копирования.

RTK Query mutation promise сохраняется в `activeRequestRef`, поэтому текущий
запрос можно отменить через `.abort()`.

### Persistent preferences

```text
localStorage: vn1:generation-options
localStorage: vn1:instruction-input-mode
```

В storage сохраняются только настройки интерфейса, а не документы, результаты
или auth tokens.

## 12. Страница пакетной генерации описаний

Route:

```text
/description-generator
```

Входные варианты:

1. XLS/XLSX-файл.
2. Форма с `id` и `raw_description`.

Поток:

```text
XLS/XLSX или форма
       │
       ▼
POST /api/generate-description
       │
       ▼
XLSX Blob + report headers
       │
       ▼
автоматическое скачивание generated-descriptions.xlsx
```

Frontend проверяет:

- расширение `.xls` или `.xlsx`;
- размер файла не больше 10 МБ;
- `id` заполнен и не длиннее 128 символов;
- `raw_description` заполнен и не длиннее 100000 символов.

Статистика результата читается из headers:

```text
X-VN1-Total-Rows
X-VN1-Error-Rows
X-VN1-Success-Rows
```

Response обрабатывается как `Blob`, URL создаётся через `URL.createObjectURL`,
после скачивания вызывается `URL.revokeObjectURL`.

Текущий запрос можно остановить вызовом `.abort()` у RTK Query mutation.

## 13. Страница базы знаний

Текущий активный `KnowledgeBasePage` является заглушкой и предлагает перейти в:

```text
https://t.me/tabletka_search_bot
```

В том же файле сохранён, но не экспортируется `LegacyKnowledgeBasePage`.

Legacy-реализация содержит:

- загрузку списка skills через `GET /api/skills/available`;
- отправку вопроса через `POST /api/chat/stream`;
- чтение SSE через `ReadableStream`;
- накопление streaming response fragments;
- отображение thinking steps;
- выбор orchestrator/direct skill;
- настройки balanced/deep search;
- отмену запроса через `AbortController`;
- сохранение настроек в `localStorage`.

Legacy storage key:

```text
vn1:knowledge-base-chat-settings
```

При переносе нужно выбрать одно из решений:

1. Оставить Telegram-заглушку и удалить legacy-код.
2. Вернуть SSE-интерфейс, сделав `LegacyKnowledgeBasePage` активной страницей.
3. Перенести legacy-клиент в отдельный feature/service вместе с backend-контрактом.

Не следует считать SSE-чат активной функцией текущего интерфейса.

## 14. SSE architecture

Сохранённая legacy-реализация использует собственный parser:

```text
src/pages/knowledgeBase/model/sse.ts
```

Поток:

```text
fetch POST /api/chat/stream
       │
       ▼
response.body.getReader()
       │
       ▼
TextDecoder
       │
       ▼
buffer → parseSseMessages()
       │
       ├── fragment → update content/thinking
       └── event=set → final message
```

Parser:

- нормализует CRLF;
- разделяет события по пустой строке;
- поддерживает многострочные `data:`;
- пытается распарсить JSON;
- сохраняет незавершённый хвост buffer до следующего chunk.

## 15. UI architecture

Основной UI kit — Ant Design. Поверх него проект содержит небольшую библиотеку
собственных primitives:

```text
src/shared/ui/
├── AnimatedLoader
├── Box
├── Card
├── Flex / HStack / VStack
├── MarkdownPreview
├── Skeleton
└── TablePreview
```

Правило размещения:

- generic reusable primitive → `shared/ui`;
- композиционный блок приложения → `widgets`;
- UI конкретного сценария → внутри соответствующей `page` или `feature`.

Иконки берутся из `lucide-react`.

Markdown отображается через `react-markdown` без подключения raw HTML plugin.

## 16. Styling и design tokens

Используются два связанных механизма:

1. Ant Design theme tokens.
2. CSS variables `--app-*`.

Источник токенов:

```text
src/app/styles/theme.ts
```

`applyAppDesignTokens()` создаёт CSS variables, а `appTheme` передаётся в Ant
Design `ConfigProvider`. Это позволяет использовать одинаковые цвета и размеры
в Ant-компонентах и Less modules.

Стили компонентов располагаются рядом с компонентами:

```text
Component.tsx
Component.module.less
```

Глобальные правила ограничены reset, typography, body/root и базовыми element
styles в `src/app/styles/global.less`.

Spacing constants находятся в:

```text
src/shared/ui/styles/spacing.less
```

## 17. Environment configuration

Исходные значения:

```dotenv
API_BASE_URL=/api
AUTH_BASE_URL=/auth
DEV_PROXY_API_TARGET=http://localhost:8000
DEV_PROXY_AUTH_TARGET=http://localhost:8030
```

`vite.config.ts` объединяет:

```text
.env.example
   ↓ overridden by
.env.<mode> / process environment loaded by Vite
```

Значения превращаются в compile-time constants:

```text
__API_BASE_URL__
__AUTH_BASE_URL__
```

Типы constants объявлены в `src/vite-env.d.ts`.

Архитектурное решение: браузер использует same-origin относительные пути `/api`
и `/auth`, поэтому frontend не знает внутренних Docker hostnames.

## 18. Важная особенность build-time config

Frontend собирается в статические JS/CSS-файлы. Следовательно:

```text
API_BASE_URL и AUTH_BASE_URL читаются во время npm run build,
а не во время запуска Nginx-контейнера.
```

Текущий `docker-compose.yaml` передаёт эти значения как runtime environment
контейнера `frontend`, но стандартный Nginx уже не может изменить собранный JS.
Фактически build использует значения из `.env.example`, то есть `/api` и `/auth`.

При переносе нужно выбрать одно решение:

1. Оставить same-origin `/api` и `/auth` и не передавать runtime env.
2. Передавать значения как Docker `build.args` и использовать `ARG/ENV` до
   `npm run build`.
3. Реализовать runtime config, например `/config.js`, который генерируется при
   старте контейнера.

Для текущей схемы same-origin первый вариант является самым простым.

## 19. Локальный запуск

Требования:

- Node.js, совместимый с Vite 7;
- npm;
- запущенные API Gateway и auth-service для production-like auth/API flow.

Команда:

```bash
cd frontend
make run
```

Она выполняет:

```bash
npm install
npm run dev
```

Приложение:

```text
http://localhost:5173
```

Vite автоматически проксирует `/api` и `/auth`.

В dev mode auth bypass активен, поэтому backend auth не обязателен для открытия
защищённых страниц. Для реальной генерации API Gateway и downstream services всё
равно должны быть доступны.

## 20. Production build

```bash
npm run build
```

Команда выполняет:

```text
tsc --noEmit
vite build
```

Результат создаётся в:

```text
dist/
```

Локальный preview:

```bash
make run-prod
```

## 21. Docker deployment

Dockerfile является multi-stage build:

```text
node:22-alpine
   │
   ├── npm install
   └── npm run build
        │
        ▼
nginx:1.27-alpine
   │
   └── /usr/share/nginx/html
```

Из корня монорепозитория:

```bash
make prod
```

Только frontend:

```bash
make restart SERVICE=frontend
```

Внутренний frontend-контейнер слушает порт `80`, а внешний доступ организует
корневой Nginx.

## 22. Перенос в автономный проект

Рекомендуемая структура:

```text
new-frontend/
├── src/
│   ├── app/
│   ├── pages/
│   ├── widgets/
│   ├── features/
│   ├── entities/
│   └── shared/
├── public/
├── docs/
├── .env.example
├── Dockerfile
├── nginx.conf
├── package.json
├── package-lock.json
├── tsconfig.json
├── vite.config.ts
└── index.html
```

Обязательные части:

- `src/app/main.tsx` и provider hierarchy;
- router config и `RequireAuth`;
- `features/auth`;
- shared RTK Query base API;
- API contracts нужных страниц;
- design tokens, global styles и shared UI;
- Vite aliases одновременно в `vite.config.ts` и `tsconfig.json`;
- public assets;
- SPA fallback в production web server.

## 23. Порядок переноса

1. Скопировать `src`, `public`, `index.html` и package files.
2. Сохранить aliases в Vite и TypeScript.
3. Выбрать публичные API prefixes.
4. Настроить dev proxy.
5. Решить, нужен ли текущий cookie auth flow.
6. Если auth меняется, адаптировать `AuthProvider`, `RequireAuth` и
   `baseQueryWithReauth` вместе.
7. Настроить production reverse proxy и SPA fallback.
8. Выбрать build-time либо runtime frontend config.
9. Оставить только нужные routes/pages.
10. Решить судьбу legacy knowledge-base SSE-кода.
11. Сверить frontend request/response types с новым backend.
12. Запустить production build.
13. Проверить каждый route прямым открытием и browser refresh.
14. Проверить login, refresh, logout и обработку 401.
15. Проверить загрузку файлов, cancel и скачивание Blob.

## 24. Как добавить новую страницу

```text
src/pages/newPage/
├── api/
│   ├── newPageApi.ts
│   └── types.ts
├── model/
│   ├── types.ts
│   └── useNewPage.ts
├── lib/
├── ui/
│   ├── NewPage.tsx
│   ├── NewPage.async.tsx
│   └── NewPage.module.less
└── index.ts
```

Порядок:

1. Описать backend contract.
2. Добавить request/response types.
3. Добавить endpoint через `baseApiSlice.injectEndpoints()`.
4. Поместить workflow state в hook или model.
5. Собрать UI из Ant Design и shared primitives.
6. Добавить lazy public export.
7. Зарегистрировать route в `routeConfig`.
8. Добавить nav metadata при необходимости.
9. Реализовать loading/error/empty/success/cancel states.
10. Проверить responsive layout и production build.

## 25. Как добавить новый API endpoint

REST endpoint:

```typescript
export const featureApi = baseApiSlice.injectEndpoints({
  endpoints: (builder) => ({
    action: builder.mutation<ResponseType, RequestType>({
      query: (body) => ({
        url: '/feature/action',
        method: 'POST',
        body,
      }),
    }),
  }),
});
```

Правила:

- endpoint path задаётся относительно `__API_BASE_URL__`;
- auth cookies добавляются централизованно;
- 401 обрабатывается централизованно;
- UI не показывает raw backend stack trace;
- request/response types находятся рядом с API slice;
- streaming endpoint использует отдельный `fetch` + `AbortController`.

## 26. Что можно переносить выборочно

Если нужен только генератор инструкций, достаточно перенести:

```text
app/
features/auth/
pages/instruction/
widgets/
shared/
```

Если нужен только генератор XLSX:

```text
app/
features/auth/
pages/descriptionGenerator/
widgets/
shared/
```

При удалении страницы необходимо также удалить:

- route config entry;
- nav entry;
- page public export;
- неиспользуемые API endpoints и styles;
- связанные assets и dependencies, если они больше нигде не нужны.

## 27. Текущие ограничения и технический долг

### Test pipeline

Frontend использует Vitest + Testing Library для focused component/hook tests:

```bash
npm test
```

Production quality gate:

```bash
npm test
npm run build
```

`npm run build` выполняет TypeScript check и Vite production build.

### Refresh race

`baseQueryWithReauth` не содержит mutex. Несколько параллельных запросов с 401
могут одновременно вызвать `/auth/refresh`. При переносе в приложение с большим
количеством параллельных запросов следует добавить single-flight/mutex refresh.

### Runtime environment контейнера

Runtime `API_BASE_URL` и `AUTH_BASE_URL` из Compose не изменяют уже собранный JS.
Нужно использовать build args или runtime config.

### Dynamic reducers пока не используются

Reducer manager добавляет сложность, но текущий store содержит только RTK Query.
При переносе можно:

- сохранить его как точку расширения; или
- удалить manager и использовать обычный `configureStore`, пока feature reducers
  действительно не понадобятся.

### Knowledge base legacy code

В production UI активна Telegram-заглушка, но старый SSE-код всё ещё находится в
bundle source tree. Нужно явно решить, восстанавливать его или удалять.

### BASE_HREF не завершён

Dockerfile содержит `BASE_HREF`, но Vite `base` и `BrowserRouter basename` не
настроены. Для deployment в subpath одного копирования файлов в подпапку Nginx
недостаточно.

### Нет error boundary

На уровне приложения нет React Error Boundary. Необработанная render error может
сломать всё SPA до перезагрузки.

### Нет централизованной нормализации всех ошибок

Instruction и description pages содержат собственные функции извлечения
сообщений backend. При росте приложения имеет смысл вынести общий error mapper в
`shared/api`.

## 28. Архитектурные решения для сохранения

При переносе рекомендуется сохранить следующие решения:

1. Frontend обращается только к публичным `/api` и `/auth` prefixes.
2. Generator и другие сервисы скрыты за API Gateway.
3. Auth tokens не хранятся в localStorage.
4. Все REST endpoints расширяют одну RTK Query base API.
5. Streaming обрабатывается отдельно через fetch/ReadableStream.
6. Маршруты и navigation metadata описаны централизованно.
7. Route pages загружаются лениво.
8. Server state отделён от локального UI state.
9. Design tokens являются общими для Ant Design и Less.
10. Page-specific код не переносится в `shared` без реального переиспользования.
11. Async workflows имеют loading, error, success и cancel состояния.
12. Файлы и результаты генерации не сохраняются в browser storage.

## 29. Рекомендуемые улучшения в новом проекте

1. Использовать `npm ci` в CI/Docker вместо `npm install`.
2. Добавить ESLint и script `npm run lint`.
3. Добавить unit tests для SSE parser и model hooks.
4. Добавить Playwright smoke tests для login и генераторов.
5. Добавить mutex для token refresh.
6. Добавить app-level Error Boundary.
7. Вынести normalizer backend errors в `shared/api`.
8. Добавить runtime config, если адрес API должен меняться без пересборки.
9. Удалить DynamicModuleLoader, если feature reducers не планируются.
10. Удалить legacy Knowledge Base либо сделать её отдельной активной feature.

## 30. Минимальная проверка после переноса

```text
[ ] npm ci завершается без ошибок
[ ] npm run build завершается без ошибок
[ ] Vite aliases разрешаются
[ ] / открывает приложение
[ ] /instruction открывается напрямую
[ ] refresh страницы на /description-generator не возвращает Nginx 404
[ ] /login работает в production mode
[ ] cookies отправляются с credentials=include
[ ] 401 вызывает refresh и retry
[ ] неуспешный refresh очищает auth state
[ ] logout очищает RTK Query cache
[ ] DOCX загружается через gateway
[ ] HTML-инструкция отображается
[ ] AI-описание отображается как Markdown
[ ] XLS/XLSX отправляется и результат скачивается
[ ] cancel прерывает активный запрос
[ ] API URL не содержит внутренние Docker hostnames
[ ] responsive layout проверен на mobile и desktop
[ ] production container отдаёт assets и SPA fallback
```
