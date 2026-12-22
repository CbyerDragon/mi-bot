from __future__ import annotations

import httpx

from app.config import BASE_URL, DEEPSEEK_API_KEY, DEEPSEEK_MODEL

SYSTEM_PROMPT = "你是一个简洁、友好、适合语音播报的中文助手。回答尽量口语化，不要太长。"


async def ask_deepseek(user_text: str) -> str:
    """调用 DeepSeek Chat Completions API。"""
    text = (user_text or "").strip()
    if not text:
        return "我没有听清楚，你可以再说一遍。"

    payload = {
        "model": DEEPSEEK_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        "temperature": 0.7,
        "max_tokens": 800,
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(f"{BASE_URL}/chat/completions", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
    return data["choices"][0]["message"]["content"].strip()
