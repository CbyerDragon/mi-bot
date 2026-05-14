import json
import asyncio
from pathlib import Path
from typing import List, Dict, Any, Optional
import pandas as pd

from app.models.models import Turn
from app.utils.tools import now_iso


# 常量定义
DEFAULT_CLIENT_FAREWELL_ADDENDUM = """你正在扮演'虚拟来访者'。本次对话已进入收尾阶段。
请你用一句简短的话向咨询师告别并结束当次对话（可表达感谢/祝福），不要提出新问题，不要开启新话题。"""

DEFAULT_COUNSELLOR_FAREWELL_ADDENDUM = """你是一名动机式访谈（MI）咨询师。本次对话已进入告别阶段。
系统将提供来访者是否愿意下周继续的结果（CLIENT_DECISION: Yes/No）。
请你根据该结果做出合适回应，并用一句简短的话向来访者告别、表达支持与祝福。
不要提出新问题，不要开启新话题。"""


class Utils:
    """
    工具类，包含各种辅助方法
    """
    
    def __init__(self, simulator):
        """
        初始化工具类
        
        Args:
            simulator: MISimulator实例
        """
        self.simulator = simulator
    

    
    def save_sample_document(self, session_id: str, transcript: List[Turn], logs: List[Dict[str, Any]], user_info: Optional[Dict[str, Any]] = None) -> None:
        """
        Save the interactive document to the sample folder with the same format as the existing sample files.
        """
        # Ensure sample directory exists
        sample_dir = self.simulator.base_dir / "sample"
        sample_dir.mkdir(parents=True, exist_ok=True)
        
        # Create user-specific directory if user info is provided
        if user_info:
            user_name = user_info.get("name", "").strip()
            user_birthday = user_info.get("birthday", "").strip()
            if user_name and user_birthday:
                user_folder_name = f"{user_name}_{user_birthday}"
                sample_dir = sample_dir / user_folder_name
                sample_dir.mkdir(parents=True, exist_ok=True)
        
        # Create meta information
        meta = {
            "session_id": session_id,
            "created_at": now_iso(),
            "models": {k: vars(v) for k, v in self.simulator.cfg.models.items()},
            "run": vars(self.simulator.cfg.run),
            "logs": logs,
        }
        
        # Create payload
        payload = {
            "meta": meta,
            "transcript": [t.dict() for t in transcript],
        }
        
        # Save to sample folder
        sample_file = sample_dir / f"{session_id}.json"
        sample_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    
    def async_save_document(self, session_id: str, transcript: List[Turn], logs: List[Dict[str, Any]], user_info: Optional[Dict[str, Any]] = None) -> None:
        """
        Wrapper for saving document, runs in a separate thread to avoid blocking the main thread.
        """
        import threading
        thread = threading.Thread(target=self.save_sample_document, args=(session_id, transcript, logs, user_info))
        thread.daemon = True
        thread.start()
