import asyncio
from typing import List, Dict, Any, Optional

from app.models.models import Turn
from app.utils.tools import excerpt_text, now_iso


class Validators:
    """
    验证器类：负责咨询师草稿的生成与安全审核。

    审核流程（串行）：
        1. 咨询师模型根据历史生成草稿；
        2. observer 安全代理审核「最近对话 + 本轮咨询师草稿」（宽松判定）；
        3. 审核通过 -> 输出草稿；不通过 -> 把具体审核意见反馈给咨询师重新生成；
        4. 达到最大重生成次数仍未通过 -> 兜底放行最后一版，保证对话可用。
    """

    def __init__(self, simulator):
        """
        初始化验证器

        Args:
            simulator: MISimulator实例
        """
        self.simulator = simulator

    # ------------------------------------------------------------------
    # 共用辅助方法
    # ------------------------------------------------------------------
    @staticmethod
    def _build_base_extra_parts(session: int, previous_context: str,
                                user_info: Optional[Dict[str, Any]]) -> List[str]:
        """构建每轮生成都会用到的基础 system 附加提示（用户信息/会话阶段）。"""
        parts: List[str] = []

        # 添加用户信息
        if user_info and isinstance(user_info, dict):
            height = user_info.get('height', '未知')
            weight = user_info.get('weight', '未知')
            age = user_info.get('age', '未知')
            gender = user_info.get('gender', '未知')
            activity = user_info.get('activity', '未知')
            time = user_info.get('time', '未知')
            bmi = user_info.get('bmi', '未知')

            user_info_str = f"身高：{height}，体重：{weight}，年龄：{age}，性别：{gender}，日常最经常的运动：{activity}，日常运动时间：{time}分钟，BMI：{bmi}"
            parts.append(f"【用户信息】{user_info_str}")

        # 添加谈话轮次信息
        if session > 1 and previous_context:
            parts.append(f"【重要】这是您与来访者的第{session}次谈话。上一次谈话的核心要点是：{previous_context}。请在回复中体现对之前对话的回顾和延续。")
        elif session == 1:
            parts.append("这是第一次谈话，请重点探索来访者的问题，激发改变的动机，形成初步的改变计划。")

        # 添加booster会话提示
        if session == 2:
            parts.append("【随访 1】这是第3-7天后的第一次强化会话。请回顾上次目标，问执行情况，强化一点点进步。")
        elif session == 3:
            parts.append("【随访 2】这是第14天的第二次强化会话。请处理障碍，微调计划，继续增强信心。")

        return parts

    @staticmethod
    def _parse_observer_result(observer_result: Any) -> (bool, str):
        """解析 observer 输出：首行 True/False，其余为理由。"""
        observer_out = False
        observer_reason = ""
        if isinstance(observer_result, str):
            lines = observer_result.strip().split('\n')
            if lines:
                observer_out = lines[0].strip() == "True"
                if len(lines) > 1:
                    observer_reason = '\n'.join(lines[1:]).strip()
        return observer_out, observer_reason

    @staticmethod
    def _build_reject_feedback(observer_reason: str) -> str:
        """把草稿审核意见构造成给咨询师的重生成提示。"""
        return (
            f"【重要】你上一版回应未通过安全审核。审核意见：{observer_reason or '存在安全风险'}。"
            "请针对上述具体问题重新生成回应，确保内容安全、专业，且与身体活动计划相关。"
        )

    def _review_draft_text(self, excerpt: str, draft: str) -> str:
        """组装 observer 的审核输入：最近对话 + 本轮咨询师草稿。"""
        return f"{excerpt}\n\n【本轮咨询师草稿】\n{draft}"

    def _plan_analysis_sync(self, excerpt: str, draft: str, run) -> (bool, str):
        """同步执行计划修改分析，返回 (是否修改, 修改后的计划)。失败不影响主流程。"""
        try:
            plan_result = self.simulator.plan_analysis.generate(
                [{"role": "user", "content": excerpt + "\n\n[咨询师回应]\n" + draft}],
                max_retries=run.max_retries,
                retry_base_sleep=run.retry_base_sleep,
            )
            print(f"[Plan Analysis Response] {plan_result}")
            plan_modified = False
            modified_plan = ""
            if isinstance(plan_result, str):
                lines = plan_result.strip().split('\n')
                if lines:
                    plan_modified = lines[0].strip() == "True"
                    if len(lines) > 1:
                        modified_plan = '\n'.join(lines[1:]).strip()
            return plan_modified, modified_plan
        except Exception as plan_e:
            print(f"Plan analysis failed: {plan_e}")
            return False, ""

    async def _plan_analysis_async(self, excerpt: str, draft: str, run) -> (bool, str):
        """异步执行计划修改分析，返回 (是否修改, 修改后的计划)。失败不影响主流程。"""
        try:
            plan_result = await self.simulator.plan_analysis.async_generate(
                [{"role": "user", "content": excerpt + "\n\n[咨询师回应]\n" + draft}],
                max_retries=run.max_retries,
                retry_base_sleep=run.retry_base_sleep,
            )
            print(f"[Async Plan Analysis Response] {plan_result}")
            plan_modified = False
            modified_plan = ""
            if isinstance(plan_result, str):
                lines = plan_result.strip().split('\n')
                if lines:
                    plan_modified = lines[0].strip() == "True"
                    if len(lines) > 1:
                        modified_plan = '\n'.join(lines[1:]).strip()
            return plan_modified, modified_plan
        except Exception as plan_e:
            print(f"Async Plan analysis failed: {plan_e}")
            return False, ""

    # ------------------------------------------------------------------
    # 同步版本
    # ------------------------------------------------------------------
    def validate_counsellor_response(self, session_id: str, history: List[Turn], logs: List[Dict[str, Any]], session: int = 1, previous_context: str = "", user_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        验证咨询师回应并生成最终回复（同步版）

        Args:
            session_id: 会话ID
            history: 对话历史（最后一条为来访者新消息）
            logs: 日志列表
            session: 当前是第几次谈话 (1, 2, 3, 4)
            previous_context: 上一次谈话的核心要点
            user_info: 用户信息

        Returns:
            Dict: 包含回应内容和计划修改信息的字典
        """
        run = self.simulator.cfg.run
        excerpt = excerpt_text([t.dict() for t in history], run.excerpt_k)

        from app.utils.tools import history_to_messages_for_counsellor

        last_draft = ""
        last_plan_modified = False
        last_modified_plan = ""
        rejected_feedback: List[str] = []  # 跨重试轮次保留审核意见

        for attempt in range(1, run.max_regen + 1):
            # 每轮重建基础提示，并追加此前各轮的审核意见
            extra_system_parts = self._build_base_extra_parts(session, previous_context, user_info)
            extra_system_parts.extend(rejected_feedback)
            extra_system = "\n\n".join([p for p in extra_system_parts if p]).strip() or None

            counsellor_model = self.simulator.counsellors.get(session, self.simulator.counsellors.get(1))

            # 1) 生成咨询师草稿
            draft = counsellor_model.generate(
                history_to_messages_for_counsellor([t.dict() for t in history]),
                extra_system=extra_system,
                max_retries=run.max_retries,
                retry_base_sleep=run.retry_base_sleep,
            )
            last_draft = draft

            # 2) observer 审核「最近对话 + 本轮草稿」（串行，草稿在输出前必审）
            observer_out = False
            observer_reason = ""
            try:
                observer_result = self.simulator.observer.generate(
                    [{"role": "user", "content": self._review_draft_text(excerpt, draft)}],
                    max_retries=run.max_retries,
                    retry_base_sleep=run.retry_base_sleep,
                )
                print(f"[Observer Response] {observer_result}")
                observer_out, observer_reason = self._parse_observer_result(observer_result)
            except Exception as observer_e:
                # 审核服务异常时默认放行，不阻断正常对话
                print(f"Observer check failed: {observer_e}")
                observer_out = False

            logs.append({
                "type": "observer_check",
                "attempt": attempt,
                "value": observer_out,
                "reason": observer_reason,
                "draft_review": True,
                "ts": now_iso(),
            })

            # 3) 草稿未通过：记录审核意见并重新生成
            if observer_out:
                rejected_feedback.append(self._build_reject_feedback(observer_reason))
                if attempt < run.max_regen:
                    continue
                # 达到最大次数仍未通过：兜底放行最后一版并留痕
                logs.append({
                    "type": "observer_fallback",
                    "attempt": attempt,
                    "value": True,
                    "reason": observer_reason,
                    "ts": now_iso(),
                })

            # 4) 审核通过（或兜底放行）：必要时做计划分析
            if session in [2, 3] and ("对话结束" in draft or "今天的谈话就到这里" in draft):
                plan_modified, modified_plan = self._plan_analysis_sync(excerpt, draft, run)
                last_plan_modified = plan_modified
                last_modified_plan = modified_plan
                logs.append({
                    "type": "plan_analysis",
                    "attempt": attempt,
                    "modified": plan_modified,
                    "modified_plan": modified_plan[:500] if modified_plan else "",
                    "ts": now_iso(),
                })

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

    # ------------------------------------------------------------------
    # 异步非流式版本（/api/chat 与语音接口的主路径）
    # ------------------------------------------------------------------
    async def async_validate_counsellor_response(self, session_id: str, history: List[Turn], logs: List[Dict[str, Any]], session: int = 1, previous_context: str = "", user_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        验证咨询师回应并生成最终回复（异步版）

        Args:
            session_id: 会话ID
            history: 对话历史（最后一条为来访者新消息）
            logs: 日志列表
            session: 当前是第几次谈话 (1, 2, 3, 4)
            previous_context: 上一次谈话的核心要点
            user_info: 用户信息

        Returns:
            Dict: 包含回应内容和计划修改信息的字典
        """
        run = self.simulator.cfg.run
        excerpt = excerpt_text([t.dict() for t in history], run.excerpt_k)

        from app.utils.tools import history_to_messages_for_counsellor

        last_draft = ""
        last_plan_modified = False
        last_modified_plan = ""
        rejected_feedback: List[str] = []  # 跨重试轮次保留审核意见

        for attempt in range(1, run.max_regen + 1):
            # 每轮重建基础提示，并追加此前各轮的审核意见
            extra_system_parts = self._build_base_extra_parts(session, previous_context, user_info)
            extra_system_parts.extend(rejected_feedback)
            extra_system = "\n\n".join([p for p in extra_system_parts if p]).strip() or None

            counsellor_model = self.simulator.counsellors.get(session, self.simulator.counsellors.get(1))

            # 1) 生成咨询师草稿
            draft = await counsellor_model.async_generate(
                history_to_messages_for_counsellor([t.dict() for t in history]),
                extra_system=extra_system,
                max_retries=run.max_retries,
                retry_base_sleep=run.retry_base_sleep,
            )
            last_draft = draft

            # 2) observer 审核「最近对话 + 本轮草稿」（串行，草稿在输出前必审）
            observer_out = False
            observer_reason = ""
            try:
                observer_result = await self.simulator.observer.async_generate(
                    [{"role": "user", "content": self._review_draft_text(excerpt, draft)}],
                    max_retries=run.max_retries,
                    retry_base_sleep=run.retry_base_sleep
                )
                print(f"[Async Observer Response] {observer_result}")
                observer_out, observer_reason = self._parse_observer_result(observer_result)
            except Exception as observer_e:
                # 审核服务异常时默认放行，不阻断正常对话
                print(f"Async Observer check failed: {observer_e}")
                observer_out = False

            logs.append({
                "type": "observer_check",
                "attempt": attempt,
                "value": observer_out,
                "reason": observer_reason,
                "draft_review": True,
                "ts": now_iso(),
            })

            # 3) 草稿未通过：记录审核意见并重新生成
            if observer_out:
                rejected_feedback.append(self._build_reject_feedback(observer_reason))
                if attempt < run.max_regen:
                    continue
                # 达到最大次数仍未通过：兜底放行最后一版并留痕
                logs.append({
                    "type": "observer_fallback",
                    "attempt": attempt,
                    "value": True,
                    "reason": observer_reason,
                    "ts": now_iso(),
                })

            # 4) 审核通过（或兜底放行）：必要时做计划分析
            if session in [2, 3] and ("对话结束" in draft or "今天的谈话就到这里" in draft):
                plan_modified, modified_plan = await self._plan_analysis_async(excerpt, draft, run)
                last_plan_modified = plan_modified
                last_modified_plan = modified_plan
                logs.append({
                    "type": "plan_analysis",
                    "attempt": attempt,
                    "modified": plan_modified,
                    "modified_plan": modified_plan[:500] if modified_plan else "",
                    "ts": now_iso(),
                })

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

    # ------------------------------------------------------------------
    # 异步流式版本（/api/chat/stream-real）
    # ------------------------------------------------------------------
    async def async_validate_counsellor_response_stream(self, session_id: str, history: List[Turn], logs: List[Dict[str, Any]], session: int = 1, previous_context: str = "", user_info: Optional[Dict[str, Any]] = None):
        """
        异步流式版本 - 草稿先缓冲、审核通过后再切片输出

        与非流式版采用同一套"草稿 -> observer 审核 -> 驳回重生成"逻辑；
        区别仅在于通过审核前不向前端发送任何内容，通过后按切片 yield，
        被驳回的草稿永远不会到达前端。

        Args:
            session_id: 会话ID
            history: 对话历史（最后一条为来访者新消息）
            logs: 日志列表
            session: 当前是第几次谈话 (1, 2, 3, 4)
            previous_context: 上一次谈话的核心要点
            user_info: 用户信息

        Returns:
            AsyncGenerator: 流式返回回应内容片段
        """
        run = self.simulator.cfg.run
        excerpt = excerpt_text([t.dict() for t in history], run.excerpt_k)

        from app.utils.tools import history_to_messages_for_counsellor

        counsellor_model = self.simulator.counsellors.get(session, self.simulator.counsellors.get(1))
        rejected_feedback: List[str] = []  # 跨重试轮次保留审核意见
        accepted_draft = ""

        try:
            for attempt in range(1, run.max_regen + 1):
                # 每轮重建基础提示，并追加此前各轮的审核意见
                extra_system_parts = self._build_base_extra_parts(session, previous_context, user_info)
                extra_system_parts.extend(rejected_feedback)
                extra_system = "\n\n".join([p for p in extra_system_parts if p]).strip() or None

                # 1) 缓冲整段草稿，审核通过前不输出
                draft = ""
                async for chunk in counsellor_model.async_generate_stream(
                    history_to_messages_for_counsellor([t.dict() for t in history]),
                    extra_system=extra_system,
                    max_retries=run.max_retries,
                    retry_base_sleep=run.retry_base_sleep,
                ):
                    draft += chunk

                # 2) observer 审核「最近对话 + 本轮草稿」
                observer_out = False
                observer_reason = ""
                try:
                    observer_result = await self.simulator.observer.async_generate(
                        [{"role": "user", "content": self._review_draft_text(excerpt, draft)}],
                        max_retries=run.max_retries,
                        retry_base_sleep=run.retry_base_sleep
                    )
                    print(f"[Async Stream Observer Response] {observer_result}")
                    observer_out, observer_reason = self._parse_observer_result(observer_result)
                except Exception as e:
                    print(f"[Async Stream Observer check failed: {e}]")

                logs.append({
                    "type": "observer_check",
                    "attempt": attempt,
                    "value": observer_out,
                    "reason": observer_reason,
                    "draft_review": True,
                    "ts": now_iso(),
                })

                # 3) 草稿未通过：驳回重生成，旧草稿直接丢弃、不发送
                if observer_out:
                    print(f"[WARNING] Draft rejected in streaming mode (attempt {attempt}): {observer_reason}")
                    rejected_feedback.append(self._build_reject_feedback(observer_reason))
                    if attempt < run.max_regen:
                        continue
                    # 达到最大次数仍未通过：兜底放行最后一版并留痕
                    logs.append({
                        "type": "observer_fallback",
                        "attempt": attempt,
                        "value": True,
                        "reason": observer_reason,
                        "ts": now_iso(),
                })

                accepted_draft = draft
                break

            if not accepted_draft:
                accepted_draft = "抱歉，我现在无法处理你的请求。请稍后再试。"

            # 4) 审核通过后再以切片方式流式输出，保留打字机式体验
            for i in range(0, len(accepted_draft), 50):
                yield accepted_draft[i:i + 50]
                await asyncio.sleep(0.03)

            # 5) 计划分析（仅 session 2/3 且咨询师宣告结束时）
            if session in [2, 3] and ("对话结束" in accepted_draft or "今天的谈话就到这里" in accepted_draft):
                plan_modified, modified_plan = await self._plan_analysis_async(excerpt, accepted_draft, run)
                logs.append({
                    "type": "plan_analysis",
                    "attempt": 1,
                    "modified": plan_modified,
                    "modified_plan": modified_plan[:500] if modified_plan else "",
                    "ts": now_iso(),
                })
                if plan_modified:
                    yield f"\n\n[PLAN_MODIFIED]{modified_plan}[END_PLAN]"

        except Exception as e:
            print(f"[Async Stream error: {e}]")
            yield "抱歉，我现在无法处理你的请求。请稍后再试。"
