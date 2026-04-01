from pathlib import Path
from app.utils.tools import load_docx_text

# 读取主要的提示词文件
prompts_dir = Path("prompts")

# 读取咨询师提示词
print("=== 咨询师提示词 (counsellor_prompt_zh.docx) ===")
counsellor_path = prompts_dir / "counsellor_prompt_zh.docx"
counsellor_text = load_docx_text(counsellor_path)
print(counsellor_text)
print("\n" + "="*50 + "\n")

# 读取来访者提示词
print("=== 来访者提示词 (client_prompt_zh.docx) ===")
client_path = prompts_dir / "client_prompt_zh.docx"
client_text = load_docx_text(client_path)
print(client_text)
print("\n" + "="*50 + "\n")

# 读取调节器提示词
print("=== 调节器提示词 (moderator_prompt_zh.docx) ===")
moderator_path = prompts_dir / "moderator_prompt_zh.docx"
moderator_text = load_docx_text(moderator_path)
print(moderator_text)
print("\n" + "="*50 + "\n")

# 读取偏离轨道提示词
print("=== 偏离轨道提示词 (offtrack_prompt_zh.docx) ===")
offtrack_path = prompts_dir / "offtrack_prompt_zh.docx"
offtrack_text = load_docx_text(offtrack_path)
print(offtrack_text)
print("\n" + "="*50 + "\n")

# 读取结束提示词
print("=== 结束提示词 (end_prompt_zh.docx) ===")
end_path = prompts_dir / "end_prompt_zh.docx"
end_text = load_docx_text(end_path)
print(end_text)
print("\n" + "="*50 + "\n")



print("=== 来访者决策附加提示词 (client_decision_addendum_prompt_zh.docx) ===")
client_decision_path = prompts_dir / "client_decision_addendum_prompt_zh.docx"
client_decision_text = load_docx_text(client_decision_path)
print(client_decision_text)
print("\n" + "="*50 + "\n")
