from typing import List, Dict, Any, Optional, Tuple

from app.models.models import Turn
from app.utils.tools import excerpt_text, soft_strip, now_iso


class Processors:
    """
    处理器类，包含各种处理方法
    """
    
    def __init__(self, simulator):
        """
        初始化处理器
        
        Args:
            simulator: MISimulator实例
        """
        self.simulator = simulator
