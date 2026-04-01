import dataclasses
import threading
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
class AppCfg:
    api: APIConfig = dataclasses.field(default_factory=APIConfig)
    paths: PathsConfig = dataclasses.field(default_factory=PathsConfig)
    prompt_paths: PromptPaths = dataclasses.field(default_factory=PromptPaths)
    run: RunConfig = dataclasses.field(default_factory=RunConfig)
    models: Dict[str, LLMConfig] = dataclasses.field(default_factory=dict)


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
        self.clients = []  # 客户端池
        self.cfg = cfg
        self.system_prompt = system_prompt
        self.name = name
        self.client_index = 0  # 当前使用的客户端索引
        self._lock = threading.Lock()  # 线程锁，保护共享状态

    def set_clients(self, clients):
        """设置客户端池"""
        with self._lock:
            self.clients = clients

    def get_next_client(self):
        """获取下一个客户端（轮询）- 线程安全"""
        with self._lock:
            if not self.clients:
                return self.client
            self.client_index = (self.client_index + 1) % len(self.clients)
            return self.clients[self.client_index]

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
                return content
            except Exception as e:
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

    return AppCfg(
        api=api,
        paths=paths,
        prompt_paths=prompt_paths,
        run=run,
        models=models,
    )