import asyncio
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import xlrd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.use_cases.description_batch_storage import (
    DescriptionBatchJob,
    DescriptionBatchStorage,
    description_batch_storage,
)
from app.use_cases.generate_description import (
    DEFAULT_MAX_ATTEMPTS,
    GENERATION_ERROR_PREFIX,
    MAX_FILE_BYTES,
    MAX_MARKUP_CHARS,
    MAX_ROWS,
    OUTPUT_COLUMNS,
    OUTPUT_FIELDS,
    DescriptionGenerationUseCase,
    InvalidDescriptionInput,
)


@dataclass(frozen=True, slots=True)
class DescriptionBatchResult:
    content: bytes
    source_name: str
    total: int
    success: int
    errors: int


class DescriptionBatchJobs:
    def __init__(
        self,
        storage: DescriptionBatchStorage = description_batch_storage,
        *,
        llm: Any | None = None,
        max_concurrency: int = 4,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        retry_delay: float = 0.5,
    ) -> None:
        self._storage = storage
        self._llm = llm
        self._max_concurrency = max_concurrency
        self._max_attempts = max_attempts
        self._retry_delay = retry_delay
        self._runners: dict[str, asyncio.Task[None]] = {}
        self._workers: dict[str, set[asyncio.Task[None]]] = {}

    async def start_job(
        self,
        *,
        owner_id: str,
        file_bytes: bytes,
        filename: str,
        product_type: str,
        non_medicine_category: str | None,
    ) -> DescriptionBatchJob:
        rows = self._parse_workbook(file_bytes, filename)
        job = self._storage.create_job(
            owner_id=owner_id,
            source_name=filename,
            product_type=product_type,
            non_medicine_category=non_medicine_category,
            rows=rows,
        )
        runner = asyncio.create_task(self._run(job.job_id), name=f"description-batch-{job.job_id}")
        self._runners[job.job_id] = runner
        runner.add_done_callback(lambda _: self._runners.pop(job.job_id, None))
        return job

    def get_job(self, job_id: str, owner_id: str) -> DescriptionBatchJob | None:
        return self._storage.get_job(job_id, owner_id)

    async def cancel_job(self, job_id: str, owner_id: str) -> DescriptionBatchJob | None:
        job = self._storage.request_cancel(job_id, owner_id)
        if job is None or job.status in {"completed", "stopped", "failed"}:
            return job
        for task in self._workers.get(job_id, set()):
            task.cancel()
        await asyncio.sleep(0)
        return self._storage.get_job(job_id, owner_id)

    async def wait(self, job_id: str) -> None:
        runner = self._runners.get(job_id)
        if runner is not None:
            await runner

    def build_result(self, job_id: str, owner_id: str) -> DescriptionBatchResult:
        job = self._storage.get_job(job_id, owner_id)
        if job is None:
            raise KeyError(job_id)
        if not job.can_download:
            raise RuntimeError("Результат еще не готов")
        rows = self._storage.get_rows(job_id, owner_id)
        return DescriptionBatchResult(
            content=self._build_workbook(rows),
            source_name=job.source_name,
            total=job.total,
            success=job.success,
            errors=job.errors,
        )

    async def _run(self, job_id: str) -> None:
        try:
            self._storage.mark_running(job_id)
            pending = [row for row in self._storage.get_rows_internal(job_id) if row.status == "pending"]
            if not pending or self._storage.is_cancel_requested(job_id):
                self._storage.finish(job_id)
                return
            queue: asyncio.Queue[Any] = asyncio.Queue()
            for row in pending:
                queue.put_nowait(row)

            use_case = DescriptionGenerationUseCase(
                llm=self._llm,
                max_concurrency=self._max_concurrency,
                max_attempts=self._max_attempts,
                retry_base_delay_seconds=self._retry_delay,
            )
            use_case._ensure_llm()
            semaphore = asyncio.Semaphore(self._max_concurrency)

            async def worker() -> None:
                while not queue.empty() and not self._storage.is_cancel_requested(job_id):
                    try:
                        row = queue.get_nowait()
                    except asyncio.QueueEmpty:
                        return
                    try:
                        fields = await use_case._generate_fields(row.instruction or "", semaphore)
                        if self._storage.is_cancel_requested(job_id):
                            return
                        if str(fields["Описание"]).startswith(GENERATION_ERROR_PREFIX):
                            reason = str(fields["Описание"])[len(GENERATION_ERROR_PREFIX):]
                            self._storage.commit_error(job_id, sequence=row.sequence, reason=reason)
                        else:
                            fields["Нужен рецепт?"] = row.recipe or ""
                            self._storage.commit_success(job_id, sequence=row.sequence, result=fields)
                    finally:
                        queue.task_done()

            workers = {
                asyncio.create_task(worker(), name=f"description-row-{job_id}-{index}")
                for index in range(min(self._max_concurrency, len(pending)))
            }
            self._workers[job_id] = workers
            worker_results = await asyncio.gather(*workers, return_exceptions=True)
            if not self._storage.is_cancel_requested(job_id):
                failure = next(
                    (result for result in worker_results if isinstance(result, Exception)),
                    None,
                )
                if failure is not None:
                    raise failure
            self._storage.finish(job_id)
        except asyncio.CancelledError:
            self._storage.finish(job_id)
        except Exception as error:
            self._storage.fail(job_id, f"{type(error).__name__}: {error}")
        finally:
            self._workers.pop(job_id, None)

    @staticmethod
    def _parse_workbook(file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
        suffix = Path(filename).suffix.lower()
        if suffix not in {".xls", ".xlsx"}:
            raise InvalidDescriptionInput("Для batch-генерации поддерживаются файлы .xls и .xlsx")
        if len(file_bytes) > MAX_FILE_BYTES:
            raise InvalidDescriptionInput("Размер файла не должен превышать 10 МБ")
        raw_rows = (
            DescriptionBatchJobs._read_xlsx_rows(file_bytes)
            if suffix == ".xlsx"
            else DescriptionBatchJobs._read_xls_rows(file_bytes)
        )

        while raw_rows and all(value is None or not str(value).strip() for value in raw_rows[-1]):
            raw_rows.pop()
        if not raw_rows:
            raise InvalidDescriptionInput("Таблица не содержит данных")
        if len(raw_rows) > MAX_ROWS:
            raise InvalidDescriptionInput(f"Таблица должна содержать не более {MAX_ROWS} строк")

        result: list[dict[str, Any]] = []
        for sequence, values in enumerate(raw_rows):
            item_id, instruction, recipe = values
            normalized_id = DescriptionBatchJobs._normalize_id(item_id)
            normalized_instruction = str(instruction).strip() if instruction is not None else None
            normalized_recipe = DescriptionBatchJobs._normalize_recipe(recipe)
            errors: list[str] = []
            if normalized_id is None:
                errors.append("Не заполнен id")
            if not normalized_instruction:
                errors.append("Не заполнена инструкция")
            elif len(normalized_instruction) > MAX_MARKUP_CHARS:
                errors.append(f"Инструкция превышает {MAX_MARKUP_CHARS} символов")
            if normalized_recipe is None:
                errors.append("Признак рецепта должен быть Да или Нет")
            result.append(
                {
                    "sequence": sequence,
                    "source_row": sequence + 1,
                    "item_id": normalized_id,
                    "instruction": normalized_instruction,
                    "recipe": normalized_recipe,
                    "status": "error" if errors else "pending",
                    "error_reason": "; ".join(errors) if errors else None,
                }
            )
        return result

    @staticmethod
    def _read_xlsx_rows(file_bytes: bytes) -> list[tuple[Any, Any, Any]]:
        try:
            workbook = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
            try:
                sheet = workbook.active
                if sheet is None:
                    raise InvalidDescriptionInput("Таблица не содержит активного листа")
                return [
                    (row[0], row[1], row[2])
                    for row in sheet.iter_rows(min_col=1, max_col=3, values_only=True)
                ]
            finally:
                workbook.close()
        except InvalidDescriptionInput:
            raise
        except Exception as error:
            raise InvalidDescriptionInput("Не удалось прочитать XLSX-файл") from error

    @staticmethod
    def _read_xls_rows(file_bytes: bytes) -> list[tuple[Any, Any, Any]]:
        workbook = None
        try:
            workbook = xlrd.open_workbook(file_contents=file_bytes)
            sheet = workbook.sheet_by_index(0)
            return [
                (
                    sheet.cell_value(row_index, 0) if sheet.ncols > 0 else None,
                    sheet.cell_value(row_index, 1) if sheet.ncols > 1 else None,
                    sheet.cell_value(row_index, 2) if sheet.ncols > 2 else None,
                )
                for row_index in range(sheet.nrows)
            ]
        except Exception as error:
            raise InvalidDescriptionInput("Не удалось прочитать XLS-файл") from error
        finally:
            if workbook is not None:
                workbook.release_resources()

    @staticmethod
    def _normalize_id(value: Any) -> str | None:
        if value is None or not str(value).strip():
            return None
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value).strip()

    @staticmethod
    def _normalize_recipe(value: Any) -> str | None:
        normalized = str(value or "").strip().casefold()
        return {"да": "Да", "нет": "Нет"}.get(normalized)

    @staticmethod
    def _build_workbook(rows) -> bytes:
        workbook = Workbook()
        buffer = io.BytesIO()
        try:
            sheet = workbook.active
            if sheet is None:
                raise RuntimeError("Не удалось создать лист XLSX")
            sheet.title = "Шаблон"
            sheet.append(OUTPUT_COLUMNS)
            for row in rows:
                if row.status != "success" or row.result is None:
                    continue
                sheet.append([
                    DescriptionGenerationUseCase._safe_cell_value(row.item_id),
                    *(DescriptionGenerationUseCase._safe_cell_value(row.result[field]) for field in OUTPUT_FIELDS),
                ])
            error_rows = [row for row in rows if row.status == "error"]
            if error_rows:
                errors = workbook.create_sheet("Ошибки")
                errors.append(["Номер строки", "id", "Причина"])
                for row in error_rows:
                    errors.append([
                        row.source_row,
                        DescriptionGenerationUseCase._safe_cell_value(row.item_id),
                        DescriptionGenerationUseCase._safe_cell_value(row.error_reason or "Неизвестная ошибка"),
                    ])
                DescriptionBatchJobs._style_sheet(errors, [16, 20, 70])
            DescriptionBatchJobs._style_template_sheet(sheet)
            workbook.active = 0
            workbook.save(buffer)
            return buffer.getvalue()
        finally:
            workbook.close()
            buffer.close()

    @staticmethod
    def _style_sheet(sheet, widths: list[int]) -> None:
        header_fill = PatternFill("solid", fgColor="E7E6E6")
        for cell in sheet[1]:
            cell.font = Font(bold=True)
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for index, width in enumerate(widths, start=1):
            sheet.column_dimensions[get_column_letter(index)].width = width
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions

    @staticmethod
    def _style_template_sheet(sheet) -> None:
        widths = [10, 40, 30, 13, 13, 16, 30, 13, 13]
        header_fill = PatternFill("solid", fgColor="FFE2EFDA")
        thin = Side(style="thin", color="FF000000")
        header_border = Border(left=thin, right=thin, top=thin, bottom=thin)

        sheet.row_dimensions[1].height = 32.1
        for cell in sheet[1]:
            cell.font = Font(bold=True)
            cell.fill = header_fill
            cell.border = header_border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

        for index, width in enumerate(widths, start=1):
            sheet.column_dimensions[get_column_letter(index)].width = width

        for row_index, row in enumerate(sheet.iter_rows(min_row=2), start=2):
            sheet.row_dimensions[row_index].height = 177.75
            for column_index, cell in enumerate(row, start=1):
                cell.alignment = Alignment(vertical="top", wrap_text=column_index > 1)
                cell.number_format = "0" if column_index == 1 else "@"

        sheet.freeze_panes = "A2"


description_batch_jobs = DescriptionBatchJobs()
