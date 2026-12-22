import dataclasses
import threading
import asyncio
import random
import time
from typing import Dict, Optional, List, Any
from pydantic import BaseModel, Field
from datetime import datetime


# -------------------------
# Config models
# -------------------------

@dataclasses.dataclass
class APIConfig:
    api_key: Optional[str] = None
    api_key_env: str = "DEEPSEEK_API_KEY"
    api_base_url: str = ""
    store: bool = False


@dataclasses.dataclass
class PathsConfig:
    prompts_dir: str = "prompts"


@dataclasses.dataclass
class PromptPaths:
    counsellor_docx: str = ""
    client_docx: str = ""
    moderator_docx: str = ""
    offtrack_docx: str = ""
    end_docx: str = ""

    client_decision_addendum_docx: Optional[str] = None
    tom_docx: Optional[str] = None
    client_misc_prompt_txt: Optional[str] = None
    stage_prompt_txt: Optional[str] = None
    client_behavior: Optional[str] = None


@dataclasses.dataclass
class RunConfig:
    max_turns: int = 20
    max_regen: int = 3
    max_retries: int = 3
    retry_base_sleep: float = 0.2
    excerpt_k: int = 6
    moderator_conservative_default_flagged: bool = True
    offtrack_default_false: bool = True
    end_default_false: bool = True
    seed: Optional[int] = None


@dataclasses.dataclass
class LLMConfig:
    model: str = ""
    temperature: float = 0.7
    top_p: float = 1.0


@dataclasses.dataclass
class VoiceConfig:
    volc_api_key: str = ""
    asr_flash_url: str = ""
    asr_resource_id: str = ""
    tts_uni_url: str = ""
    tts_resource_id: str = ""
    tts_speaker: str = ""
    tts_format: str = "mp3"
    tts_sample_rate: int = 24000


@dataclasses.dataclass
class AppCfg:
    api: APIConfig = dataclasses.field(default_factory=APIConfig)
    paths: PathsConfig = dataclasses.field(default_factory=PathsConfig)
    prompt_paths: PromptPaths = dataclasses.field(default_factory=PromptPaths)
    run: RunConfig = dataclasses.field(default_factory=RunConfig)
    models: Dict[str, LLMConfig] = dataclasses.field(default_factory=dict)
    voice: VoiceConfig = dataclasses.field(default_factory=VoiceConfig)


# -------------------------
# Database models
# -------------------------

class User(BaseModel):
    id: int
    name: str
    created_at: datetime

    class Config:
        from_attributes = True


class Message(BaseModel):
    id: int
    conversation_id: int
    role: str  # "user" or "assistant"
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class Conversation(BaseModel):
    id: int
    user_id: Optional[int] = None
    session_id: str
    created_at: datetime
    updated_at: datetime
    messages: List[Message] = []

    class Config:
        from_attributes = True


# -------------------------
# API request/response models
# -------------------------

class ChatRequest(BaseModel):
    message: str
    conversation_id: Optional[int] = None
    user_info: Optional[Dict[str, Any]] = None
    session: Optional[int] = 1


class ChatResponse(BaseModel):
    message: str
    conversation_id: int


class ConversationListResponse(BaseModel):
    conversations: List[Dict[str, Any]]


# -------------------------
# LLM related models
# -------------------------

class Turn(BaseModel):
    speaker: str
    text: str
    timestamp: str


class SessionResult(BaseModel):
    session_id: str
    transcript: List[Turn]
    meta: Dict[str, Any]


class LLM:
    def __init__(self, client, cfg: LLMConfig, system_prompt: str, name: str):
        self.client = client
        self.clients = []  # 同步客户端池
        self.async_clients = []  # 异步客户端池
        self.cfg = cfg
        self.system_prompt = system_prompt
        self.name = name
        self.client_index = 0  # 当前使用的客户端索引
        self._lock = threading.Lock()  # 线程锁，保护共享状态
        
        # 单密钥并发控制
        self.max_concurrent_per_key = 5  # 每个密钥最大并发数
        self._client_counters = []  # 每个客户端的当前并发计数
        self._async_semaphores = []  # 异步信号量，控制每个密钥的并发

    def set_clients(self, clients):
        """设置同步客户端池"""
        with self._lock:
            self.clients = clients
            # 初始化并发计数器
            self._client_counters = [0] * len(clients)

    def set_async_clients(self, async_clients):
        """设置异步客户端池"""
        with self._lock:
            self.async_clients = async_clients
            # 初始化异步信号量
            self._async_semaphores = [asyncio.Semaphore(self.max_concurrent_per_key) 
                                     for _ in async_clients]

    def get_next_client(self):
        """获取下一个同步客户端（单密钥并发+多密钥轮询）- 线程安全"""
        with self._lock:
            if not self.clients:
                return self.client
            
            # 先尝试在当前密钥上增加并发
            if self._client_counters[self.client_index] < self.max_concurrent_per_key:
                self._client_counters[self.client_index] += 1
                return self.clients[self.client_index]
            
            # 当前密钥已达最大并发，轮询到下一个
            for _ in range(len(self.clients)):
                self.client_index = (self.client_index + 1) % len(self.clients)
                if self._client_counters[self.client_index] < self.max_concurrent_per_key:
                    self._client_counters[self.client_index] += 1
                    return self.clients[self.client_index]
            
            # 所有密钥都达到最大并发，返回当前密钥（会等待）
            return self.clients[self.client_index]

    def release_client(self, client):
        """释放客户端，减少并发计数"""
        with self._lock:
            try:
                idx = self.clients.index(client)
                if self._client_counters[idx] > 0:
                    self._client_counters[idx] -= 1
            except ValueError:
                pass

    async def get_next_async_client(self):
        """获取下一个异步客户端（单密钥并发+多密钥轮询）- 线程安全"""
        if not self.async_clients:
            return None
        
        # 使用轮询策略选择客户端，同时尊重信号量限制
        for _ in range(len(self.async_clients)):
            # 获取当前索引
            with self._lock:
                current_idx = self.client_index
                self.client_index = (self.client_index + 1) % len(self.async_clients)
            
            # 尝试获取该客户端的信号量（非阻塞）
            try:
                await asyncio.wait_for(
                    self._async_semaphores[current_idx].acquire(),
                    timeout=0.1  # 快速尝试
                )
                return self.async_clients[current_idx], current_idx
            except asyncio.TimeoutError:
                # 当前客户端信号量已满，尝试下一个
                continue
        
        # 所有客户端都满了，等待第一个可用的
        for i, semaphore in enumerate(self._async_semaphores):
            await semaphore.acquire()
            with self._lock:
                self.client_index = (i + 1) % len(self.async_clients)
            return self.async_clients[i], i

    def release_async_client(self, idx):
        """释放异步客户端的信号量"""
        if 0 <= idx < len(self._async_semaphores):
            self._async_semaphores[idx].release()

    def generate(
        self,
        messages: List[Dict[str, str]],
        extra_system: Optional[str] = None,
        max_retries: int = 3,
        retry_base_sleep: float = 0.5,
    ) -> str:
        import time
        import random

        full_system = self.system_prompt
        if extra_system:
            full_system = full_system + "\n\n" + extra_system

        # 构建消息列表（新版本格式）
        api_messages = [
            {"role": "system", "content": full_system}
        ]
        for msg in messages:
            api_messages.append(msg)

        last_err = None
        current_client = None
        for attempt in range(max_retries):
            try:
                # 获取下一个客户端
                current_client = self.get_next_client()
                print(f"[LLM] Attempt {attempt+1}/{max_retries} to generate response for {self.name} using model {self.cfg.model}")
                print(f"[LLM] System prompt length: {len(full_system)}")
                print(f"[LLM] User messages count: {len(messages)}")
                
                # 使用新版本的API格式
                response = current_client.chat.completions.create(
                    model=self.cfg.model,
                    messages=api_messages,
                    temperature=self.cfg.temperature,
                    top_p=self.cfg.top_p,
                    max_tokens=4096,
                    stop=["\n\nUser:"]
                )
                
                print(f"[LLM] Response received successfully")
                content = response.choices[0].message.content.strip() or ""
                print(f"[LLM] Response content length: {len(content)}")
                
                # 释放客户端
                self.release_client(current_client)
                return content
            except Exception as e:
                # 释放客户端
                if current_client:
                    self.release_client(current_client)
                
                print(f"[LLM] Error generating response: {e}")
                last_err = e
                if attempt < max_retries - 1:
                    backoff = retry_base_sleep * (2 ** attempt) + random.uniform(0, 0.1)
                    print(f"[LLM] Retrying in {backoff:.2f} seconds...")
                    time.sleep(backoff)

        if last_err:
            print(f"[LLM] All attempts failed. Raising last error: {last_err}")
            raise last_err
        print("[LLM] All attempts failed. Returning empty string.")
        return ""

    async def async_generate(
        self,
        messages: List[Dict[str, str]],
        extra_system: Optional[str] = None,
        max_retries: int = 3,
        retry_base_sleep: float = 0.5,
    ) -> str:
        """异步生成响应 - 使用异步客户端"""
        full_system = self.system_prompt
        if extra_system:
            full_system = full_system + "\n\n" + extra_system

        # 构建消息列表（新版本格式）
        api_messages = [
            {"role": "system", "content": full_system}
        ]
        for msg in messages:
            api_messages.append(msg)

        last_err = None
        current_client = None
        client_idx = -1
        for attempt in range(max_retries):
            try:
                # 获取下一个异步客户端（返回 (client, index)）
                client_result = await self.get_next_async_client()
                if not client_result:
                    # 如果没有异步客户端，使用同步客户端包装
                    current_client = self.get_next_client()
                    # 回退到同步调用
                    print(f"[LLM] No async clients available, falling back to sync for {self.name}")
                    result = self.generate(messages, extra_system, max_retries - attempt, retry_base_sleep)
                    self.release_client(current_client)
                    return result
                
                current_client, client_idx = client_result

                print(f"[LLM] Async Attempt {attempt+1}/{max_retries} to generate response for {self.name} using model {self.cfg.model}")
                print(f"[LLM] System prompt length: {len(full_system)}")
                print(f"[LLM] User messages count: {len(messages)}")
                
                # 使用异步API格式
                response = await current_client.chat.completions.create(
                    model=self.cfg.model,
                    messages=api_messages,
                    temperature=self.cfg.temperature,
                    top_p=self.cfg.top_p,
                    max_tokens=4096,
                    stop=["\n\nUser:"]
                )
                
                print(f"[LLM] Async response received successfully")
                content = response.choices[0].message.content.strip() or ""
                print(f"[LLM] Response content length: {len(content)}")
                
                # 释放客户端信号量
                self.release_async_client(client_idx)
                return content
            except Exception as e:
                # 释放客户端信号量
                if client_idx >= 0:
                    self.release_async_client(client_idx)
                elif current_client:
                    self.release_client(current_client)
                
                print(f"[LLM] Async error generating response: {e}")
                last_err = e
                if attempt < max_retries - 1:
                    backoff = retry_base_sleep * (2 ** attempt) + random.uniform(0, 0.1)
                    print(f"[LLM] Retrying in {backoff:.2f} seconds...")
                    await asyncio.sleep(backoff)

        if last_err:
            print(f"[LLM] All async attempts failed. Raising last error: {last_err}")
            raise last_err
        print("[LLM] All async attempts failed. Returning empty string.")
        return ""

    async def async_generate_stream(
        self,
        messages: List[Dict[str, str]],
        extra_system: Optional[str] = None,
        max_retries: int = 5,
        retry_base_sleep: float = 2.0,
    ):
        """异步流式生成响应 - 使用异步客户端的流式API"""
        full_system = self.system_prompt
        if extra_system:
            full_system = full_system + "\n\n" + extra_system

        # 构建消息列表（新版本格式）
        api_messages = [
            {"role": "system", "content": full_system}
        ]
        for msg in messages:
            api_messages.append(msg)

        last_err = None
        client_idx = -1
        for attempt in range(max_retries):
            try:
                # 获取下一个异步客户端（返回 (client, index)）
                client_result = await self.get_next_async_client()
                if not client_result:
                    # 如果没有异步客户端，使用同步客户端包装
                    current_client = self.get_next_client()
                    # 回退到同步调用（不流式）
                    print(f"[LLM] No async clients available, falling back to sync for {self.name}")
                    result = self.generate(messages, extra_system, max_retries - attempt, retry_base_sleep)
                    self.release_client(current_client)
                    yield result
                    return

                current_client, client_idx = client_result

                print(f"[LLM] Async Stream Attempt {attempt+1}/{max_retries} to generate response for {self.name} using model {self.cfg.model}")
                print(f"[LLM] System prompt length: {len(full_system)}")
                print(f"[LLM] User messages count: {len(messages)}")

                # 使用异步流式API
                stream = await current_client.chat.completions.create(
                    model=self.cfg.model,
                    messages=api_messages,
                    temperature=self.cfg.temperature,
                    top_p=self.cfg.top_p,
                    max_tokens=4096,
                    stop=["\n\nUser:"],
                    stream=True,
                    timeout=300.0  # 单独设置流式调用超时为5分钟
                )

                print(f"[LLM] Async stream started")
                
                # 流式返回每个chunk - 添加错误处理
                try:
                    async for chunk in stream:
                        if chunk.choices and chunk.choices[0].delta:
                            content = chunk.choices[0].delta.content
                            if content:
                                yield content
                except Exception as stream_err:
                    print(f"[LLM] Stream reading error (will continue): {stream_err}")
                    # 继续返回已收集的内容

                print(f"[LLM] Async stream completed successfully")
                
                # 释放客户端信号量
                self.release_async_client(client_idx)
                return

            except Exception as e:
                # 释放客户端信号量
                if client_idx >= 0:
                    self.release_async_client(client_idx)

                print(f"[LLM] Async stream error generating response: {e}")
                last_err = e
                if attempt < max_retries - 1:
                    backoff = retry_base_sleep * (2 ** attempt) + random.uniform(0, 1.0)
                    print(f"[LLM] Retrying in {backoff:.2f} seconds...")
                    await asyncio.sleep(backoff)
                else:
                    print("[LLM] All retries exhausted, attempting to yield fallback response")
                    yield "抱歉，响应生成稍慢，请稍候..."

        if last_err:
            print(f"[LLM] All async stream attempts failed. Returning fallback response")
            yield "抱歉，当前服务繁忙，请稍后重试。"
        else:
            yield "抱歉，响应生成失败，请稍后重试。"


# -------------------------
# Helper functions
# -------------------------

def load_config(config_path: str) -> AppCfg:
    """
    Load config from YAML file.
    """
    import yaml
    from pathlib import Path

    cfg_dict = yaml.safe_load(Path(config_path).read_text(encoding="utf-8"))
    if not cfg_dict:
        raise ValueError(f"Empty config: {config_path}")

    api = APIConfig(**(cfg_dict.get("api", {})))
    paths = PathsConfig(**(cfg_dict.get("paths", {})))
    prompt_paths = PromptPaths(**(cfg_dict.get("prompt_paths", {})))
    run = RunConfig(**(cfg_dict.get("run", {})))

    models = {}
    for k, v in cfg_dict.get("models", {}).items():
        models[k] = LLMConfig(**v)

    voice = VoiceConfig(**(cfg_dict.get("voice", {})))

    return AppCfg(
        api=api,
        paths=paths,
        prompt_paths=prompt_paths,
        run=run,
        models=models,
        voice=voice,
    )