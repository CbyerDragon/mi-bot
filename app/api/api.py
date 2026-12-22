import json
import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional
import time
from collections import defaultdict

from fastapi import FastAPI, HTTPException, Request, File, UploadFile
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import StreamingResponse, RedirectResponse
import asyncio
import logging
import aiofiles

# 请求限流机制
class RateLimiter:
    def __init__(self, max_requests: int, time_window: int):
        """
        初始化限流器
        max_requests: 时间窗口内最大请求数
        time_window: 时间窗口大小（秒）
        """
        self.max_requests = max_requests
        self.time_window = time_window
        self.requests = defaultdict(list)  # key: IP地址, value: 请求时间列表
    
    async def __call__(self, request: Request):
        client_ip = request.client.host
        current_time = time.time()
        
        # 清理过期的请求记录
        self.requests[client_ip] = [t for t in self.requests[client_ip] if current_time - t < self.time_window]
        
        # 检查是否超过限流阈值
        if len(self.requests[client_ip]) >= self.max_requests:
            raise HTTPException(status_code=429, detail="请求过于频繁，请稍后再试")
        
        # 记录本次请求
        self.requests[client_ip].append(current_time)

# 创建限流器实例（每分钟最多2000个请求）
rate_limiter = RateLimiter(max_requests=2000, time_window=60)

from app.models.models import ChatRequest, ChatResponse, ConversationListResponse, Turn, load_config, VoiceConfig
from app.models.database import Database
from app.services.simulator import MISimulator
from app.services.volc_asr import transcribe_audio_bytes
from app.services.volc_tts import synthesize_to_audio_base64


logger = logging.getLogger(__name__)

app = FastAPI(
    title="MI-Bot API",
    description="Motivational Interviewing Chatbot API",
    version="2.0.0"
)

static_dir = Path(__file__).parent.parent.parent / "static"
templates_dir = Path(__file__).parent.parent.parent / "templates"
figures_dir = Path(__file__).parent.parent.parent / "figures"

app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
app.mount("/figures", StaticFiles(directory=str(figures_dir)), name="figures")
templates = Jinja2Templates(directory=str(templates_dir))

db = Database()
simulator = None
voice_config = None


def init_simulator():
    global simulator, voice_config
    try:
        base_dir = Path(__file__).parent.parent.parent
        config_path = base_dir / "config" / "config.yaml"
        if not config_path.exists():
            raise FileNotFoundError(f"Config file not found: {config_path}")
        
        cfg = load_config(str(config_path))
        simulator = MISimulator(cfg, base_dir)
        voice_config = cfg.voice
        logger.info("Simulator initialized successfully")
        logger.info(f"Voice config loaded: ASR={bool(voice_config.volc_api_key)}, TTS={bool(voice_config.tts_speaker)}")
    except Exception as e:
        logger.error(f"Error initializing simulator: {e}")
        import traceback
        traceback.print_exc()


init_simulator()


def get_sample_dir() -> Path:
    return Path(__file__).parent.parent.parent / "sample"


def get_prompts_dir() -> Path:
    return Path(__file__).parent.parent.parent / "prompts"


def load_opening_greeting(session: int) -> str:
    if session <= 0 or session > 4:
        session = 1
    greeting_file = get_prompts_dir() / f"opening_greeting_session{session}.txt"
    if greeting_file.exists():
        return greeting_file.read_text(encoding="utf-8", errors="ignore")
    default_greetings = {
        1: "你好！我是你的健康顾问。今天我们来讨论一下你的身体活动计划。首先，你认为自己平时的运动多不多？",
        2: "你好！很高兴再次见到你。让我们来谈谈你最近的身体活动情况。",
        3: "你好！很高兴又见到你。今天我们继续来看看你的进展如何？",
        4: "你好！很高兴再次见到你。这是我们的最后一次谈话了。"
    }
    return default_greetings.get(session, default_greetings[1])


def load_user_context(name: str, birthday: str, session: int) -> str:
    if session <= 1:
        greeting = load_opening_greeting(session)
        return greeting

    user_folder = f"{name}_{birthday}"
    user_dir = get_sample_dir() / user_folder
    
    if not user_dir.exists():
        greeting = load_opening_greeting(session)
        return greeting
    
    prev_session = session - 1
    context_file = user_dir / f"session_{prev_session}_context.json"
    
    previous_context = ""
    if context_file.exists():
        try:
            with open(context_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            previous_context = data.get("context", "")
        except Exception:
            pass
    
    greeting = load_opening_greeting(session)
    if previous_context:
        if session == 2:
            # 第二次谈话的提示词顺序：上次谈话要点 -> 开场白
            # Booster提示由validators.py处理，那里的提示更加完整和规范
            return f"{previous_context}\n\n{greeting}"
        else:
            # 其他会话保持原有顺序
            return f"{greeting}\n\n{previous_context}"
    return greeting


async def save_conversation_data(
    conversation_id: int,
    session_id: str,
    session_num: int,
    user_info: Dict[str, Any],
    messages: List[Dict[str, Any]],
    response: str
):
    if not user_info:
        return

    user_name = user_info.get("name", "")
    user_birthday = user_info.get("birthday", "")

    if not user_name or not user_birthday:
        return

    user_folder = f"{user_name}_{user_birthday}"
    user_dir = get_sample_dir() / user_folder
    user_dir.mkdir(parents=True, exist_ok=True)
    
    filepath = user_dir / f"session_{session_num}_api.json"
    
    is_end = "对话结束" in response
    context_summary = ""
    activity_plan = ""
    
    if is_end and messages:
        context_summary = await generate_context_summary(messages, session_num)
        context_file = user_dir / f"session_{session_num}_context.json"
        context_data = {
            "session": session_num,
            "context": context_summary,
            "timestamp": datetime.datetime.now().isoformat()
        }
        async with aiofiles.open(context_file, "w", encoding="utf-8") as f:
            await f.write(json.dumps(context_data, ensure_ascii=False, indent=2))
        
        # 生成运动计划总结（异步版本）
        activity_plan = ""
        try:
            # 构建完整的对话历史
            transcript = [
                Turn(speaker="client" if msg['role'] == 'user' else "counsellor",
                     text=msg['content'],
                     timestamp=msg.get('timestamp', datetime.datetime.now().isoformat()))
                for msg in messages
            ]
            
            # 生成计划总结（使用异步版本）
            if simulator:
                activity_plan = await simulator.async_generate_plan_summary(transcript)
            else:
                # 如果模拟器未初始化，使用默认逻辑
                activity_plan = response
                # 移除结尾的"对话结束"等文本
                end_keywords = ['对话结束', '今天的谈话就到这里', '下次见', '再见']
                for keyword in end_keywords:
                    if keyword in activity_plan:
                        index = activity_plan.index(keyword)
                        activity_plan = activity_plan[:index].strip()
                        break
        except Exception as e:
            logger.error(f"Error generating plan: {e}")
            # 失败时使用默认逻辑
            activity_plan = response
            # 移除结尾的"对话结束"等文本
            end_keywords = ['对话结束', '今天的谈话就到这里', '下次见', '再见']
            for keyword in end_keywords:
                if keyword in activity_plan:
                    index = activity_plan.index(keyword)
                    activity_plan = activity_plan[:index].strip()
                    break
        
        # 保存运动计划
        plan_file = user_dir / f"session_{session_num}_plan.json"
        plan_data = {
            "session": session_num,
            "plan": activity_plan,
            "timestamp": datetime.datetime.now().isoformat()
        }
        async with aiofiles.open(plan_file, "w", encoding="utf-8") as f:
            await f.write(json.dumps(plan_data, ensure_ascii=False, indent=2))
    
    data = {
        "session_id": session_id,
        "conversation_id": conversation_id,
        "session": session_num,
        "information": {"name": user_name, "birthday": user_birthday},
        "conversation": messages,
        "context": context_summary,
        "activity_plan": activity_plan,
        "is_end": is_end,
        "created_at": datetime.datetime.now().isoformat()
    }
    
    async with aiofiles.open(filepath, "w", encoding="utf-8") as f:
        await f.write(json.dumps(data, ensure_ascii=False, indent=2))


async def generate_context_summary(conversation_history: List[Dict], session_num: int) -> str:
    if not conversation_history:
        return f"第{session_num}次谈话已完成。"
    
    conversation_text = "\n".join(
        f"{'来访者' if msg['role'] == 'user' else '咨询师'}: {msg['content']}"
        for msg in conversation_history
    )
    
    if not simulator:
        return f"第{session_num}次谈话已完成。"
    
    try:
        summary_prompt = f"""请根据以下对话内容，凝练出本次谈话的核心要点（150字以内）。
重点关注：来访者的主要问题、设定的目标、遇到的障碍、达成的共识。

对话内容：
{conversation_text}

请直接输出核心要点，不要有额外解释："""

        summary_response = simulator.counsellors.get(1).generate(
            [{"role": "user", "content": summary_prompt}],
            max_retries=2
        )
        
        return (summary_response[:120] + "...") if len(summary_response) > 120 else summary_response
    except Exception as e:
        logger.error(f"Error generating context summary: {e}")
        return f"第{session_num}次谈话已完成。"


async def process_chat_request(request: ChatRequest) -> tuple:
    if not simulator:
        raise HTTPException(status_code=503, detail="Simulator not initialized")
    
    if request.conversation_id:
        conversation = db.get_conversation(request.conversation_id)
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conversation_id = request.conversation_id
    else:
        session_id = f"api_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
        conversation_id = await db.async_create_conversation(session_id)
        conversation = db.get_conversation(conversation_id)
    
    await db.async_add_message(conversation_id, "user", request.message)
    
    history = [
        Turn(speaker="client" if msg.role == "user" else "counsellor", 
             text=msg.content, 
             timestamp=msg.created_at.isoformat())
        for msg in conversation.messages
    ]
    
    session_num = 1
    previous_context = ""
    if request.user_info:
        session_num = request.user_info.get("session", 1)
        previous_context = request.user_info.get("previous_context", "")
    
    if not previous_context:
        previous_context = load_user_context(
            request.user_info.get("name", ""),
            request.user_info.get("birthday", ""),
            session_num
        )
    
    # 直接调用异步方法
    result = await simulator.async_process_message(
        request.message, history,
        user_info=request.user_info,
        session=session_num,
        previous_context=previous_context
    )
    
    # 处理返回结果
    response = ""
    plan_modified = False
    modified_plan = ""
    
    if isinstance(result, dict):
        response = result.get("response", "")
        plan_modified = result.get("plan_modified", False)
        modified_plan = result.get("modified_plan", "")
    else:
        response = result
    
    await db.async_add_message(conversation_id, "assistant", response)
    
    return conversation_id, response, plan_modified, modified_plan


@app.post("/api/load-context")
async def load_context(request: Dict[str, Any]):
    name = request.get("name", "").strip()
    birthday = request.get("birthday", "").strip()
    session = request.get("session", 1)

    if not name or not birthday:
        return {"context": ""}

    context = load_user_context(name, birthday, session)
    return {"context": context}


@app.post("/api/opening-greeting")
async def get_opening_greeting(request: Dict[str, Any]):
    session = request.get("session", 1)
    greeting = load_opening_greeting(session)
    return {"greeting": greeting, "session": session}


@app.post("/api/identity/verify")
async def verify_identity(request: Dict[str, Any]):
    name = request.get("name", "").strip()
    student_id = request.get("student_id", "").strip()
    class_name = request.get("class_name", "").strip()
    birthday = request.get("birthday", "").strip()
    session = request.get("session", 1)

    if not name or not student_id or not class_name or not birthday:
        return {"valid": False, "message": "请填写所有必填字段"}

    if len(birthday) != 6 or not birthday.isdigit():
        return {"valid": False, "message": "请输入正确的出生年月格式，例如2012年1月填写201201"}

    user_folder = f"{name}_{birthday}"
    user_dir = get_sample_dir() / user_folder
    user_info_file = user_dir / "user_info.json"
    hasHistory = user_info_file.exists()

    # 检查每个 session 是否已完成（有对应的 plan.json）
    completed_sessions = []
    for s in [1, 2, 3]:
        plan_file = user_dir / f"session_{s}_plan.json"
        if plan_file.exists():
            completed_sessions.append(s)

    # 检查当前选择的 session 是否已完成
    if session in completed_sessions:
        if session == 1:
            return {"valid": False, "message": "我们已经认识过啦，请进行第二次对话"}
        elif session == 2:
            return {"valid": False, "message": "第二次对话已经完成啦，请进行第三次对话"}
        elif session == 3:
            return {"valid": False, "message": "三次对话都已完成，您可以查看历史记录和运动计划"}

    # 如果选择 session 2 但 session 1 未完成
    if session == 2 and 1 not in completed_sessions:
        return {"valid": False, "message": "我们刚认识，请从第一次对话开始"}

    # 如果选择 session 3 但 session 2 未完成
    if session == 3 and 2 not in completed_sessions:
        return {"valid": False, "message": "请先完成第二次对话"}

    previous_context = load_user_context(name, birthday, session)

    # 尝试获取历史数据用于恢复 localStorage
    saved_data = {}
    if hasHistory:
        try:
            # 读取 user_info.json
            if user_info_file.exists():
                with open(user_info_file, "r", encoding="utf-8") as f:
                    saved_data["user_info"] = json.load(f)
            
            # 读取最新的运动计划
            for s in [3, 2, 1]:
                plan_file = user_dir / f"session_{s}_plan.json"
                if plan_file.exists():
                    with open(plan_file, "r", encoding="utf-8") as f:
                        plan_data = json.load(f)
                        saved_data["activity_plan"] = plan_data.get("plan", "")
                    break
        except Exception as e:
            logger.error(f"读取历史数据失败: {e}")

    return {
        "valid": True,
        "message": "身份验证成功",
        "previous_context": previous_context,
        "has_history": hasHistory,
        "saved_data": saved_data,
        "completed_sessions": completed_sessions
    }


@app.post("/api/identity/restore")
async def restore_identity(request: Dict[str, Any]):
    """根据姓名+生日恢复用户历史数据"""
    name = request.get("name", "").strip()
    birthday = request.get("birthday", "").strip()

    if not name or not birthday:
        return {"success": False, "message": "缺少必要参数"}

    user_folder = f"{name}_{birthday}"
    user_dir = get_sample_dir() / user_folder
    
    if not user_dir.exists():
        return {"success": False, "message": "未找到该用户的数据"}

    result = {}
    
    try:
        # 读取 user_info.json
        user_info_file = user_dir / "user_info.json"
        if user_info_file.exists():
            with open(user_info_file, "r", encoding="utf-8") as f:
                result["user_info"] = json.load(f)
        
        # 检查每个 session 是否已完成
        completed_sessions = []
        for s in [1, 2, 3]:
            plan_file = user_dir / f"session_{s}_plan.json"
            if plan_file.exists():
                completed_sessions.append(s)
        result["completed_sessions"] = completed_sessions
        
        # 读取最新的运动计划
        for s in [3, 2, 1]:
            plan_file = user_dir / f"session_{s}_plan.json"
            if plan_file.exists():
                with open(plan_file, "r", encoding="utf-8") as f:
                    plan_data = json.load(f)
                    result["activity_plan"] = plan_data.get("plan", "")
                break
        
        return {"success": True, "data": result}
    except Exception as e:
        logger.error(f"恢复数据失败: {e}")
        return {"success": False, "message": f"恢复数据失败: {str(e)}"}


@app.post("/api/information/save")
async def save_information(request: Dict[str, Any]):
    user_info = request.get("userInfo", {})
    user_details = request.get("userDetails", {})

    if not user_info or not user_details:
        return {"success": False, "message": "缺少用户信息"}

    if "height" in user_details and "weight" in user_details:
        try:
            height = float(user_details["height"])
            weight = float(user_details["weight"])
            if height > 0:
                bmi = weight / ((height / 100) ** 2)
                user_details["bmi"] = round(bmi, 2)
        except ValueError:
            pass

    user_name = user_info.get("name", "")
    user_birthday = user_info.get("birthday", "")
    session = user_info.get("session", 1)

    if user_name and user_birthday:
        user_folder = f"{user_name}_{user_birthday}"
        user_dir = get_sample_dir() / user_folder
        user_dir.mkdir(parents=True, exist_ok=True)
        
        info_file = user_dir / f"user_info.json"
        info_data = {
            "user_info": user_info,
            "user_details": user_details,
            "created_at": datetime.datetime.now().isoformat()
        }
        
        with open(info_file, "w", encoding="utf-8") as f:
            json.dump(info_data, f, ensure_ascii=False, indent=2)
    
    return {"success": True, "message": "信息保存成功", "bmi": user_details.get("bmi")}


@app.post("/api/verification/save")
async def save_verification(request: Dict[str, Any]):
    user_info = request.get("userInfo", {})
    plan = request.get("plan", "")
    confirmed = request.get("confirmed", False)

    if not user_info or not plan:
        return {"success": False, "message": "缺少必要信息"}

    user_name = user_info.get("name", "")
    user_birthday = user_info.get("birthday", "")
    session = user_info.get("session", 1)

    if user_name and user_birthday:
        user_folder = f"{user_name}_{user_birthday}"
        user_dir = get_sample_dir() / user_folder
        user_dir.mkdir(parents=True, exist_ok=True)
        
        verification_file = user_dir / f"verification_session{session}.json"
        verification_data = {
            "user_info": user_info,
            "plan": plan,
            "confirmed": confirmed,
            "created_at": datetime.datetime.now().isoformat()
        }
        
        with open(verification_file, "w", encoding="utf-8") as f:
            json.dump(verification_data, f, ensure_ascii=False, indent=2)
    
    return {"success": True, "message": "确认结果保存成功"}


@app.post("/api/generate-plan")
async def generate_plan(request: Dict[str, Any]):
    """
    生成运动计划总结（异步版本）
    """
    user_info = request.get("user_info", {})
    conversation_id = request.get("conversation_id")
    
    if not user_info or not conversation_id:
        return {"success": False, "message": "缺少必要信息"}
    
    try:
        # 获取对话历史
        conversation = db.get_conversation(conversation_id)
        if not conversation:
            return {"success": False, "message": "对话不存在"}
        
        # 构建完整的对话历史
        transcript = [
            Turn(speaker="client" if msg.role == "user" else "counsellor",
                 text=msg.content,
                 timestamp=msg.created_at.isoformat())
            for msg in conversation.messages
        ]
        
        # 生成计划总结（使用异步版本）
        if simulator:
            plan_summary = await simulator.async_generate_plan_summary(transcript)
            return {"success": True, "plan": plan_summary}
        else:
            return {"success": False, "message": "模拟器未初始化"}
    except Exception as e:
        print(f"Error generating plan: {e}")
        return {"success": False, "message": "生成计划失败"}


@app.post("/api/chat")
async def chat(request: Request, chat_request: ChatRequest):
    await rate_limiter(request)
    conversation_id, response, plan_modified, modified_plan = await process_chat_request(chat_request)
    
    if chat_request.user_info:
        conversation = db.get_conversation(conversation_id)
        messages = [
            {"role": "user" if msg.role == "user" else "assistant",
             "content": msg.content,
             "timestamp": msg.created_at.isoformat()}
            for msg in conversation.messages
        ]
        
        session_num = chat_request.user_info.get("session", 1)
        session_id = conversation.session_id
        
        await save_conversation_data(
            conversation_id, session_id, session_num,
            chat_request.user_info, messages, response
        )
    
    # 如果计划被修改，返回包含计划修改信息的响应
    if plan_modified:
        return {
            "message": response,
            "conversation_id": conversation_id,
            "plan_modified": True,
            "modified_plan": modified_plan
        }
    
    return {"message": response, "conversation_id": conversation_id}


@app.post("/api/chat/stream")
async def chat_stream(request: Request, chat_request: ChatRequest):
    await rate_limiter(request)
    conversation_id, response, plan_modified, modified_plan = await process_chat_request(chat_request)
    
    if chat_request.user_info:
        conversation = db.get_conversation(conversation_id)
        messages = [
            {"role": "user" if msg.role == "user" else "assistant",
             "content": msg.content,
             "timestamp": msg.created_at.isoformat()}
            for msg in conversation.messages
        ]
        
        session_num = chat_request.user_info.get("session", 1)
        session_id = conversation.session_id
        
        # 异步保存数据，不阻塞流式响应
        asyncio.create_task(save_conversation_data(
            conversation_id, session_id, session_num,
            chat_request.user_info, messages, response
        ))
    
    async def response_generator():
        yield f"event: conversation_id\ndata: {conversation_id}\n\n"
        for i in range(0, len(response), 50):
            yield f"event: message\ndata: {response[i:i+50]}\n\n"
            await asyncio.sleep(0.05)  # 减少延迟，提高响应速度
        # 如果计划被修改，发送计划修改信息
        if plan_modified:
            yield f"event: plan_modified\ndata: true\n\n"
            yield f"event: modified_plan\ndata: {modified_plan}\n\n"
        else:
            yield f"event: plan_modified\ndata: false\n\n"
        yield "event: done\ndata: true\n\n"
    
    return StreamingResponse(response_generator(), media_type="text/event-stream")


@app.post("/api/chat/stream-real")
async def chat_stream_real(request: Request, chat_request: ChatRequest):
    """
    真正的流式响应端点 - 使用 LLM 流式 API，用户可以在 1-2 秒内开始看到响应
    """
    await rate_limiter(request)
    
    if not simulator:
        raise HTTPException(status_code=503, detail="Simulator not initialized")
    
    # 获取或创建对话
    if chat_request.conversation_id:
        conversation = db.get_conversation(chat_request.conversation_id)
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conversation_id = chat_request.conversation_id
    else:
        session_id = f"api_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
        conversation_id = await db.async_create_conversation(session_id)
        conversation = db.get_conversation(conversation_id)
    
    # 添加用户消息到数据库
    await db.async_add_message(conversation_id, "user", chat_request.message)
    
    # 构建对话历史
    history = [
        Turn(speaker="client" if msg.role == "user" else "counsellor", 
             text=msg.content, 
             timestamp=msg.created_at.isoformat())
        for msg in conversation.messages
    ]
    
    # 获取会话信息
    session_num = 1
    previous_context = ""
    user_info = chat_request.user_info
    if user_info:
        session_num = user_info.get("session", 1)
        previous_context = user_info.get("previous_context", "")
    
    if not previous_context:
        previous_context = load_user_context(
            user_info.get("name", "") if user_info else "",
            user_info.get("birthday", "") if user_info else "",
            session_num
        )
    
    # 生成会话ID
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    session_id = f"{ts}_api"
    
    # 保存完整响应的缓冲区
    full_response = ""
    
    async def response_generator():
        nonlocal full_response
        
        # 先发送 conversation_id
        yield f"event: conversation_id\ndata: {conversation_id}\n\n"
        
        # 流式获取响应
        logs = []
        try:
            # 使用 asyncio.wait_for 确保即使响应慢也不会挂起
            async def generate_with_timeout():
                nonlocal full_response
                try:
                    async for chunk in simulator.validators.async_validate_counsellor_response_stream(
                        session_id, history, logs,
                        session=session_num,
                        previous_context=previous_context,
                        user_info=user_info
                    ):
                        yield chunk
                except asyncio.CancelledError:
                    print("Stream generation cancelled")
                    yield "[生成中断]"
            
            # 包装超时处理 - 总超时5分钟
            try:
                async for chunk in generate_with_timeout():
                    # 检查是否包含计划修改标记
                    if "[PLAN_MODIFIED]" in chunk and "[END_PLAN]" in chunk:
                        # 提取计划修改内容
                        start_idx = chunk.index("[PLAN_MODIFIED]") + len("[PLAN_MODIFIED]")
                        end_idx = chunk.index("[END_PLAN]")
                        modified_plan = chunk[start_idx:end_idx]
                        
                        # 发送计划修改事件
                        yield f"event: plan_modified\ndata: true\n\n"
                        yield f"event: modified_plan\ndata: {modified_plan}\n\n"
                        
                        # 只保留标记之外的内容
                        chunk = chunk[:start_idx] + chunk[end_idx+len("[END_PLAN]"):]
                    
                    if chunk:
                        full_response += chunk
                        yield f"event: message\ndata: {chunk}\n\n"
                        # 立即刷新，确保客户端能及时收到数据
                        await asyncio.sleep(0)
            
            except Exception as stream_err:
                print(f"Stream processing error: {stream_err}")
                if not full_response:
                    # 如果还没有任何输出，发送错误
                    yield f"event: error\ndata: 响应生成遇到问题，请稍后重试\n\n"
                else:
                    # 已有部分输出，继续保存
                    print(f"Stream ended with partial output: {len(full_response)} chars")
            
            # 即使有部分响应也要保存
            if full_response:
                try:
                    # 添加助手回复到数据库
                    await db.async_add_message(conversation_id, "assistant", full_response)
                except Exception as db_err:
                    print(f"DB save error: {db_err}")
                
                # 发送完成事件
                yield f"event: plan_modified\ndata: false\n\n"
                yield "event: done\ndata: true\n\n"
                
                # 异步保存对话数据（不阻塞响应）
                if user_info:
                    try:
                        conversation = db.get_conversation(conversation_id)
                        messages = [
                            {"role": "user" if msg.role == "user" else "assistant",
                             "content": msg.content,
                             "timestamp": msg.created_at.isoformat()}
                            for msg in conversation.messages
                        ]
                        
                        asyncio.create_task(save_conversation_data(
                            conversation_id, session_id, session_num,
                            user_info, messages, full_response
                        ))
                    except Exception as save_err:
                        print(f"Save conversation error: {save_err}")
            else:
                # 如果没有任何响应
                yield f"event: error\ndata: 未能获取响应，请稍后重试\n\n"
                yield f"event: done\ndata: true\n\n"
                
        except Exception as e:
            print(f"Streaming error: {e}")
            import traceback
            traceback.print_exc()
            yield f"event: error\ndata: 响应生成过程中发生错误\n\n"
            yield f"event: done\ndata: true\n\n"
    
    # 设置 SSE 响应头，减少连接断开的可能
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no"  # 禁用 nginx 缓冲
    }
    
    return StreamingResponse(response_generator(), media_type="text/event-stream", headers=headers)


@app.get("/api/conversations", response_model=ConversationListResponse)
async def get_conversations(name: str = None, birthday: str = None):
    if not name or not birthday:
        return ConversationListResponse(conversations=[])

    user_folder = f"{name}_{birthday}"
    user_dir = get_sample_dir() / user_folder
    
    if not user_dir.exists():
        return ConversationListResponse(conversations=[])
    
    conversations = []
    for json_file in user_dir.glob("*_api.json"):
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                
                conversations.append({
                    "id": data.get("conversation_id", 0),
                    "session_id": data.get("session_id", ""),
                    "created_at": data.get("created_at", datetime.datetime.now().isoformat()),
                    "updated_at": data.get("created_at", datetime.datetime.now().isoformat()),
                    "session": data.get("session", 1),
                    "context": data.get("context", "")
                })
        except Exception as e:
            logger.error(f"Error reading {json_file}: {e}")
    
    return ConversationListResponse(conversations=conversations)


@app.get("/api/conversation/{conversation_id}")
async def get_conversation(conversation_id: int, name: str = None, birthday: str = None):
    if not name or not birthday:
        raise HTTPException(status_code=400, detail="缺少用户信息")

    user_folder = f"{name}_{birthday}"
    user_dir = get_sample_dir() / user_folder
    
    if not user_dir.exists():
        raise HTTPException(status_code=404, detail="用户对话目录不存在")
    
    for json_file in user_dir.glob("*_api.json"):
        try:
            with open(json_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                if data.get("conversation_id") == conversation_id:
                    return {
                        "id": data.get("conversation_id", 0),
                        "session_id": data.get("session_id", ""),
                        "created_at": data.get("created_at", datetime.datetime.now().isoformat()),
                        "updated_at": data.get("created_at", datetime.datetime.now().isoformat()),
                        "messages": data.get("conversation", [])
                    }
        except Exception as e:
            logger.error(f"Error reading {json_file}: {e}")
    
    raise HTTPException(status_code=404, detail="对话未找到")


@app.delete("/api/conversation/{conversation_id}")
async def delete_conversation(conversation_id: int):
    success = await db.async_delete_conversation(conversation_id)
    if not success:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"message": "Conversation deleted successfully"}


@app.get("/")
async def root(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.get("/identity")
async def identity_page(request: Request):
    return templates.TemplateResponse("identity.html", {"request": request})


@app.get("/information")
async def information_page(request: Request):
    return templates.TemplateResponse("information.html", {"request": request})


@app.get("/chat1")
async def chat1_page(request: Request):
    # 第一次对话页面
    return templates.TemplateResponse("chat.html", {"request": request, "session": 1})


@app.get("/chat2")
async def chat2_page(request: Request):
    # 第二次对话页面
    return templates.TemplateResponse("chat.html", {"request": request, "session": 2})


@app.get("/chat3")
async def chat3_page(request: Request):
    # 第三次对话页面
    return templates.TemplateResponse("chat.html", {"request": request, "session": 3})


@app.get("/chat")
async def chat_page(request: Request):
    # 默认跳转到第一次对话页面
    return RedirectResponse(url="/chat1")


@app.get("/verification")
async def verification_page(request: Request):
    return templates.TemplateResponse("verification.html", {"request": request})


@app.get("/plan")
async def plan_page(request: Request):
    return templates.TemplateResponse("plan.html", {"request": request})


@app.get("/history")
async def history_page(request: Request):
    conversations = db.get_conversations()
    return templates.TemplateResponse("history.html", {"request": request, "conversations": conversations})


@app.get("/health")
async def health_check():
    status = "healthy" if simulator else "unhealthy - simulator not initialized"
    return {"status": status}


@app.post("/api/voice-chat")
async def voice_chat(
    request: Request,
    audio: UploadFile = File(...),
    conversation_id: str = "",
    session: int = 1,
    name: str = "",
    birthday: str = "",
    student_id: str = "",
    height: str = "",
    weight: str = "",
    age: str = ""
):
    await rate_limiter(request)
    
    if not simulator:
        raise HTTPException(status_code=503, detail="Simulator not initialized")
    
    if not voice_config or not voice_config.volc_api_key:
        raise HTTPException(status_code=500, detail="语音配置未初始化")
    
    try:
        audio_bytes = await audio.read()
        
        user_text = await transcribe_audio_bytes(
            audio_bytes,
            voice_config.volc_api_key,
            voice_config.asr_flash_url,
            voice_config.asr_resource_id
        )
        
        conv_id = int(conversation_id) if conversation_id and conversation_id.isdigit() else None
        
        user_info = {
            "session": session,
            "name": name,
            "birthday": birthday,
            "student_id": student_id
        }
        
        if height:
            user_info["height"] = height
        if weight:
            user_info["weight"] = weight
        if age:
            user_info["age"] = age
        
        chat_request = ChatRequest(
            message=user_text,
            conversation_id=conv_id,
            user_info=user_info
        )
        
        conversation_id, response, plan_modified, modified_plan = await process_chat_request(chat_request)
        
        audio_b64, audio_mime, tts_status = await synthesize_to_audio_base64(
            response,
            voice_config.volc_api_key,
            voice_config.tts_uni_url,
            voice_config.tts_resource_id,
            voice_config.tts_speaker,
            voice_config.tts_format,
            voice_config.tts_sample_rate
        )
        
        return {
            "user_text": user_text,
            "reply": response,
            "audio_base64": audio_b64,
            "audio_mime": audio_mime,
            "tts_status": tts_status,
            "conversation_id": conversation_id,
            "plan_modified": plan_modified,
            "modified_plan": modified_plan
        }
    except Exception as exc:
        logger.error(f"Voice chat error: {exc}")
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/text-to-speech")
async def text_to_speech(request: Dict[str, Any]):
    text = request.get("text", "").strip()
    
    if not text:
        return {"success": False, "message": "文本为空"}
    
    if not voice_config or not voice_config.volc_api_key:
        return {"success": False, "message": "语音配置未初始化"}
    
    try:
        audio_b64, audio_mime, tts_status = await synthesize_to_audio_base64(
            text,
            voice_config.volc_api_key,
            voice_config.tts_uni_url,
            voice_config.tts_resource_id,
            voice_config.tts_speaker,
            voice_config.tts_format,
            voice_config.tts_sample_rate
        )
        
        return {
            "success": True,
            "audio_base64": audio_b64,
            "audio_mime": audio_mime,
            "tts_status": tts_status
        }
    except Exception as exc:
        logger.error(f"TTS error: {exc}")
        return {"success": False, "message": str(exc)}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)