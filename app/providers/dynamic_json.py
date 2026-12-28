import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
from jsonpath_ng import parse as parse_jsonpath

from app.core.errors import GatewayError
from app.providers.base import BaseProvider, NormalizedRequest, NormalizedResponse


class DynamicJsonProvider(BaseProvider):
    def _err(
        self,
        status_code: int,
        code: str,
        message: str,
        error_type: str = "upstream_error",
    ) -> GatewayError:
        return GatewayError(
            status_code=status_code,
            code=code,
            message=message,
            error_type=error_type,
            provider=self.config.name,
        )

    def _build_url(self) -> str:
        return f"{self.config.base_url.rstrip('/')}/{self.config.endpoint_path.lstrip('/')}"

    def _build_auth(self) -> tuple[dict[str, str], dict[str, str]]:
        headers: dict[str, str] = {}
        params: dict[str, str] = {}
        mode, key, key_name = (
            self.config.auth_mode,
            self.config.api_key,
            self.config.auth_key_name,
        )
        if mode == "bearer" and key:
            headers["Authorization"] = f"Bearer {key}"
        elif mode == "header" and key and key_name:
            headers[key_name] = key
        elif mode == "query" and key and key_name:
            params[key_name] = key
        return headers, params

    def _render_template(
        self, template: Any, context: dict[str, Any], omit_null: bool = True
    ) -> Any:
        if isinstance(template, str):
            stripped = template.strip()
            # ตรงทั้งช่อง เช่น "{{messages}}" -> คืนค่าตามชนิดเดิม (list/int/None)
            if (
                stripped.startswith("{{")
                and stripped.endswith("}}")
                and stripped.count("{{") == 1
            ):
                key = stripped[2:-2].strip()
                return context.get(key)
            # ข้อความผสม เช่น "prefix-{{model}}" -> แทนเฉพาะจุดที่เป็น placeholder
            result = template
            for k, v in context.items():
                placeholder = f"{{{{{k}}}}}"
                if placeholder in result:
                    result = result.replace(placeholder, "" if v is None else str(v))
            return result

        if isinstance(template, list):
            return [
                self._render_template(item, context, omit_null) for item in template
            ]

        if isinstance(template, dict):
            rendered: dict[str, Any] = {}
            for k, v in template.items():
                value = self._render_template(v, context, omit_null)
                if omit_null and value is None:
                    continue
                rendered[k] = value
            return rendered

        return template

    def _build_payload(self, req: NormalizedRequest) -> dict[str, Any]:
        mapping = self.config.mapping
        req_template = mapping.get("request_template")
        if not isinstance(req_template, dict):
            raise self._err(
                500,
                "invalid_mapping",
                "mapping.request_template must be a dict",
                error_type="configuration_error",
            )

        omit_null = bool(mapping.get("omit_null", True))
        role_map = mapping.get("role_map")
        item_template = mapping.get("message_item_template")

        mapped_messages: list[Any] = []
        for msg in req.messages:
            if not isinstance(msg, dict):
                continue
            role = str(msg.get("role", "user"))
            if isinstance(role_map, dict):
                role = str(role_map.get(role, role))
            content = "" if msg.get("content") is None else msg.get("content")

            if isinstance(item_template, dict):
                mapped_messages.append(
                    self._render_template(
                        item_template,
                        {"role": role, "content": content},
                        omit_null,
                    )
                )
            else:
                mapped_messages.append({"role": role, "content": content})

        context: dict[str, Any] = {
            "model": req.model,
            "messages": mapped_messages,
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
        }
        return self._render_template(req_template, context, omit_null)

    def _extract_path(self, data: Any, path: Any) -> Any:
        if not isinstance(path, str) or not path.strip():
            return None
        try:
            matches = parse_jsonpath(path).find(data)
        except Exception as exc:
            raise self._err(
                500,
                "invalid_mapping",
                f"Invalid JSONPath '{path}': {exc}",
                error_type="configuration_error",
            )
        if not matches:
            return None
        return matches[0].value

    def _raise_upstream_error(self, status_code: int, raw_body: bytes) -> None:
        message = f"Upstream provider returned HTTP {status_code}"
        resp_map = self.config.mapping.get("response")
        err_path = (
            resp_map.get("error_message") if isinstance(resp_map, dict) else None
        )
        try:
            data = json.loads(raw_body.decode("utf-8", errors="replace"))
            if isinstance(data, dict) and err_path:
                extracted = self._extract_path(data, err_path)
                if extracted:
                    message = str(extracted)
        except ValueError:
            pass

        if status_code == 400:
            out_status, code = 400, "upstream_bad_request"
        elif status_code in (401, 403):
            out_status, code = 502, "upstream_auth_error"
        elif status_code == 429:
            out_status, code = 429, "rate_limit_exceeded"
        elif status_code >= 500:
            out_status, code = 502, "upstream_server_error"
        else:
            out_status, code = 502, "upstream_error"

        raise self._err(out_status, code, message)

    async def chat(self, req: NormalizedRequest) -> NormalizedResponse:
        url = self._build_url()
        headers, params = self._build_auth()
        payload = self._build_payload(req)

        try:
            async with httpx.AsyncClient(timeout=self.config.timeout_seconds) as client:
                resp = await client.post(
                    url, headers=headers, params=params, json=payload
                )
        except httpx.TimeoutException:
            raise self._err(504, "upstream_timeout", "Upstream provider timed out")
        except httpx.RequestError as exc:
            raise self._err(
                502,
                "upstream_connection_error",
                f"Could not connect to provider: {exc}",
            )

        if resp.status_code >= 400:
            self._raise_upstream_error(resp.status_code, resp.content)

        try:
            data = resp.json()
        except ValueError:
            raise self._err(
                502, "invalid_upstream_response", "Upstream returned invalid JSON"
            )

        resp_map = self.config.mapping.get("response")
        if not isinstance(resp_map, dict):
            raise self._err(
                500,
                "invalid_mapping",
                "mapping.response must be a dict",
                error_type="configuration_error",
            )
        if not isinstance(data, dict):
            raise self._err(
                502,
                "invalid_upstream_response",
                "Upstream response must be a JSON object",
            )

        raw_content = self._extract_path(data, resp_map.get("content"))
        blocked = bool(self._extract_path(data, resp_map.get("blocked")))
        if raw_content is None and not blocked:
            raise self._err(
                502,
                "invalid_upstream_response",
                "Could not extract reply content from upstream response",
            )
        content = "" if raw_content is None else str(raw_content)

        raw_reason = self._extract_path(data, resp_map.get("finish_reason"))
        finish_reason = (
            str(raw_reason)
            if raw_reason
            else ("content_filter" if blocked else "stop")
        )
        reason_map = self.config.mapping.get("finish_reason_map")
        if isinstance(reason_map, dict) and finish_reason in reason_map:
            finish_reason = str(reason_map[finish_reason])

        prompt_tokens = int(
            self._extract_path(data, resp_map.get("prompt_tokens")) or 0
        )
        completion_tokens = int(
            self._extract_path(data, resp_map.get("completion_tokens")) or 0
        )
        raw_total = self._extract_path(data, resp_map.get("total_tokens"))
        total_tokens = int(raw_total or (prompt_tokens + completion_tokens))

        raw_id = self._extract_path(data, resp_map.get("id"))
        raw_model = self._extract_path(data, resp_map.get("model"))

        return NormalizedResponse(
            id=str(raw_id) if raw_id else "",
            model=str(raw_model) if raw_model else req.model,
            content=content,
            finish_reason=finish_reason,
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
        )

    def chat_stream(
        self, req: NormalizedRequest
    ) -> AsyncIterator[dict[str, Any]]:
        raise self._err(
            400,
            "streaming_not_supported",
            f"Provider '{self.config.name}' does not support streaming",
            error_type="invalid_request_error",
        )
