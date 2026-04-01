import json
import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import StreamingResponse, RedirectResponse
import asyncio
import logging

from app.models.models import ChatRequest, ChatResponse, ConversationListResponse, Turn, load_config
from app.models.database import Database
from app.services.simulator import MISimulator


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


def init_simulator():
    global simulator
    try:
        base_dir = Path(__file__).parent.parent.parent
        config_path = base_dir / "config" / "config.yaml"
        if not config_path.exists():
            raise FileNotFoundError(f"Config file not found: {config_path}")
        
        cfg = load_config(str(config_path))
        simulator = MISimulator(cfg, base_dir)
        logger.info("Simulator initialized successfully")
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


def load_user_context(name: str, number: str, session: int) -> str:
    if session <= 1:
        greeting = load_opening_greeting(session)
        return greeting
    
    user_folder = f"{name}_{number}"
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
    user_number = user_info.get("number", "")
    
    if not user_name or not user_number:
        return
    
    user_folder = f"{user_name}_{user_number}"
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
        with open(context_file, "w", encoding="utf-8") as f:
            json.dump(context_data, f, ensure_ascii=False, indent=2)
        
        # 生成运动计划总结
        activity_plan = ""
        try:
            # 构建完整的对话历史
            transcript = [
                Turn(speaker="client" if msg['role'] == 'user' else "counsellor",
                     text=msg['content'],
                     timestamp=msg.get('timestamp', datetime.datetime.now().isoformat()))
                for msg in messages
            ]
            
            # 生成计划总结
            if simulator:
                activity_plan = simulator.generate_plan_summary(transcript)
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
        with open(plan_file, "w", encoding="utf-8") as f:
            json.dump(plan_data, f, ensure_ascii=False, indent=2)
    
    data = {
        "session_id": session_id,
        "conversation_id": conversation_id,
        "session": session_num,
        "information": {"name": user_name, "number": user_number},
        "conversation": messages,
        "context": context_summary,
        "activity_plan": activity_plan,
        "is_end": is_end,
        "created_at": datetime.datetime.now().isoformat()
    }
    
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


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


def process_chat_request(request: ChatRequest) -> tuple:
    if not simulator:
        raise HTTPException(status_code=503, detail="Simulator not initialized")
    
    if request.conversation_id:
        conversation = db.get_conversation(request.conversation_id)
        if not conversation:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conversation_id = request.conversation_id
    else:
        session_id = f"api_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
        conversation_id = db.create_conversation(session_id)
        conversation = db.get_conversation(conversation_id)
    
    db.add_message(conversation_id, "user", request.message)
    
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
            request.user_info.get("number", ""),
            session_num
        )
    
    result = simulator.process_message(
        request.message, history,
        pretest_info=None,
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
    
    db.add_message(conversation_id, "assistant", response)
    
    return conversation_id, response, plan_modified, modified_plan


@app.post("/api/load-context")
async def load_context(request: Dict[str, Any]):
    name = request.get("name", "").strip()
    number = request.get("number", "").strip()
    session = request.get("session", 1)
    
    if not name or not number:
        return {"context": ""}
    
    context = load_user_context(name, number, session)
    return {"context": context}


@app.post("/api/opening-greeting")
async def get_opening_greeting(request: Dict[str, Any]):
    session = request.get("session", 1)
    greeting = load_opening_greeting(session)
    return {"greeting": greeting, "session": session}


@app.post("/api/identity/verify")
async def verify_identity(request: Dict[str, Any]):
    name = request.get("name", "").strip()
    number = request.get("number", "").strip()
    session = request.get("session", 1)
    
    if not name or not number:
        return {"valid": False, "message": "请填写所有必填字段"}
    
    if len(number) != 4 or not number.isdigit():
        return {"valid": False, "message": "请输入正确的生日格式，例如3月31日填写0331"}
    
    # 验证用户信息（这里可以添加更复杂的验证逻辑）
    # 检查用户是否存在，是否有历史记录等
    
    # 加载之前的上下文（如果有）
    previous_context = load_user_context(name, number, session)
    
    return {
        "valid": True,
        "message": "身份验证成功",
        "previous_context": previous_context
    }


@app.post("/api/information/save")
async def save_information(request: Dict[str, Any]):
    user_info = request.get("userInfo", {})
    user_details = request.get("userDetails", {})
    
    if not user_info or not user_details:
        return {"success": False, "message": "缺少用户信息"}
    
    # 计算BMI
    if "height" in user_details and "weight" in user_details:
        try:
            height = float(user_details["height"])
            weight = float(user_details["weight"])
            if height > 0:
                bmi = weight / ((height / 100) ** 2)
                user_details["bmi"] = round(bmi, 2)
        except ValueError:
            pass
    
    # 保存用户信息
    user_name = user_info.get("name", "")
    user_number = user_info.get("number", "")
    session = user_info.get("session", 1)
    
    if user_name and user_number:
        user_folder = f"{user_name}_{user_number}"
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
    
    # 保存确认结果
    user_name = user_info.get("name", "")
    user_number = user_info.get("number", "")
    session = user_info.get("session", 1)
    
    if user_name and user_number:
        user_folder = f"{user_name}_{user_number}"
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
    生成运动计划总结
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
        
        # 生成计划总结
        if simulator:
            plan_summary = simulator.generate_plan_summary(transcript)
            return {"success": True, "plan": plan_summary}
        else:
            return {"success": False, "message": "模拟器未初始化"}
    except Exception as e:
        print(f"Error generating plan: {e}")
        return {"success": False, "message": "生成计划失败"}


@app.post("/api/chat")
async def chat(request: ChatRequest):
    conversation_id, response, plan_modified, modified_plan = process_chat_request(request)
    
    if request.user_info:
        conversation = db.get_conversation(conversation_id)
        messages = [
            {"role": "user" if msg.role == "user" else "assistant",
             "content": msg.content,
             "timestamp": msg.created_at.isoformat()}
            for msg in conversation.messages
        ]
        
        session_num = request.user_info.get("session", 1)
        session_id = conversation.session_id
        
        await save_conversation_data(
            conversation_id, session_id, session_num,
            request.user_info, messages, response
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
async def chat_stream(request: ChatRequest):
    conversation_id, response, plan_modified, modified_plan = process_chat_request(request)
    
    if request.user_info:
        conversation = db.get_conversation(conversation_id)
        messages = [
            {"role": "user" if msg.role == "user" else "assistant",
             "content": msg.content,
             "timestamp": msg.created_at.isoformat()}
            for msg in conversation.messages
        ]
        
        session_num = request.user_info.get("session", 1)
        session_id = conversation.session_id
        
        await save_conversation_data(
            conversation_id, session_id, session_num,
            request.user_info, messages, response
        )
    
    async def response_generator():
        yield f"event: conversation_id\ndata: {conversation_id}\n\n"
        for i in range(0, len(response), 50):
            yield f"event: message\ndata: {response[i:i+50]}\n\n"
            await asyncio.sleep(0.1)
        # 如果计划被修改，发送计划修改信息
        if plan_modified:
            yield f"event: plan_modified\ndata: true\n\n"
            yield f"event: modified_plan\ndata: {modified_plan}\n\n"
        else:
            yield f"event: plan_modified\ndata: false\n\n"
        yield "event: done\ndata: true\n\n"
    
    return StreamingResponse(response_generator(), media_type="text/event-stream")


@app.get("/api/conversations", response_model=ConversationListResponse)
async def get_conversations(name: str = None, number: str = None):
    if not name or not number:
        return ConversationListResponse(conversations=[])
    
    user_folder = f"{name}_{number}"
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
async def get_conversation(conversation_id: int, name: str = None, number: str = None):
    if not name or not number:
        raise HTTPException(status_code=400, detail="缺少用户信息")
    
    user_folder = f"{name}_{number}"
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
    success = db.delete_conversation(conversation_id)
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


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)