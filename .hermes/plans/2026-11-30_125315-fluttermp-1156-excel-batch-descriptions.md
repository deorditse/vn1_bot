# FLUTTERMP-1156 Excel Batch Descriptions Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** Добавить на страницу «Инструкции» Excel-режим: принять headerless XLSX до 1000 товаров, показать прогресс и остановку, затем скачать совместимый с админкой XLSX с успешными строками и отдельным листом ошибок, не изменив поведение DOCX/Текст.

**Architecture:** Использовать уже существующий backend-контур `DescriptionGenerationUseCase` как основу, но вынести пакетную обработку из одного долгого HTTP-запроса в асинхронную job-модель. Вход, состояние job, результаты строк и ошибки хранить в SQLite с owner-scoping и TTL; frontend запускает job, опрашивает статус, вызывает stop и скачивает итоговый файл. Генерация выполняется с ограниченной конкуренцией, результаты фиксируются по строкам, а порядок успешных строк восстанавливается по исходному номеру строки.

**Tech Stack:** FastAPI, Python 3.13, asyncio, SQLite, openpyxl, LangChain/OpenAI-compatible LLM, React 19, TypeScript, RTK Query, Ant Design.

---

## 1. Подтвержденный текущий контекст

- Целевой репозиторий: `/Users/dmitrijdeordice/Developer/Git_all_repositories/apteka/vn1_bot`, ветка `main`.
- Рабочее дерево уже содержит пользовательские изменения: `generator/docs/examples/llm_test.ipynb`, `generator/pyproject.toml`, `generator/uv.lock`, а также untracked `frontend/ARCHITECTURE.md` и `generator/ARCHITECTURE.md`. Их нельзя откатывать или перезаписывать.
- Backend уже умеет читать XLS/XLSX и формировать XLSX через `generator/src/app/use_cases/generate_description.py`, но текущий endpoint:
  - работает одним долгим запросом;
  - не дает прогресс;
  - не поддерживает остановку;
  - считает пустую строку ошибкой всего файла;
  - записывает ошибку генерации прямо в основной лист;
  - не читает колонку C с рецептурностью;
  - не принимает тип товара;
  - не создает лист `Ошибки`.
- Generic proxy API Gateway уже пропускает `/generator/generate/...`, поэтому отдельный gateway endpoint для job API не требуется. Нужны только regression tests, если контракт proxy затрагивается.
- В frontend режимы сейчас называются `file` (DOCX) и `text`; текущая отмена прерывает только один RTK Query request.
- Входной пример — активный лист без заголовка, колонки A/B/C: `id`, сырая служебная строка инструкции, `Да`/`Нет`.
- Файл-шаблон содержит первый лист `Шаблон` и 9 колонок. В приложенном файле фактический заголовок седьмой колонки — `С чем сочетается?`.

## 2. Решения, которые план предлагает зафиксировать

1. **Job API вместо одного синхронного запроса.** Иначе невозможно надежно показать реальный `N из M`, остановить пакет и скачать частичный результат.
2. **SQLite + in-process worker без Redis/Celery.** Это соответствует текущей архитектуре и YAGNI. SQLite обеспечивает owner-scoping, polling и частичный результат; отдельная очередь в эту задачу не входит.
3. **Колонка C — единственный источник поля `Нужен рецепт?`.** Модель не должна определять рецептурность. Значения нормализуются регистронезависимо в `Да`/`Нет`; пустое или иное значение становится ошибкой строки.
4. **Повторы id не объединяются.** Каждая физическая строка получает собственный `source_row` и `sequence`; итог сортируется по `sequence`.
5. **Прогресс:** `processed = success + error`; `total` — количество непустых/внутренних строк активного used-range после удаления только полностью пустого хвоста листа.
6. **Остановка:** новые строки не запускаются; активные LLM-задачи отменяются либо их поздний результат отбрасывается. В XLSX остаются только строки, зафиксированные до остановки. Не начатый хвост не добавляется на лист `Ошибки`.
7. **Ошибки строк не останавливают job.** На лист `Ошибки` попадают: отсутствующий id, пустая инструкция, некорректный признак рецепта и исчерпанная ошибка генерации/парсинга ответа модели.
8. **Нелекарственный режим:** выбранные `Нелекарственный товар` и существующая подкатегория применяются ко всем строкам файла. Смешанный файл не поддерживается.
9. **Старый `/generate-description` оставить совместимым.** Общие parser/generator/workbook helpers переиспользовать, но не ломать имеющийся JSON/XLS(X) контракт.
10. **Ограничения:** только `.xlsx` для нового UI-режима, активный лист, максимум 1000 строк и 10 МБ; существующий legacy endpoint может продолжить принимать `.xls`.

## 3. Требующий подтверждения конфликт в требованиях

В тексте задачи указан заголовок `С чем не сочетается?`, но приложенный шаблон и текущий backend используют `С чем сочетается?`.

**Рекомендация:** использовать точное имя из реального шаблона — `С чем сочетается?`, потому что критерий приемки требует загрузки файла в админку без ручного редактирования. Перед реализацией следует подтвердить это у владельца админки либо пробной загрузкой шаблона. Все константы и тесты должны использовать одно подтвержденное значение.

---

## 4. Целевой API контракт

### `POST /generate/description-batches`

`multipart/form-data`:

- `file`: один `.xlsx`;
- `product_type`: `medicine | non_medicine`;
- `non_medicine_category`: обязательна только для `non_medicine`.

Ответ `202`:

```json
{
  "job_id": "...",
  "status": "queued",
  "total": 1000,
  "processed": 0,
  "success": 0,
  "errors": 0,
  "can_download": false
}
```

Глобально поврежденный/неподдерживаемый файл возвращает `422`; ошибки отдельных строк job не блокируют.

### `GET /generate/description-batches/{job_id}`

Owner-scoped status:

```json
{
  "job_id": "...",
  "status": "queued | running | stopping | stopped | completed | failed",
  "total": 1000,
  "processed": 417,
  "success": 410,
  "errors": 7,
  "can_download": false,
  "failure_reason": null
}
```

`can_download=true` для `completed` и `stopped`.

### `POST /generate/description-batches/{job_id}/stop`

Идемпотентно выставляет stop flag. Для уже завершенной job возвращает текущее состояние.

### `GET /generate/description-batches/{job_id}/download`

Возвращает XLSX только владельцу job. До `completed/stopped` — `409`. Имя файла: `ai_descriptions_<source-stem>.xlsx` с безопасной нормализацией имени.

---

## 5. Backend implementation tasks

### Task 1: Зафиксировать Excel-контракт через тесты

**Objective:** Сначала описать фактический вход и требуемый выход автоматическими тестами.

**Files:**
- Modify: `generator/tests/test_generate_description.py`
- Create: `generator/tests/fixtures/` только если бинарные fixtures действительно нужны; предпочтительно строить workbook в памяти.

**Steps:**
1. Добавить fixture builder для headerless XLSX с активным листом и колонками A/B/C.
2. Написать failing tests на:
   - чтение только активного листа;
   - сохранение повторных id и порядка;
   - преобразование integral float id `31169.0` в `31169`;
   - `Да`/`Нет` из C;
   - внутренние строки без id/инструкции как row errors;
   - игнорирование только полностью пустого хвоста;
   - максимум 1000 строк.
3. Написать failing workbook tests:
   - первый и активный лист `Шаблон`;
   - точные 9 заголовков;
   - успешные строки только на первом листе;
   - второй лист `Ошибки` с колонками `Номер строки`, `id`, `Причина`;
   - failed rows отсутствуют в основном листе;
   - формулоподобные значения нейтрализованы.
4. Запустить:
   - `cd generator && uv run python -m unittest tests.test_generate_description -v`
   - ожидаемо новые tests должны падать до реализации.

### Task 2: Разделить parser, row result и workbook builder

**Objective:** Превратить текущий монолитный use case в переиспользуемые чистые компоненты, не ломая legacy endpoint.

**Files:**
- Modify: `generator/src/app/use_cases/generate_description.py`
- Optional create, если файл остается слишком большим:
  - `generator/src/app/use_cases/description_spreadsheet.py`
  - `generator/src/app/use_cases/description_generation_models.py`

**Steps:**
1. Ввести typed row models/dataclasses:
   - source row number;
   - sequence;
   - id;
   - raw instruction;
   - normalized recipe;
   - success fields/error reason.
2. Реализовать parser активного `.xlsx` листа A:C.
3. Отделить глобальные ошибки файла от ошибок конкретных строк.
4. Удалять только полностью пустые trailing rows; пустые строки внутри used-range регистрировать как ошибки.
5. Сохранить legacy A:B parser для `/generate-description` либо адаптировать его через общий низкоуровневый reader без изменения внешнего контракта.
6. Реализовать workbook builder с `Шаблон` первым/активным и опциональным `Ошибки` вторым.
7. Повторно запустить tests Task 1 и существующие tests legacy use case.

### Task 3: Сделать structured generation зависимой от типа товара

**Objective:** Получать поля таблицы сразу в валидируемом JSON, сохраняя правила текущих medicine/non-medicine режимов.

**Files:**
- Modify: `generator/src/app/use_cases/generate_description.py`
- Modify: `generator/src/app/policies/prompts/generation/from_markup.md`
- Create: `generator/src/app/policies/prompts/generation/from_markup_non_medicine/common.md`
- Create: category-specific batch prompt fragments рядом с существующими `ai_information_non_medicine/*`, только если общий prompt не может безопасно переиспользовать текущие category prompts.
- Modify tests: `generator/tests/test_generate_description.py`

**Steps:**
1. Убрать `Нужен рецепт?` из ответственности LLM: после валидного ответа подставлять нормализованную колонку C.
2. Передавать в generator `product_type` и `non_medicine_category`.
3. Для medicine сохранить текущие source-only правила и JSON parsing/retry.
4. Для non-medicine собрать system prompt из текущих common/category правил, но требовать тот же JSON output contract; отсутствующие неприменимые поля — `Нет данных.`.
5. Валидировать наличие всех model-generated полей, непустые строки и отсутствие дополнительных структур.
6. Сохранить retry/backoff и ограничение параллелизма.
7. Добавить tests, что:
   - нужный prompt выбирается по типу/категории;
   - C переопределяет любые попытки модели вернуть другой рецепт;
   - malformed/incomplete JSON после retries становится row error;
   - один failed row не ломает соседние.

### Task 4: Добавить SQLite storage для batch jobs

**Objective:** Хранить прогресс, строки и частичные результаты независимо от HTTP-запроса.

**Files:**
- Create: `generator/src/app/use_cases/description_batch_storage.py`
- Modify: `generator/src/common/config/settings/settings.toml`
- Modify: `generator/src/common/config/settings/settings.py`
- Modify: `generator/src/common/env.py`
- Create: `generator/tests/test_description_batch_storage.py`

**Suggested schema:**

- `description_batch_jobs`: `job_id`, `owner_id`, `source_name`, `product_type`, `non_medicine_category`, `status`, counters, `stop_requested`, `failure_reason`, timestamps, `expires_at`.
- `description_batch_rows`: `job_id`, `sequence`, `source_row`, `item_id`, `instruction`, `recipe`, `status`, `result_json`, `error_reason`.

**Steps:**
1. Использовать отдельный SQLite path либо тот же data directory с отдельной DB; не смешивать таблицы с generated DOCX cache без необходимости.
2. Включить WAL и busy timeout по существующему pattern `generated_file_storage.py`.
3. Все get/update методы фильтровать по `owner_id` на API boundary.
4. Записывать success/error каждой строки транзакционно и обновлять counters в той же транзакции.
5. Добавить TTL cleanup; по умолчанию переиспользовать 3 часа.
6. При старте/первом обращении помечать зависшие `queued/running/stopping` jobs прошлого процесса как `failed`, не выдавая их за завершенные.
7. Tests: owner isolation, counters, idempotent stop, ordering, TTL pruning, stale job recovery.

### Task 5: Реализовать batch runner и строгую остановку

**Objective:** Запускать обработку в фоне, фиксировать реальный прогресс и формировать корректный partial result.

**Files:**
- Create: `generator/src/app/use_cases/description_batch_jobs.py`
- Modify: `generator/src/app/use_cases/generate_description.py`
- Create: `generator/tests/test_description_batch_jobs.py`

**Steps:**
1. `start_job` парсит workbook, сохраняет все row records и немедленно возвращает job status.
2. Сразу фиксирует validation errors строк как processed errors.
3. Запускает только valid rows с bounded concurrency, рекомендовано `4` как в текущем use case.
4. После каждого успешного/failed LLM вызова фиксирует строку отдельно.
5. Перед стартом и перед commit результата проверяет stop flag.
6. `stop_job`:
   - ставит `stopping/stop_requested`;
   - отменяет локальные active asyncio tasks;
   - поздние результаты после stop не коммитит;
   - переводит job в `stopped` после завершения cleanup.
7. Не добавлять untouched tail rows в `Ошибки`.
8. При необработанной инфраструктурной ошибке job становится `failed`, но уже сохраненные row results не теряются; API явно сообщает failure reason.
9. Tests с controllable fake LLM:
   - прогресс растет по строкам;
   - concurrency bounded;
   - порядок результата исходный, а не completion order;
   - stop оставляет только committed rows;
   - in-flight result после stop отбрасывается;
   - repeated stop идемпотентен.

### Task 6: Добавить batch API и DTO

**Objective:** Предоставить frontend старт, polling, stop и download endpoints.

**Files:**
- Create: `generator/src/app/api/schemas/description_batch.py`
- Modify: `generator/src/app/api/routers/generate.py`
- Modify: `generator/tests/test_generate_description_api.py`
- Optional create для тонкого router: `generator/src/app/api/routers/description_batch.py` и подключить в `generator/src/app/api/api.py`.

**Steps:**
1. DTO держать в `app/api/schemas`; parsing/orchestration — в use cases; router оставить тонким.
2. Валидировать `product_type/category` до запуска.
3. Защитить все операции trusted gateway user ownership.
4. Вернуть `202` на start, `200` на status/stop/download, `404` для чужой/несуществующей job, `409` для ранней загрузки.
5. Выдать корректные `Content-Type` и RFC-safe `Content-Disposition`.
6. Rate-limit только start endpoint; polling/stop/download не должны попадать под лимит `5/minute`.
7. API tests на happy path, invalid form, ownership, status transitions, early download и stopped partial download.
8. Проверить, что API Gateway generic proxy сохраняет binary response и content-disposition. Если тест выявит проблему, минимально исправить:
   - `api-gateway/src/infrastructure/clients/http_stream.py`
   - `api-gateway/tests/test_generate_description_gateway.py`.

---

## 6. Frontend implementation tasks

### Task 7: Добавить typed batch API

**Objective:** Описать job contract и RTK Query endpoints.

**Files:**
- Modify: `frontend/src/pages/instruction/api/types.ts`
- Modify: `frontend/src/pages/instruction/api/instructionApi.ts`

**Steps:**
1. Добавить request/response/status types.
2. Добавить mutations: start, stop; query/lazy query: status; mutation/query с `responseHandler: response => response.blob()` для download.
3. Start отправляет `FormData` с одним XLSX и выбранным типом/категорией.
4. Не менять существующие DOCX endpoints.
5. Проверить typecheck через `npm run build` после model/UI tasks.

### Task 8: Изолировать Excel state machine в отдельном hook

**Objective:** Не усложнять текущий single-item workflow и избежать регрессии DOCX/Текст.

**Files:**
- Create: `frontend/src/pages/instruction/model/useExcelDescriptionGenerator.ts`
- Modify: `frontend/src/pages/instruction/model/types.ts`
- Modify: `frontend/src/pages/instruction/model/useInstructionGenerator.ts` только для добавления `excel` input mode/reset integration, без изменения старых веток.

**State:** selected file, product type/category, job id/status/counters, polling timer, error, downloaded/result-ready.

**Steps:**
1. Расширить `InstructionInputMode` до `'file' | 'text' | 'excel'`.
2. В `useExcelDescriptionGenerator` реализовать start → poll every ~1s → completed/stopped/failed.
3. Stop вызывает backend, затем продолжает polling до terminal status.
4. Download создает object URL, инициирует browser download и освобождает URL.
5. При unmount очищать timer; polling не должен продолжаться после terminal status.
6. Reset очищает job UI и выбранный файл, но не влияет на single-item state.
7. Старый `cancelGeneration` остается только для DOCX/Текст.

### Task 9: Добавить Excel UI рядом с DOCX и Текст

**Objective:** Реализовать отдельный, понятный batch flow на той же странице.

**Files:**
- Modify: `frontend/src/pages/instruction/ui/workspace/InstructionUploadPanel/InstructionUploadPanel.tsx`
- Modify: `frontend/src/pages/instruction/ui/workspace/InstructionUploadPanel/InstructionUploadPanel.module.less`
- Create: `frontend/src/pages/instruction/ui/workspace/ExcelDescriptionWorkspace/ExcelDescriptionWorkspace.tsx`
- Create: `frontend/src/pages/instruction/ui/workspace/ExcelDescriptionWorkspace/ExcelDescriptionWorkspace.module.less`
- Modify: `frontend/src/pages/instruction/ui/workspace/index.ts`
- Modify: `frontend/src/pages/instruction/ui/InstructionPage/InstructionPage.tsx`
- Modify: `frontend/src/pages/instruction/ui/workspace/InstructionWorkspace/InstructionWorkspace.tsx`
- При необходимости extract reusable selector из:
  - `frontend/src/pages/instruction/ui/workspace/InstructionWorkspace/ui/AiDescriptionGenerationOption/AiDescriptionGenerationOption.tsx`

**UI behavior:**
1. Segmented: `DOCX`, `Текст`, `Excel`.
2. Excel принимает ровно один `.xlsx`, показывает имя/размер и позволяет заменить до старта.
3. Тип товара и существующая non-medicine category применяются ко всему файлу.
4. В Excel mode не показывать выбор `HTML-инструкция / Краткое описание`: результат фиксирован — XLSX описаний.
5. Во время job показывать determinate progress и текст `Обработано N из M`, отдельно `Успешно X`, `Ошибок Y`.
6. Кнопка `Остановить` доступна только в `queued/running/stopping` с корректным disabled/loading state.
7. После `completed/stopped` показать `Скачать Excel`; для stopped явно написать, что файл содержит только завершенные строки.
8. Whole-job error показывать Alert; row errors не показывать как fatal, только счетчик и лист `Ошибки`.
9. Сохранить текущие DOCX/Текст компоненты и результаты без визуального/поведенческого изменения.
10. Клавиатурная доступность: native buttons/Ant components, disabled states, progress `aria` от Ant Design.

### Task 10: Frontend regression and manual flow

**Objective:** Доказать, что новый режим не сломал старые.

**Steps:**
1. `cd frontend && npm run build` — TypeScript и Vite должны пройти.
2. Запустить локальный stack или доступные сервисы.
3. Проверить Excel happy path на небольшом fixture: upload → progress → download.
4. Проверить stop на delayed fake/test LLM либо локальном controlled endpoint: после stop processed < total, download доступен, хвоста нет в `Ошибки`.
5. Проверить DOCX: upload, HTML generation, short description, cancel.
6. Проверить Text: text input, short description, cancel.
7. Проверить переключения режимов до старта и reset после результата.

---

## 7. Финальная проверка acceptance criteria

### Automated

```bash
cd generator
uv run python -m unittest discover -s tests -v
make test

cd ../api-gateway
uv run python -m unittest discover -s tests -v
make test

cd ../frontend
npm run build
```

### XLSX structural validation

Сгенерировать результат из fixture, затем программно проверить openpyxl:

- workbook открывается без repair warnings;
- `wb.active.title == "Шаблон"`;
- `wb.sheetnames == ["Шаблон"]` или `["Шаблон", "Ошибки"]`;
- row 1 полностью совпадает с подтвержденными заголовками;
- duplicate ids и порядок сохранены;
- `Нужен рецепт?` совпадает с C;
- errors sheet содержит точные source row numbers;
- stopped tail отсутствует на обоих листах.

### Real supplied files

1. Использовать `instruction_exportinstructions_26-11-2026.xlsx` как вход.
2. Сверить структуру результата с `Копия Копия Шаблон 19.11 Е+Н+А+М.xlsx`.
3. Выполнить пробную загрузку результата в админку «Загрузка описаний» без редактирования — это обязательная финальная приемочная проверка совместимости.
4. Сохранить screenshot/response ошибки, если админка отклонит файл, и скорректировать только workbook contract.

## 8. Риски и trade-offs

- **Фоновая работа без Celery/Redis:** job не переживет restart generator-процесса. План явно помечает stale job как failed. Для текущего объема и архитектуры это проще; durable queue — отдельная задача.
- **SQLite размер:** инструкции могут быть крупными, но вход ограничен 10 МБ и 1000 строками. TTL cleanup обязателен.
- **Stop latency:** отмена LLM HTTP call зависит от клиента. Поэтому backend дополнительно проверяет stop перед commit и отбрасывает поздний результат.
- **1000 одновременных coroutines:** не создавать их все через один `gather`; использовать bounded worker pool/queue, чтобы stop и память были предсказуемы.
- **Prompt quality для non-medicine:** текущие category prompts выдают markdown-карточку, не JSON. Нужен отдельный structured output contract с сохранением category rules, а не попытка парсить произвольный markdown.
- **Header mismatch:** нельзя финализировать workbook до подтверждения `С чем сочетается?` против `С чем не сочетается?`.
- **Админская совместимость:** визуальное сходство недостаточно; финальный критерий — реальная загрузка результата в админку.

## 9. Files likely to change

### Generator

- `generator/src/app/api/routers/generate.py`
- `generator/src/app/api/api.py` — только если batch router будет отдельным
- `generator/src/app/api/schemas/description_batch.py` — new
- `generator/src/app/use_cases/generate_description.py`
- `generator/src/app/use_cases/description_spreadsheet.py` — optional new
- `generator/src/app/use_cases/description_batch_storage.py` — new
- `generator/src/app/use_cases/description_batch_jobs.py` — new
- `generator/src/app/policies/prompts/generation/from_markup.md`
- `generator/src/app/policies/prompts/generation/from_markup_non_medicine/*` — new
- `generator/src/common/config/settings/settings.toml`
- `generator/src/common/config/settings/settings.py`
- `generator/src/common/env.py`
- `generator/tests/test_generate_description.py`
- `generator/tests/test_generate_description_api.py`
- `generator/tests/test_description_batch_storage.py` — new
- `generator/tests/test_description_batch_jobs.py` — new

### API Gateway

- Скорее всего без production changes.
- Возможные tests/минимальные fixes:
  - `api-gateway/tests/test_generate_description_gateway.py`
  - `api-gateway/src/infrastructure/clients/http_stream.py`

### Frontend

- `frontend/src/pages/instruction/api/types.ts`
- `frontend/src/pages/instruction/api/instructionApi.ts`
- `frontend/src/pages/instruction/model/types.ts`
- `frontend/src/pages/instruction/model/useInstructionGenerator.ts`
- `frontend/src/pages/instruction/model/useExcelDescriptionGenerator.ts` — new
- `frontend/src/pages/instruction/ui/InstructionPage/InstructionPage.tsx`
- `frontend/src/pages/instruction/ui/workspace/InstructionUploadPanel/*`
- `frontend/src/pages/instruction/ui/workspace/InstructionWorkspace/*`
- `frontend/src/pages/instruction/ui/workspace/ExcelDescriptionWorkspace/*` — new

## 10. Scope guard

Не включать:

- изменения админки, сайта, карточки товара или мобильного приложения;
- автозагрузку результата в админку;
- смешанные medicine/non-medicine файлы;
- новую distributed queue инфраструктуру;
- изменение production поведения DOCX/Текст;
- commit, push или deploy без отдельного разрешения пользователя.
