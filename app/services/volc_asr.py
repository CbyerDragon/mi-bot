from __future__ import annotations

import base64
import uuid
from typing import Any

import httpx


def _extract_text(data: dict[str, Any]) -> str:
    result = data.get("result") or {}
    text = result.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    utterances = result.get("utterances") or []
    if isinstance(utterances, list):
        return "".join(str(item.get("text", "")) for item in utterances).strip()
    return ""


async def transcribe_audio_bytes(
    audio_bytes: bytes,
    volc_api_key: str,
    asr_flash_url: str,
    asr_resource_id: str
) -> str:
    if not audio_bytes:
        raise ValueError("音频为空")

    audio_b64 = base64.b64encode(audio_bytes).decode("utf-8")
    request_id = str(uuid.uuid4())
    headers = {
        "X-Api-Key": volc_api_key,
        "X-Api-Resource-Id": asr_resource_id,
        "X-Api-Request-Id": request_id,
        "X-Api-Sequence": "-1",
        "Content-Type": "application/json",
    }
    payload = {
        "user": {"uid": volc_api_key},
        "audio": {"data": audio_b64},
        "request": {
            "model_name": "bigmodel",
            "enable_itn": True,
            "enable_punc": True,
            "enable_ddc": False,
        },
    }

    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(asr_flash_url, headers=headers, json=payload)

    status_code = resp.headers.get("X-Api-Status-Code")
    if status_code and status_code != "20000000":
        raise RuntimeError(
            f"ASR failed: code={status_code}, message={resp.headers.get('X-Api-Message')}, "
            f"logid={resp.headers.get('X-Tt-Logid')}, body={resp.text[:500]}"
        )
    resp.raise_for_status()
    text = _extract_text(resp.json())
    if not text:
        raise RuntimeError(f"ASR 没有返回可用文本：{resp.text[:500]}")
    return text