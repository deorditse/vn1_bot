import re
import traceback
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from starlette import status
from app.api.dependencies.gateway_auth import require_gateway_user
from app.api.dependencies.rate_limiting import gateway_user_rate_limit_key, limiter
from app.api.schemas.generate import GenerateFileRequest, GenerateFileResponse, GenerateInstructionResponse, ShortDescriptionResponse
from app.api.schemas.description_batch import DescriptionBatchResponse
from app.use_cases.ai_description.medicine import ShortDescriptionUseCase
from app.use_cases.ai_description.non_medicine import NonMedicineShortDescriptionUseCase
from app.use_cases.docx_to_html_graph.docx_to_html import ToHtmlConverterUseCase
from app.use_cases.generated_file_storage import UploadGeneratedFileUseCase, generated_file_storage
from app.use_cases.generate_description import DescriptionGenerationUseCase, InvalidDescriptionInput
from app.use_cases.description_batch_jobs import description_batch_jobs
from common.enums import AiDescriptionProductType, NonMedicineCategory
from domain.auth import User
from infrastructure.converters.docx_to_md_converter import DocxToMdConverter

router = APIRouter()
description_router = APIRouter()

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _batch_response(job) -> DescriptionBatchResponse:
    return DescriptionBatchResponse(
        job_id=job.job_id,
        status=job.status,
        total=job.total,
        processed=job.processed,
        success=job.success,
        errors=job.errors,
        can_download=job.can_download,
        failure_reason=job.failure_reason,
    )


def _batch_job_or_404(job_id: str, owner_id: str):
    job = description_batch_jobs.get_job(job_id, owner_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Задача не найдена")
    return job


@description_router.post(
    "/description-batches",
    response_model=DescriptionBatchResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
@limiter.limit("5/minute", key_func=gateway_user_rate_limit_key)
async def start_description_batch(
    request: Request,
    file: UploadFile = File(...),
    product_type: AiDescriptionProductType = Form(...),
    non_medicine_category: NonMedicineCategory | None = Form(default=None),
    current_user: User = Depends(require_gateway_user),
) -> DescriptionBatchResponse:
    del request
    if product_type == AiDescriptionProductType.NON_MEDICINE and non_medicine_category is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Для нелекарственного товара нужно выбрать категорию",
        )
    if product_type == AiDescriptionProductType.MEDICINE and non_medicine_category is not None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Категория допустима только для нелекарственного товара",
        )
    try:
        job = await description_batch_jobs.start_job(
            owner_id=str(current_user.id),
            file_bytes=await DescriptionGenerationUseCase._read_upload_limited(file),
            filename=file.filename or "input.xlsx",
            product_type=product_type.value,
            non_medicine_category=non_medicine_category.value if non_medicine_category else None,
        )
    except InvalidDescriptionInput as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    return _batch_response(job)


@description_router.get("/description-batches/{job_id}", response_model=DescriptionBatchResponse)
async def get_description_batch(
    job_id: str,
    current_user: User = Depends(require_gateway_user),
) -> DescriptionBatchResponse:
    return _batch_response(_batch_job_or_404(job_id, str(current_user.id)))


@description_router.post(
    "/description-batches/{job_id}/cancel",
    response_model=DescriptionBatchResponse,
)
async def cancel_description_batch(
    job_id: str,
    current_user: User = Depends(require_gateway_user),
) -> DescriptionBatchResponse:
    job = await description_batch_jobs.cancel_job(job_id, str(current_user.id))
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Задача не найдена")
    return _batch_response(job)


@description_router.get(
    "/description-batches/{job_id}/result",
    response_class=Response,
)
async def get_description_batch_result(
    job_id: str,
    current_user: User = Depends(require_gateway_user),
) -> Response:
    try:
        result = description_batch_jobs.build_result(job_id, str(current_user.id))
    except KeyError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Задача не найдена") from error
    except RuntimeError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(result.source_name).stem).strip("._") or "result"
    filename = f"ai_descriptions_{safe_stem}.xlsx"
    return Response(
        content=result.content,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-VN1-Total-Rows": str(result.total),
            "X-VN1-Success-Rows": str(result.success),
            "X-VN1-Error-Rows": str(result.errors),
        },
    )


@description_router.post(
    "/generate-description",
    response_class=Response,
    summary="Generate description table from raw markup",
    description=(
        "Принимает XLS/XLSX-файл или JSON с полями id и raw_description. "
        "Возвращает XLSX-таблицу с готовыми описаниями."
    ),
    status_code=status.HTTP_200_OK,
)
@limiter.limit("5/minute", key_func=gateway_user_rate_limit_key)
async def generate_description(
    request: Request,
    current_user: User = Depends(require_gateway_user),
) -> Response:
    del current_user
    try:
        result = await DescriptionGenerationUseCase().execute_request_with_report(request)
    except InvalidDescriptionInput as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error

    return Response(
        content=result.content,
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": 'attachment; filename="generated-descriptions.xlsx"',
            "X-VN1-Total-Rows": str(result.total_rows),
            "X-VN1-Error-Rows": str(result.error_rows),
            "X-VN1-Success-Rows": str(result.success_rows),
        },
    )


@router.post(
    "/file",
    response_model=GenerateFileResponse,
    summary="Upload DOCX for generator",
    description=(
            "Загружает DOCX-файл, конвертирует его в markdown и возвращает file_id "
            "для последующей генерации инструкции или AI-описания."
    ),
    status_code=status.HTTP_200_OK,
)
async def upload_instruction_file(
        file: UploadFile = File(...),
        current_user: User = Depends(require_gateway_user),
):
    """
    Эндпоинт принимает DOCX-файл один раз и сохраняет markdown в короткоживущем cache.
    """
    try:
        file_bytes = await file.read()

        use_case = UploadGeneratedFileUseCase(DocxToMdConverter())
        generated_file = await use_case.upload(
            owner_id=str(current_user.id),
            file_bytes=file_bytes,
            file_name=file.filename or "instruction.docx",
        )

        return GenerateFileResponse(
            file_id=generated_file.file_id,
            file_name=generated_file.file_name,
        )

    except Exception as e:
        print("ERROR:", e)
        traceback.print_exc()
        raise


@router.post(
    "/instruction",
    response_model=GenerateInstructionResponse,
    summary="Generate instruction HTML",
    description=(
            "Генерирует JSON-инструкцию по file_id ранее загруженного DOCX-файла. "
            "В ответе возвращаются HTML-меню и HTML-контент."
    ),
    status_code=status.HTTP_200_OK,
)
async def docx_to_markdown(
        request: GenerateFileRequest,
        current_user: User = Depends(require_gateway_user),
):
    """
    Эндпоинт принимает file_id и возвращает JSON с результатом генерации инструкции.
    """
    try:
        generated_file = _get_generated_file_or_404(
            file_id=_require_file_id(request),
            owner_id=str(current_user.id),
        )

        use_case = ToHtmlConverterUseCase(DocxToMdConverter())
        result = await use_case.convert_markdown(generated_file.markdown)

        return GenerateInstructionResponse(
            html_menu=result["html_menu"],
            html_content=result["html_content"],
        )

    except Exception as e:
        print("ERROR:", e)
        traceback.print_exc()
        raise


@router.post(
    "/ai_short_description",
    response_model=ShortDescriptionResponse,
    summary="Generate short AI description",
    description="Генерирует короткое AI-описание по file_id ранее загруженного DOCX-файла или по переданному тексту.",
    status_code=status.HTTP_200_OK,
)
async def ai_short_description(
        request: GenerateFileRequest,
        current_user: User = Depends(require_gateway_user),
):
    """
    Эндпоинт принимает file_id или instruction_text и запускает только генерацию AI-описания.
    """
    try:
        markdown = _resolve_ai_description_markdown(request=request, owner_id=str(current_user.id))

        if request.product_type == AiDescriptionProductType.NON_MEDICINE:
            if request.non_medicine_category is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Для нелекарственного препарата нужно выбрать категорию",
                )

            use_case = NonMedicineShortDescriptionUseCase(DocxToMdConverter())
            description = await use_case.generate_from_markdown(
                md=markdown,
                category=request.non_medicine_category,
            )
        else:
            use_case = ShortDescriptionUseCase(DocxToMdConverter())
            description = await use_case.generate_from_markdown(markdown)

        return ShortDescriptionResponse(description=description)

    except Exception as e:
        print("ERROR:", e)
        traceback.print_exc()
        raise


def _require_file_id(request: GenerateFileRequest) -> str:
    if request.file_id:
        return request.file_id
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail="Для генерации инструкции нужно передать file_id",
    )


def _resolve_ai_description_markdown(request: GenerateFileRequest, owner_id: str) -> str:
    instruction_text = " ".join((request.instruction_text or "").split())
    has_file = bool(request.file_id)
    has_text = bool(instruction_text)

    if has_file == has_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Передайте ровно один источник инструкции: file_id или instruction_text",
        )

    if has_text:
        return request.instruction_text or ""

    generated_file = _get_generated_file_or_404(
        file_id=request.file_id or "",
        owner_id=owner_id,
    )
    return generated_file.markdown


def _get_generated_file_or_404(file_id: str, owner_id: str):
    generated_file = generated_file_storage.get(file_id=file_id, owner_id=owner_id)

    if generated_file is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Файл не найден или срок хранения истек",
        )

    return generated_file
