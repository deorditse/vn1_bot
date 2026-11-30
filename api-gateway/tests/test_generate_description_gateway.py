import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.responses import Response
from fastapi.testclient import TestClient

from app.api.api import app
from app.api.dependencies.auth import require_auth


class GenerateDescriptionGatewayTests(unittest.TestCase):
    def setUp(self) -> None:
        app.dependency_overrides[require_auth] = lambda: SimpleNamespace(
            id="test-user",
            username="test",
            role="vn1-user",
            roles=["vn1-user"],
            email=None,
            access_token=None,
        )
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()

    @patch("app.api.routers.generator.ProxyGeneratorUseCase")
    def test_proxies_generate_description_to_generator(self, use_case_class):
        use_case_class.return_value.execute = AsyncMock(
            return_value=Response(
                content=b"xlsx-data",
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        )

        response = self.client.post(
            "/generate-description",
            json={"id": "72128", "raw_description": "raw"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"xlsx-data")
        call = use_case_class.return_value.execute.await_args
        self.assertEqual(call.kwargs["path"], "generate-description")
        self.assertEqual(call.kwargs["current_user"].id, "test-user")
    @patch("app.api.routers.generator.ProxyGeneratorUseCase")
    def test_proxies_description_batch_endpoints_to_generator(self, use_case_class):
        use_case_class.return_value.execute = AsyncMock(
            return_value=Response(content=b"ok", media_type="application/json")
        )
        cases = [
            ("post", "/description-batches", "description-batches"),
            ("get", "/description-batches/job-1", "description-batches/job-1"),
            ("post", "/description-batches/job-1/cancel", "description-batches/job-1/cancel"),
            ("get", "/description-batches/job-1/result", "description-batches/job-1/result"),
        ]

        for method, url, path in cases:
            response = getattr(self.client, method)(url)
            self.assertEqual(response.status_code, 200)
            call = use_case_class.return_value.execute.await_args
            self.assertEqual(call.kwargs["path"], path)
            self.assertEqual(call.kwargs["current_user"].id, "test-user")

    @patch("app.api.routers.generator.ProxyGeneratorUseCase")
    def test_batch_result_preserves_binary_headers(self, use_case_class):
        use_case_class.return_value.execute = AsyncMock(
            return_value=Response(
                content=b"xlsx-data",
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={
                    "Content-Disposition": 'attachment; filename="ai_descriptions_source.xlsx"',
                    "X-VN1-Total-Rows": "5",
                    "X-VN1-Success-Rows": "4",
                    "X-VN1-Error-Rows": "1",
                },
            )
        )
        response = self.client.get("/description-batches/job-1/result")
        self.assertEqual(response.content, b"xlsx-data")
        self.assertEqual(response.headers["content-disposition"], 'attachment; filename="ai_descriptions_source.xlsx"')
        self.assertEqual(response.headers["x-vn1-total-rows"], "5")


if __name__ == "__main__":
    unittest.main()
