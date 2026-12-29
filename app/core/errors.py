import uuid

from fastapi import Request
from fastapi.responses import JSONResponse


class GatewayError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        error_type: str | None = None,
        provider: str | None = None,
        request_id: str | None = None,
        retryable: bool | None = None,
        retry_after: int | None = None,
        detail: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.error_type = error_type
        self.provider = provider
        self.request_id = request_id or f"req_{uuid.uuid4().hex[:16]}"
        self.retryable = (
            retryable if retryable is not None else status_code in (429, 502, 503, 504)
        )
        self.retry_after = retry_after
        # ข้อความดิบจากค่ายปลายทาง: อาจมีค่าลับ ห้ามใส่ใน to_payload()
        self.detail = detail

    def to_payload(self) -> dict[str, str | bool | int | None]:
        return {
            "request_id": self.request_id,
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
            "retry_after": self.retry_after,
        }


async def gateway_error_handler(
    _request: Request, exc: GatewayError
) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_payload())
