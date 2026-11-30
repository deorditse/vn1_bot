from typing import Literal

from pydantic import BaseModel


DescriptionBatchStatus = Literal[
    "queued", "running", "stopping", "stopped", "completed", "failed"
]


class DescriptionBatchResponse(BaseModel):
    job_id: str
    status: DescriptionBatchStatus
    total: int
    processed: int
    success: int
    errors: int
    can_download: bool
    failure_reason: str | None = None
