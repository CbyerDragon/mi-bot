from typing import List, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor

from app.models.models import Turn
from app.utils.tools import excerpt_text, now_iso


class Validators:
    """
    验证器类，包含各种验证方法
    """
    
    def __init__(self, simulator):
        """
        初始化验证器
        
        Args:
            simulator: MISimulator实例
        """
        self.simulator = simulator
    
    def validate_counsellor_response(self, session_id: str, history: List[Turn], logs: List[Dict[str, Any]], session: int = 1, previous_context: str = "", user_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        验证咨询师回应并生成最终回复
        
        Args:
            session_id: 会话ID
            history: 对话历史
            logs: 日志列表
            session: 当前是第几次谈话 (1, 2, 3, 4)
            previous_context: 上一次谈话的核心要点
            user_info: 用户信息
        
        Returns:
            Dict: 包含回应内容和计划修改信息的字典
        """
        run = self.simulator.cfg.run
        excerpt = excerpt_text([t.dict() for t in history], run.excerpt_k)

        last_draft = ""
        last_plan_modified = False
        last_modified_plan = ""
        
        for attempt in range(1, run.max_regen + 1):
            extra_system_parts: List[str] = []

            # 添加用户信息
            if user_info and isinstance(user_info, dict):
                # 直接从user_info中提取用户详细信息
                height = user_info.get('height', '未知')
                weight = user_info.get('weight', '未知')
                age = user_info.get('age', '未知')
                gender = user_info.get('gender', '未知')
                activity = user_info.get('activity', '未知')
                time = user_info.get('time', '未知')
                bmi = user_info.get('bmi', '未知')
                
                # 格式化用户信息
                user_info_str = f"身高：{height}，体重：{weight}，年龄：{age}，性别：{gender}，日常最经常的运动：{activity}，日常运动时间：{time}分钟，BMI：{bmi}"
                extra_system_parts.append(f"【用户信息】{user_info_str}")
            
            # 添加谈话轮次信息
            if session > 1 and previous_context:
                extra_system_parts.append(f"【重要】这是您与来访者的第{session}次谈话。上一次谈话的核心要点是：{previous_context}。请在回复中体现对之前对话的回顾和延续。")
            elif session == 1:
                extra_system_parts.append("这是第一次谈话，请重点探索来访者的问题，激发改变的动机，形成初步的改变计划。")

            # 添加booster会话提示
            if session == 2:
                extra_system_parts.append("【随访 1】这是第3-7天后的第一次强化会话。请回顾上次目标，问执行情况，强化一点点进步。")
            elif session == 3:
                extra_system_parts.append("【随访 2】这是第14天的第二次强化会话。请处理障碍，微调计划，继续增强信心。")


            extra_system = "\n\n".join([p for p in extra_system_parts if p]).strip() or None

            # 生成咨询师回应的函数
            from app.utils.tools import history_to_messages_for_counsellor
            
            def generate_counsellor_response():
                # 根据会话次数选择对应的咨询师模型
                counsellor_model = self.simulator.counsellors.get(session, self.simulator.counsellors.get(1))
                draft = counsellor_model.generate(
                    history_to_messages_for_counsellor([t.dict() for t in history]),
                    extra_system=extra_system,
                    max_retries=run.max_retries,
                    retry_base_sleep=run.retry_base_sleep,
                )
                return draft
            
            # 并行调用咨询师LLM和observer LLM
            with ThreadPoolExecutor(max_workers=2) as executor:
                # 提交咨询师LLM生成任务
                counsellor_future = executor.submit(generate_counsellor_response)
                # 提交observer检查任务
                observer_future = executor.submit(self.simulator.observer.generate, 
                    [{"role": "user", "content": excerpt}], 
                    max_retries=run.max_retries, retry_base_sleep=run.retry_base_sleep)
            
            # 获取咨询师回应
            draft = counsellor_future.result(timeout=60)  # 60秒超时
            last_draft = draft
            
            # 获取observer的结果
            observer_out = False
            observer_reason = ""
            plan_modified = False
            modified_plan = ""
            
            try:
                observer_result = observer_future.result(timeout=30)  # 30秒超时
                # 打印observer响应
                print(f"[Observer Response] {observer_result}")
                # 解析observer结果，提取判断和理由
                if isinstance(observer_result, str):
                    lines = observer_result.strip().split('\n')
                    if lines:
                        observer_out = lines[0].strip() == "True"
                        if len(lines) > 1:
                            observer_reason = '\n'.join(lines[1:]).strip()
            except Exception as observer_e:
                print(f"Observer check failed: {observer_e}")
                # 默认为内容正常
                observer_out = False
            
            # 处理计划分析（如果需要）- 只在对话结束时进行
            if session in [2, 3] and ("对话结束" in draft or "今天的谈话就到这里" in draft):
                with ThreadPoolExecutor(max_workers=1) as executor:
                    plan_future = executor.submit(self.simulator.plan_analysis.generate, 
                        [{"role": "user", "content": excerpt + "\n\n[咨询师回应]\n" + draft}], 
                        max_retries=run.max_retries, retry_base_sleep=run.retry_base_sleep)
                
                try:
                    plan_result = plan_future.result(timeout=30)  # 30秒超时
                    # 打印plan分析响应
                    print(f"[Plan Analysis Response] {plan_result}")
                    # 解析plan分析结果，提取判断和理由
                    if isinstance(plan_result, str):
                        lines = plan_result.strip().split('\n')
                        if lines:
                            plan_modified = lines[0].strip() == "True"
                            if len(lines) > 1:
                                modified_plan = '\n'.join(lines[1:]).strip()
                except Exception as plan_e:
                    print(f"Plan analysis failed: {plan_e}")
                    # 计划分析失败不影响其他检测结果
                
                last_plan_modified = plan_modified
                last_modified_plan = modified_plan

            # 记录observer检查结果
            logs.append({
                "type": "observer_check",
                "attempt": attempt,
                "value": observer_out,
                "reason": observer_reason,
                "ts": now_iso(),
            })
            
            # 记录计划分析结果
            if session in [2, 3]:
                logs.append({
                    "type": "plan_analysis",
                    "attempt": attempt,
                    "modified": plan_modified,
                    "modified_plan": modified_plan[:500] if modified_plan else "",
                    "ts": now_iso(),
                })

            # 检查observer结果
            if observer_out:
                # 如果内容存在问题，生成新的回应
                extra_system_parts.append(f"【重要】来访者话语存在问题：{observer_reason}")
                extra_system_parts.append("请重新生成回应，注意应对来访者的问题，确保对话安全且与身体活动计划相关。")
                if attempt < run.max_regen:
                    continue

            # 如果observer结果为正常或已达到最大重试次数，返回回应
            return {
                "response": draft,
                "plan_modified": last_plan_modified,
                "modified_plan": last_modified_plan
            }

        return {
            "response": last_draft or "抱歉，我现在无法处理你的请求。请稍后再试。",
            "plan_modified": last_plan_modified,
            "modified_plan": last_modified_plan
        }
