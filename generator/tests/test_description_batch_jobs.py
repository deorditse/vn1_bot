import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook

from app.use_cases.description_batch_jobs import DescriptionBatchJobs
from app.use_cases.description_batch_storage import DescriptionBatchStorage
from app.use_cases.generate_description import OUTPUT_FIELDS


FIELDS = {field: f"value:{field}" for field in OUTPUT_FIELDS}


class FakeResponse:
    def __init__(self, content: str) -> None:
        self.content = content


class ControlledLlm:
    def __init__(self, release: asyncio.Event | None = None) -> None:
        self.release = release
        self.active = 0
        self.peak = 0
        self.started: list[str] = []

    async def ainvoke(self, messages):
        instruction = messages[1].content
        self.started.append(instruction)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.release is not None:
                await self.release.wait()
            elif instruction == "slow":
                await asyncio.sleep(0.02)
            result = {**FIELDS, "Описание": instruction, "Нужен рецепт?": "wrong"}
            return FakeResponse(json.dumps(result, ensure_ascii=False))
        finally:
            self.active -= 1


def workbook_bytes(rows):
    workbook = Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


class DescriptionBatchJobsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.storage = DescriptionBatchStorage(
            str(Path(self.temp_dir.name) / "batches.sqlite3"), ttl_seconds=60
        )

    async def asyncTearDown(self) -> None:
        self.temp_dir.cleanup()

    async def test_processes_rows_with_bounded_concurrency_and_source_order(self):
        llm = ControlledLlm()
        jobs = DescriptionBatchJobs(self.storage, llm=llm, max_concurrency=2, retry_delay=0)
        job = await jobs.start_job(
            owner_id="owner",
            file_bytes=workbook_bytes(
                [(3, "slow", "Да"), (1, "fast", "Нет"), (2, "last", "Да")]
            ),
            filename="source.xlsx",
            product_type="medicine",
            non_medicine_category=None,
        )
        await jobs.wait(job.job_id)

        status = jobs.get_job(job.job_id, "owner")
        self.assertEqual(status.status, "completed")
        self.assertEqual((status.processed, status.success, status.errors), (3, 3, 0))
        self.assertLessEqual(llm.peak, 2)

        result = jobs.build_result(job.job_id, "owner")
        workbook = load_workbook(io.BytesIO(result.content))
        self.assertEqual(workbook.sheetnames, ["Шаблон"])
        sheet = workbook.active
        assert sheet is not None
        self.assertEqual([cell.value for cell in sheet[1]], ["id", *OUTPUT_FIELDS])
        self.assertEqual([sheet.cell(row, 1).value for row in range(2, 5)], ["3", "1", "2"])
        self.assertEqual([sheet.cell(row, 6).value for row in range(2, 5)], ["Да", "Нет", "Да"])
        self.assertEqual(sheet.title, "Шаблон")
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertEqual(sheet.column_dimensions["A"].width, 10)
        self.assertEqual(sheet.column_dimensions["B"].width, 40)
        self.assertEqual(sheet.column_dimensions["I"].width, 13)
        self.assertEqual(sheet.row_dimensions[1].height, 32.1)
        self.assertEqual(sheet.row_dimensions[2].height, 177.75)
        self.assertEqual(sheet["A1"].fill.fgColor.rgb, "FFE2EFDA")
        self.assertEqual(sheet["B2"].number_format, "@")

    async def test_validation_errors_are_immediately_processed_and_written_to_errors_sheet(self):
        jobs = DescriptionBatchJobs(self.storage, llm=ControlledLlm(), retry_delay=0)
        job = await jobs.start_job(
            owner_id="owner",
            file_bytes=workbook_bytes(
                [(1, "ok", "да"), (None, "missing id", "Нет"), (3, None, "Да"), (4, "bad", "maybe")]
            ),
            filename="source.xlsx",
            product_type="medicine",
            non_medicine_category=None,
        )
        self.assertEqual((job.total, job.processed, job.errors), (4, 3, 3))
        await jobs.wait(job.job_id)

        result = jobs.build_result(job.job_id, "owner")
        workbook = load_workbook(io.BytesIO(result.content), read_only=True)
        self.assertEqual(workbook.sheetnames, ["Шаблон", "Ошибки"])
        errors = workbook["Ошибки"]
        self.assertEqual([errors.cell(row, 1).value for row in range(2, 5)], [2, 3, 4])

    async def test_cancel_keeps_committed_rows_and_omits_unstarted_tail(self):
        second_started = asyncio.Event()
        release = asyncio.Event()

        class FirstFastThenBlockedLlm:
            async def ainvoke(self, messages):
                instruction = messages[1].content
                if instruction == "two":
                    second_started.set()
                    await release.wait()
                result = {**FIELDS, "Описание": instruction}
                return FakeResponse(json.dumps(result, ensure_ascii=False))

        jobs = DescriptionBatchJobs(
            self.storage,
            llm=FirstFastThenBlockedLlm(),
            max_concurrency=1,
            retry_delay=0,
        )
        job = await jobs.start_job(
            owner_id="owner",
            file_bytes=workbook_bytes(
                [(1, "one", "Да"), (2, "two", "Нет"), (3, "three", "Да")]
            ),
            filename="source.xlsx",
            product_type="medicine",
            non_medicine_category=None,
        )
        await second_started.wait()
        await jobs.cancel_job(job.job_id, "owner")
        release.set()
        await jobs.wait(job.job_id)

        status = jobs.get_job(job.job_id, "owner")
        self.assertEqual((status.status, status.processed, status.success), ("stopped", 1, 1))
        result = jobs.build_result(job.job_id, "owner")
        workbook = load_workbook(io.BytesIO(result.content), read_only=True)
        self.assertEqual(workbook.sheetnames, ["Шаблон"])
        self.assertEqual(workbook.active.max_row, 2)
        self.assertEqual(workbook.active.cell(2, 2).value, "one")

    async def test_cancel_discards_inflight_results_and_is_idempotent(self):
        release = asyncio.Event()
        llm = ControlledLlm(release)
        jobs = DescriptionBatchJobs(self.storage, llm=llm, max_concurrency=1, retry_delay=0)
        job = await jobs.start_job(
            owner_id="owner",
            file_bytes=workbook_bytes([(1, "one", "Да"), (2, "two", "Нет")]),
            filename="source.xlsx",
            product_type="medicine",
            non_medicine_category=None,
        )
        while not llm.started:
            await asyncio.sleep(0)

        first = await jobs.cancel_job(job.job_id, "owner")
        second = await jobs.cancel_job(job.job_id, "owner")
        release.set()
        await jobs.wait(job.job_id)

        self.assertIn(first.status, {"stopping", "stopped"})
        self.assertIn(second.status, {"stopping", "stopped"})
        status = jobs.get_job(job.job_id, "owner")
        self.assertEqual(status.status, "stopped")
        self.assertEqual(status.processed, 0)
        result = jobs.build_result(job.job_id, "owner")
        workbook = load_workbook(io.BytesIO(result.content), read_only=True)
        self.assertEqual(workbook.active.max_row, 1)
        self.assertEqual(workbook.sheetnames, ["Шаблон"])


if __name__ == "__main__":
    unittest.main()
