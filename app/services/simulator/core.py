import os
import random
import asyncio
from pathlib import Path
from typing import List, Dict, Any, Optional

import httpx

from app.models.models import AppCfg, LLM, SessionResult, Turn
from app.utils.tools import PromptStore, now_iso, strip_selected_lines, soft_strip

from .processors import Processors
from .validators import Validators
from .utils import Utils, DEFAULT_COUNSELLOR_FAREWELL_ADDENDUM


# 禁用代理，防止通过本地代理连接
os.environ.pop('HTTP_PROXY', '')
os.environ.pop('HTTPS_PROXY', '')
os.environ.pop('http_proxy', '')
os.environ.pop('https_proxy', '')

# 尝试导入OpenAI模块
try:
    from openai import OpenAI
    from openai import AsyncOpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    print("Warning: OpenAI module not found. Using dummy implementation.")
    OPENAI_AVAILABLE = False
    
    # 创建一个虚拟的OpenAI客户端类
    class DummyOpenAI:
        def __init__(self, *args, **kwargs):
            pass
        
        class Chat:
            def __init__(self, client):
                self.client = client
            
            def completions(self):
                return self
            
            def create(self, *args, **kwargs):
                class DummyResponse:
                    class DummyChoices:
                        class DummyMessage:
                            content = "抱歉，我现在无法处理你的请求。请稍后再试。"
                    choices = [DummyChoices()]
                return DummyResponse()
        
        @property
        def chat(self):
            return self.Chat(self)
    
    # 创建一个虚拟的异步OpenAI客户端类
    class DummyAsyncOpenAI:
        def __init__(self, *args, **kwargs):
            pass
        
        class Chat:
            def __init__(self, client):
                self.client = client
            
            def completions(self):
                return self
            
            async def create(self, *args, **kwargs):
                class DummyResponse:
                    class DummyChoices:
                        class DummyMessage:
                            content = "抱歉，我现在无法处理你的请求。请稍后再试。"
                    choices = [DummyChoices()]
                return DummyResponse()
        
        @property
        def chat(self):
            return self.Chat(self)
    
    OpenAI = DummyOpenAI
    AsyncOpenAI = DummyAsyncOpenAI


class MISimulator:
    """
    动机式访谈模拟器核心类
    """

    def __init__(self, cfg: AppCfg, base_dir: Path):
        """
        初始化模拟器

        Args:
            cfg: 应用配置
            base_dir: 基础目录
        """
        self.cfg = cfg
        self.base_dir = base_dir



        self.prompts = PromptStore((base_dir / cfg.paths.prompts_dir).resolve())

        # 初始化API客户端
        api_key = (cfg.api.api_key or "").strip() if cfg.api.api_key else ""
        if not api_key:
            api_key = (os.getenv(cfg.api.api_key_env) or "").strip()
        if not api_key:
            api_key = (os.getenv("DEEPSEEK_API_KEY") or os.getenv("OPENAI_API_KEY") or "").strip()
        if not api_key:
            # For testing purposes, use a dummy API key
            # In production, you should set the API key
            api_key = "dummy-api-key"
            print("Warning: No API key found. Using dummy API key for testing purposes.")

        # 配置OpenAI API（新版本格式）
        # 多API密钥支持，防止并发管制
        self.api_keys = [
            api_key,
            "sk-41aeaa95244f4efc9e14750e081bd22e",
            "sk-cef8fa7d57c14d2ba866957f3202f002",
            "sk-64927e15b32845c985eacb0193db424a",
            "sk-24feb0a2b61648d38bea631d69f96180",
            "sk-1e7e0556a3b2433f80393a6581c02c4e",
            "sk-b83822aef1a24d25b3b53ef7e1263d73",
            "sk-26c8bf061d544f908796aeac5e07294f",
            "sk-5f5d0a954b494c0a8938668a9804d953",
            "sk-b1871ff80ae84942b291d151b7bf3402",
            "sk-7bec48df2648475a8e43875402ebd32a"
        ]# 过滤空密钥
        self.api_keys = [key for key in self.api_keys if key and key.strip() != "dummy-api-key"]
        
        # 创建OpenAI客户端实例池
        self.clients = []
        for key in self.api_keys:
            client_kwargs = {
                "api_key": key
            }
            if cfg.api.api_base_url:
                client_kwargs["base_url"] = cfg.api.api_base_url
            # 传入一个不使用代理的 httpx 客户端
            http_client = httpx.Client(
                transport=httpx.HTTPTransport(),
                timeout=httpx.Timeout(connect=30.0, read=300.0, write=30.0, pool=30.0)
            )
            client_kwargs["http_client"] = http_client
            self.clients.append(OpenAI(**client_kwargs))
        
        # 默认使用第一个客户端
        self.client = self.clients[0] if self.clients else OpenAI(api_key="dummy-api-key")

        # 创建异步OpenAI客户端实例池
        self.async_clients = []
        for key in self.api_keys:
            async_client_kwargs = {
                "api_key": key,
                "timeout": httpx.Timeout(connect=30.0, read=300.0, write=30.0, pool=30.0)
            }
            if cfg.api.api_base_url:
                async_client_kwargs["base_url"] = cfg.api.api_base_url
            # 使用默认的HTTP配置，不传入自定义的httpx客户端（避免异步上下文问题）
            self.async_clients.append(AsyncOpenAI(**async_client_kwargs))

        # 加载提示词
        p = cfg.prompt_paths
        # 加载三次会话的提示词
        self.counsellor_prompts = {
            1: self.prompts.get("counsellor_prompt_zh_session1.txt"),
            2: self.prompts.get("counsellor_prompt_zh_session2.txt"),
            3: self.prompts.get("counsellor_prompt_zh_session3.txt")
        }
        # 默认使用第一次会话的提示词
        default_counsellor_prompt = self.counsellor_prompts.get(1)
        observer_prompt = self.prompts.get("observer_prompt_zh.txt")


        
        # 加载计划总结提示词
        self.plan_summary_prompt = self.prompts.get("plan_summary_prompt_zh.txt")

        self.opening_prompts = {}
        for session in range(1, 4):
            opening_file = getattr(p, f"opening_session{session}", None)
            if opening_file:
                try:
                    self.opening_prompts[session] = self.prompts.get(opening_file)
                except Exception as e:
                    print(f"Warning: Could not load opening prompt for session {session}: {e}")
                    self.opening_prompts[session] = ""

        # 初始化模型
        m = cfg.models
        required = ["counsellor"]
        for r in required:
            if r not in m or not m[r].model:
                raise ValueError(f"Missing required models.{r} in config (or empty model name).")

        # 为每个会话创建单独的counsellor模型
        self.counsellors = {}
        for session in range(1, 4):
            prompt = self.counsellor_prompts.get(session, default_counsellor_prompt)
            self.counsellors[session] = LLM(self.client, m["counsellor"], prompt, f"counsellor_session{session}")
            self.counsellors[session].set_clients(self.clients)

        # 初始化observer LLM
        observer_model = m.get("observer", m["counsellor"])  # 默认为counsellor模型
        self.observer = LLM(self.client, observer_model, observer_prompt, "observer")
        
        # 初始化计划总结模型
        plan_summary_model = m.get("plan_summary", m["counsellor"])  # 默认为counsellor模型
        self.plan_summary = LLM(self.client, plan_summary_model, self.plan_summary_prompt, "plan_summary")
        
        # 初始化计划分析模型
        plan_analysis_prompt = self.prompts.get("plan_analysis_prompt_zh.txt")
        self.plan_analysis = LLM(self.client, plan_summary_model, plan_analysis_prompt, "plan_analysis")

        # 设置客户端池
        for llm in [self.observer, self.plan_summary, self.plan_analysis]:
            llm.set_clients(self.clients)
            llm.set_async_clients(self.async_clients)
        
        # 为counsellors设置异步客户端池
        for session in self.counsellors.values():
            session.set_async_clients(self.async_clients)

        # 设置随机种子
        if cfg.run.seed is not None:
            random.seed(int(cfg.run.seed))
            try:
                import numpy as np
                np.random.seed(int(cfg.run.seed))
            except Exception:
                pass

        # 初始化各个模块
        self.processors = Processors(self)
        self.validators = Validators(self)
        self.utils = Utils(self)

    def process_message(self, message: str, history: List[Turn], user_info: Optional[Dict[str, Any]] = None, session: int = 1, previous_context: str = "") -> str:
        """
        Process a single client message and return the counsellor's response.
        Used for the API interface.
        同步版本，保持向后兼容
        
        Args:
            message: 用户消息
            history: 对话历史
            user_info: 用户信息
            session: 当前是第几次谈话 (1, 2, 3, 4)
            previous_context: 上一次谈话的核心要点
        """
        print(f"[DEBUG] Session: {session}, Previous context: {previous_context}")
        transcript = history.copy()
        logs: List[Dict[str, Any]] = []

        # Add client message to transcript
        transcript.append(Turn(speaker='client', text=message, timestamp=now_iso()))

        # Generate session ID with timestamp
        import datetime
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        session_id = f"{ts}_api"

        # Generate counsellor response directly
        try:
            result = self.validators.validate_counsellor_response(
                session_id, transcript, logs, 
                session=session,
                previous_context=previous_context,
                user_info=user_info
            )
            
            # 提取回应内容
            response = result.get("response", "")
            response = strip_selected_lines(response)

            # Ensure response is not None or empty
            if not response:
                response = "抱歉，我现在无法处理你的请求。请稍后再试。"

            # Add counsellor response to transcript
            transcript.append(Turn(speaker='counsellor', text=response, timestamp=now_iso()))

            # 保存文件 - 注释掉按时间戳保存的逻辑，只保留按会话次数保存
            # self.utils.async_save_document(session_id, transcript, logs, user_info)

            # 如果是第二次或第三次对话且计划被修改，返回包含计划修改信息的结果
            if session in [2, 3] and result.get("plan_modified", False):
                return {
                    "response": response,
                    "plan_modified": True,
                    "modified_plan": result.get("modified_plan", "")
                }
            
            return response
        except Exception as e:
            import traceback
            print(f"LLM call failed: {e}")
            print(traceback.format_exc())
            return "抱歉，我现在无法处理你的请求。请稍后再试。"

    async def async_process_message(self, message: str, history: List[Turn], user_info: Optional[Dict[str, Any]] = None, session: int = 1, previous_context: str = "") -> str:
        """
        Async version of process_message.
        Process a single client message and return the counsellor's response.
        Used for the API interface.
        
        Args:
            message: 用户消息
            history: 对话历史
            user_info: 用户信息
            session: 当前是第几次谈话 (1, 2, 3, 4)
            previous_context: 上一次谈话的核心要点
        """
        print(f"[DEBUG] Async Session: {session}, Previous context: {previous_context}")
        transcript = history.copy()
        logs: List[Dict[str, Any]] = []

        # Add client message to transcript
        transcript.append(Turn(speaker='client', text=message, timestamp=now_iso()))

        # Generate session ID with timestamp
        import datetime
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        session_id = f"{ts}_api"

        # Generate counsellor response directly
        try:
            result = await self.validators.async_validate_counsellor_response(
                session_id, transcript, logs, 
                session=session,
                previous_context=previous_context,
                user_info=user_info
            )
            
            # 提取回应内容
            response = result.get("response", "")
            response = strip_selected_lines(response)

            # Ensure response is not None or empty
            if not response:
                response = "抱歉，我现在无法处理你的请求。请稍后再试。"

            # Add counsellor response to transcript
            transcript.append(Turn(speaker='counsellor', text=response, timestamp=now_iso()))

            # 保存文件 - 注释掉按时间戳保存的逻辑，只保留按会话次数保存
            # await self.utils.async_save_document(session_id, transcript, logs, user_info)

            # 如果是第二次或第三次对话且计划被修改，返回包含计划修改信息的结果
            if session in [2, 3] and result.get("plan_modified", False):
                return {
                    "response": response,
                    "plan_modified": True,
                    "modified_plan": result.get("modified_plan", "")
                }
            
            return response
        except Exception as e:
            import traceback
            print(f"Async LLM call failed: {e}")
            print(traceback.format_exc())
            return "抱歉，我现在无法处理你的请求。请稍后再试。"
    
    def generate_plan_summary(self, transcript: List[Turn]) -> str:
        """
        生成运动计划总结
        
        Args:
            transcript: 完整的对话历史
        
        Returns:
            结构化的运动计划总结
        """
        try:
            # 构建对话历史文本
            conversation_history = "\n".join([f"{'用户' if turn.speaker == 'client' else '咨询师'}: {turn.text}" for turn in transcript])
            
            # 填充提示词模板
            prompt = self.plan_summary_prompt.replace("{conversation_history}", conversation_history)
            
            # 生成计划总结
            summary_response = self.plan_summary.generate(
                [{"role": "user", "content": prompt}],
                max_retries=2
            )
            
            return summary_response
        except Exception as e:
            import traceback
            print(f"Plan summary generation failed: {e}")
            print(traceback.format_exc())
            return "无法生成运动计划总结，请稍后再试。"

    async def async_generate_plan_summary(self, transcript: List[Turn]) -> str:
        """
        异步生成运动计划总结
        
        Args:
            transcript: 完整的对话历史
        
        Returns:
            结构化的运动计划总结
        """
        try:
            # 构建对话历史文本
            conversation_history = "\n".join([f"{'用户' if turn.speaker == 'client' else '咨询师'}: {turn.text}" for turn in transcript])
            
            # 填充提示词模板
            prompt = self.plan_summary_prompt.replace("{conversation_history}", conversation_history)
            
            # 生成计划总结
            summary_response = await self.plan_summary.async_generate(
                [{"role": "user", "content": prompt}],
                max_retries=2
            )
            
            return summary_response
        except Exception as e:
            import traceback
            print(f"Async plan summary generation failed: {e}")
            print(traceback.format_exc())
            return "无法生成运动计划总结，请稍后再试。"
