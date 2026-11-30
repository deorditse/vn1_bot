import tempfile
import unittest
from pathlib import Path

from app.use_cases.description_batch_storage import DescriptionBatchStorage


class DescriptionBatchStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp_dir.name) / "batches.sqlite3")
        self.storage = DescriptionBatchStorage(self.db_path, ttl_seconds=60)
        self.job = self.storage.create_job(
            owner_id="owner-a",
            source_name="input.xlsx",
            product_type="medicine",
            non_medicine_category=None,
            rows=[
                {"sequence": 0, "source_row": 1, "item_id": "1", "instruction": "one", "recipe": "Да"},
                {"sequence": 1, "source_row": 2, "item_id": "2", "instruction": "two", "recipe": "Нет"},
            ],
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_owner_isolation_and_ordered_rows(self):
        self.assertIsNotNone(self.storage.get_job(self.job.job_id, "owner-a"))
        self.assertIsNone(self.storage.get_job(self.job.job_id, "owner-b"))
        rows = self.storage.get_rows(self.job.job_id, "owner-a")
        self.assertEqual([row.sequence for row in rows], [0, 1])
        self.assertEqual(self.storage.get_rows(self.job.job_id, "owner-b"), [])

    def test_row_commit_updates_counters_transactionally(self):
        committed = self.storage.commit_success(
            self.job.job_id,
            sequence=1,
            result={"Описание": "two"},
        )
        self.assertTrue(committed)
        job = self.storage.get_job(self.job.job_id, "owner-a")
        self.assertEqual((job.processed, job.success, job.errors), (1, 1, 0))

        self.assertTrue(self.storage.commit_error(self.job.job_id, sequence=0, reason="broken"))
        job = self.storage.get_job(self.job.job_id, "owner-a")
        self.assertEqual((job.processed, job.success, job.errors), (2, 1, 1))

        self.assertFalse(self.storage.commit_error(self.job.job_id, sequence=0, reason="again"))
        job = self.storage.get_job(self.job.job_id, "owner-a")
        self.assertEqual((job.processed, job.success, job.errors), (2, 1, 1))

    def test_cancel_is_idempotent_and_prevents_late_commit(self):
        first = self.storage.request_cancel(self.job.job_id, "owner-a")
        second = self.storage.request_cancel(self.job.job_id, "owner-a")
        self.assertEqual(first.status, "stopping")
        self.assertEqual(second.status, "stopping")
        self.assertFalse(
            self.storage.commit_success(self.job.job_id, sequence=0, result={"Описание": "late"})
        )

    def test_prunes_expired_jobs(self):
        self.storage.set_expires_at_for_test(self.job.job_id, 0)
        self.storage.prune_expired()
        self.assertIsNone(self.storage.get_job(self.job.job_id, "owner-a"))

    def test_recovers_stale_jobs_on_new_storage_instance(self):
        self.storage.mark_running(self.job.job_id)
        recovered_storage = DescriptionBatchStorage(self.db_path, ttl_seconds=60)
        recovered = recovered_storage.get_job(self.job.job_id, "owner-a")
        self.assertEqual(recovered.status, "failed")
        self.assertIn("перезапуска", recovered.failure_reason)


if __name__ == "__main__":
    unittest.main()
