"""Manual FIT/GPX/TCX upload endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request

from opentrainer.api.deps import get_config
from opentrainer.api.schemas.imports import ImportResponse
from opentrainer.api.services.imports import MAX_IMPORT_BYTES, import_upload

router = APIRouter(prefix="/api/v1", tags=["imports"])


@router.post("/import/{file_format}", response_model=ImportResponse)
async def import_activity(
    request: Request,
    file_format: str,
    filename: Annotated[str | None, Query(max_length=255)] = None,
) -> dict:
    del filename  # The content-addressed raw path never trusts a client filename.
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > MAX_IMPORT_BYTES:
                from opentrainer.api.errors import ApiError

                raise ApiError(
                    "upload_too_large",
                    "Upload exceeds the 25 MiB size limit.",
                    status_code=413,
                )
        except ValueError:
            pass
    body = await request.body()
    return import_upload(get_config(request), file_format, body)
