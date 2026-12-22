"""Demo 配置文件。

API Key 从环境变量读取，请不要把真实 key 提交到 Git。
"""
from __future__ import annotations

import os

# 火山 / 豆包语音 API Key：环境变量 VOLC_API_KEY
VOLC_API_KEY_NAME = "api-key-20260703162452"
VOLC_API_KEY = os.environ.get("VOLC_API_KEY", "")

# DeepSeek：环境变量 DEEPSEEK_API_KEY_6
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY_6", "")
BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-chat"

# ASR 极速识别 HTTP
ASR_FLASH_URL = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/recognize/flash"
ASR_RESOURCE_ID = "volc.bigasr.auc_turbo"

# 单向 HTTP Chunked TTS：一次性输入完整文本，后端收集流式 MP3 后返回给前端
TTS_UNI_URL = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"
TTS_RESOURCE_ID = "seed-tts-1.0"
TTS_SPEAKER = "zh_female_tianmeixiaoyuan_moon_bigtts"
TTS_FORMAT = "mp3"
TTS_SAMPLE_RATE = 24000
