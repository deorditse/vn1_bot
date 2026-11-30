from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from app.api.dependencies.auth import require_auth
from app.use_cases.proxy_generator import ProxyGeneratorUseCase
from domain.auth import User

router = APIRouter()
public_router = APIRouter()


async def _proxy_description_batch(
    request: Request,
    current_user: User,
) -> Response:
    return await ProxyGeneratorUseCase().execute(
        request=request,
        path=request.url.path.lstrip("/"),
        current_user=current_user,
    )


@public_router.post("/description-batches", response_class=Response)
async def start_description_batch(
    request: Request,
    current_user: Annotated[User, Depends(require_auth)],
) -> Response:
    return await _proxy_description_batch(request, current_user)


@public_router.get("/description-batches/{job_id}", response_class=Response)
async def get_description_batch(
    job_id: str,
    request: Request,
    current_user: Annotated[User, Depends(require_auth)],
) -> Response:
    del job_id
    return await _proxy_description_batch(request, current_user)


@public_router.post("/description-batches/{job_id}/cancel", response_class=Response)
async def cancel_description_batch(
    job_id: str,
    request: Request,
    current_user: Annotated[User, Depends(require_auth)],
) -> Response:
    del job_id
    return await _proxy_description_batch(request, current_user)


@public_router.get("/description-batches/{job_id}/result", response_class=Response)
async def get_description_batch_result(
    job_id: str,
    request: Request,
    current_user: Annotated[User, Depends(require_auth)],
) -> Response:
    del job_id
    return await _proxy_description_batch(request, current_user)


@public_router.post(
    "/generate-description",
    response_class=Response,
    summary="Генерация описаний из сырой разметки",
    description=(
        "Принимает XLS/XLSX-файл или JSON с полями id и raw_description, "
        "проксирует запрос в generator и возвращает XLSX-файл."
    ),
)
async def generate_description(
    request: Request,
    current_user: Annotated[User, Depends(require_auth)],
) -> Response:
    return await ProxyGeneratorUseCase().execute(
        request=request,
        path="generate-description",
        current_user=current_user,
    )


@router.api_route(
    "/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    response_class=Response,
    summary="Проксирование generator",
    description="Проксирует generator endpoints и добавляет доверенные user headers после проверки авторизации.",
    include_in_schema=False,
)
async def proxy_generator(
    path: str,
    request: Request,
    current_user: Annotated[User, Depends(require_auth)],
) -> Response:
    return await ProxyGeneratorUseCase().execute(request=request, path=path, current_user=current_user)
