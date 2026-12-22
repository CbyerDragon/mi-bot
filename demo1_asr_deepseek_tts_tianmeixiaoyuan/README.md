# Demo 1：ASR → DeepSeek → 豆包单向 HTTP TTS

这个 demo 的链路是：

```text
浏览器录音 → FastAPI 后端 → 豆包 ASR 极速识别 HTTP → DeepSeek 生成回复 → 豆包 V3 HTTP Chunked 单向 TTS（Resource-Id: seed-tts-1.0） → 浏览器播放 MP3
```

本版本已把 TTS 音色改为：

```text
zh_female_tianmeixiaoyuan_moon_bigtts
```

TTS 接口使用：

```text
https://openspeech.bytedance.com/api/v3/tts/unidirectional
```

## 运行

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
```

浏览器打开：

```text
http://127.0.0.1:8001
```

Windows 也可以直接双击 `run.bat`。

## 关键配置

在 `app/config.py` 中修改音色：

```python
TTS_RESOURCE_ID = "seed-tts-1.0"
TTS_SPEAKER = "zh_female_tianmeixiaoyuan_moon_bigtts"
TTS_FORMAT = "mp3"
TTS_SAMPLE_RATE = 24000
```

如果返回：

```text
speaker permission denied
```

一般是该音色未授权，或者 `X-Api-Resource-Id` 与音色所属模型版本仍不匹配。当前版本已经改为 `seed-tts-1.0`；如果仍报错，请在控制台确认 `zh_female_tianmeixiaoyuan_moon_bigtts` 是否已授权到当前 API Key，或尝试改回控制台显示的对应资源 ID。

## 文件说明

```text
app/config.py                 硬编码 key 与接口配置
app/services/volc_asr.py      豆包录音文件极速识别 HTTP
app/services/deepseek_chat.py DeepSeek Chat API
app/services/volc_tts.py      豆包 V3 HTTP Chunked 单向 TTS
app/main.py                   FastAPI 后端
app/static/*                  本地前端页面
requirements.txt              Python 依赖
```

## 注意

这个 demo 为了简洁，后端会先收集 TTS 返回的 chunked 音频流，再一次性把 base64 MP3 返回前端播放。它不是“边合成边播放”的前端流式播放版本。
