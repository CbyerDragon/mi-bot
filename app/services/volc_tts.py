from __future__ import annotations

import base64
import json
from typing import Any

import httpx


_AUDIO_MIME = {
    "mp3": "audio/mpeg",
    "mpeg": "audio/mpeg",
    "wav": "audio/wav",
    "pcm": "audio/pcm",
    "ogg_opus": "audio/ogg",
    "ogg": "audio/ogg",
}


async def synthesize_to_audio_base64(
    text: str,
    volc_api_key: str,
    tts_uni_url: str,
    tts_resource_id: str,
    tts_speaker: str,
    tts_format: str,
    tts_sample_rate: int
) -> tuple[str | None, str, str]:
    clean_text = (text or "").strip()
    mime = _AUDIO_MIME.get(tts_format, "audio/mpeg")
    if not clean_text:
        return None, mime, "empty_text"

    headers = {
        "x-api-key": volc_api_key,
        "X-Api-Resource-Id": tts_resource_id,
        "Connection": "keep-alive",
        "Content-Type": "application/json",
    }

    payload = {
        "req_params": {
            "text": clean_text,
            "speaker": tts_speaker,
            "additions": json.dumps(
                {
                    "disable_markdown_filter": True,
                    "enable_language_detector": True,
                    "enable_latex_tn": True,
                    "disable_default_bit_rate": True,
                    "max_length_to_filter_parenthesis": 0,
                    "cache_config": {"text_type": 1, "use_cache": False},
                },
                ensure_ascii=False,
            ),
            "audio_params": {
                "format": tts_format,
                "sample_rate": tts_sample_rate,
            },
        }
    }

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(tts_uni_url, headers=headers, json=payload)
    except Exception as exc:
        return None, mime, f"tts_exception: {exc}"

    if resp.status_code >= 400:
        error_text = resp.text[:500]
        return None, mime, f"tts_http_{resp.status_code}: {error_text}"

    text_content = resp.text.strip()
    if not text_content:
        return None, mime, "tts_empty_response"

    lines = text_content.split("\n")
    audio_b64_parts: list[str] = []

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
            code = data.get("code")
            if code == 0 and "data" in data:
                data_val = data["data"]
                if isinstance(data_val, str) and data_val:
                    audio_b64_parts.append(data_val)
        except json.JSONDecodeError:
            continue

    if audio_b64_parts:
        full_audio_b64 = "".join(audio_b64_parts)
        try:
            audio_bytes = base64.b64decode(full_audio_b64)
            return base64.b64encode(audio_bytes).decode("utf-8"), mime, "ok"
        except Exception as e:
            return None, mime, f"tts_decode_error: {e}"

    return None, mime, f"tts_no_audio_returned: {text_content[:500]}"