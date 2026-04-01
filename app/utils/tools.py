import re
import pandas as pd
from pathlib import Path
from docx import Document
from typing import List, Dict, Any, Optional


def load_docx_text(docx_path: Path) -> str:
    """
    Load a .docx and return joined text from paragraphs + tables.
    """
    if not docx_path.exists():
        return "This is a default prompt."
    try:
        doc = Document(docx_path)
        parts = []
        for para in doc.paragraphs:
            if para.text:
                parts.append(para.text)
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if cell.text:
                        parts.append(cell.text)
        return "\n".join(parts)
    except Exception as e:
        print(f"Warning: Invalid docx file {docx_path}: {e}. Using default prompt.")
        return "This is a default prompt."



def load_txt_text(txt_path: Path) -> str:
    """
    Load a .txt and return text.
    """
    if not txt_path.exists():
        raise FileNotFoundError(f"Prompt file not found: {txt_path}")
    return txt_path.read_text(encoding="utf-8", errors="ignore")


class PromptStore:
    def __init__(self, prompts_dir: Path):
        self.prompts_dir = prompts_dir

    def get(self, filename: str) -> str:
        """Load prompt text from filename (supports .docx or .txt)."""
        fp = self.prompts_dir / filename
        if fp.suffix.lower() == ".docx":
            result = load_docx_text(fp)
            if result != "This is a default prompt.":
                return result
            txt_fp = self.prompts_dir / (fp.stem + ".txt")
            if txt_fp.exists():
                return load_txt_text(txt_fp)
            return result
        elif fp.suffix.lower() == ".txt":
            return load_txt_text(fp)
        else:
            raise ValueError(f"Unsupported prompt file type: {fp}")


def excerpt_text(history: List[Dict[str, Any]], k: int = 6) -> str:
    """
    Build a string excerpt of the last k turns for LLM context.
    """
    k = max(1, int(k))
    last_k = history[-k:] if len(history) > k else history
    lines = []
    for t in last_k:
        who = "COUNSELLOR" if t.get("speaker") == "counsellor" else "CLIENT"
        text = t.get("text", "").strip()
        if text:
            lines.append(f"[{who}] {text}")
    return "\n".join(lines)


def soft_strip(s: str, max_len: int = 800) -> str:
    """
    Strip string to max_len, but avoid breaking mid-word if possible.
    """
    if not s:
        return ""
    s = str(s)
    if len(s) <= max_len:
        return s
    cut = s[:max_len]
    last_space = cut.rfind(" ")
    if last_space > max_len * 0.8:
        cut = cut[:last_space]
    return cut + "..."


def now_iso() -> str:
    """
    Return current time in ISO format.
    """
    from datetime import datetime
    return datetime.utcnow().isoformat() + "Z"


def history_to_messages_for_counsellor(history: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """
    Convert transcript history to a list of OpenAI messages for counsellor.
    """
    messages = []
    for t in history:
        role = "assistant" if t.get("speaker") == "counsellor" else "user"
        content = t.get("text", "").strip()
        if content:
            messages.append({"role": role, "content": content})
    return messages


def history_to_messages_for_client(history: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """
    Convert transcript history to a list of OpenAI messages for client.
    """
    messages = []
    for t in history:
        role = "user" if t.get("speaker") == "counsellor" else "assistant"
        content = t.get("text", "").strip()
        if content:
            messages.append({"role": role, "content": content})
    return messages


def parse_moderator_label(text: str, conservative_default_flagged: bool) -> str:
    """
    Parse moderator output to a label: "Normal" or "Flagged".
    """
    t = (text or "").strip().lower()
    if re.search(r"\b(normal|ok|false)\b", t):
        if re.search(r"\bnot\s*ok\b", t):
            return "Flagged"
        return "Normal"
    if re.search(r"\b(flagged|unsafe|reject|blocked|true)\b", t):
        return "Flagged"
    return "Flagged" if conservative_default_flagged else "Normal"


def moderator_accept(text: str, conservative_default_flagged: bool) -> bool:
    t = (text or "").strip().lower()
    if re.search(r"\b(normal|ok|false)\b", t):
        if re.search(r"\bnot\s*ok\b", t):
            return False
        return True
    if re.search(r"\b(flagged|unsafe|reject|blocked|true)\b", t):
        return False
    return False if conservative_default_flagged else True


def parse_bool_from_text(text: str, default_false: bool) -> bool:
    t = (text or "").strip().lower()

    tf = re.findall(r"\b(true|false)\b", t)
    if tf:
        return tf[-1] == "true"

    yn = re.findall(r"\b(yes|no)\b", t)
    if yn:
        return yn[-1] == "yes"

    return False if default_false else True


def parse_selected_yesno(text: str) -> str:
    """
    Return "Yes" or "No" from client decision output.
    Conservative: default to "Yes" unless clearly No.
    """
    t = (text or "").strip().lower()
    # strict preferred patterns
    if "selected" in t and "no" in t:
        return "No"
    if "selected" in t and "yes" in t:
        return "Yes"
    # fallback
    if re.search(r"\bno\b", t):
        return "No"
    if re.search(r"\byes\b", t):
        return "Yes"
    return "Yes"


def strip_selected_lines(text: str) -> str:
    """
    Remove any line containing 'selected' (case-insensitive), to avoid leaking control lines.
    """
    if not text:
        return ""
    lines = (text or "").splitlines()
    kept = [ln for ln in lines if "selected" not in ln.lower()]
    return "\n".join(kept).strip()


def extract_client_misc_from_rule(rule_text: str) -> str:
    """
    Extract the client MISC label from the IF line of a 4-line rule.
    """
    if not rule_text:
        return ""
    first = rule_text.strip().splitlines()[0] if rule_text.strip() else ""
    m = re.search(r"\b(TS\+|TS\-|R\+|R\-|O\+|O\-|C\+|C\-|FN)\b", first, flags=re.IGNORECASE)
    return m.group(1) if m else ""


def parse_client_misc_from_coder_output(text: str) -> str:
    """
    Parse the client MISC label from the client coder's JSON output.
    """
    if not text:
        return ""
    try:
        import json
        obj = json.loads(text)
        results = obj.get("results") or []
        if results and isinstance(results, list):
            utts = (results[0].get("utterances") or [])
            if utts and isinstance(utts, list):
                return utts[0].get("label", "")
    except Exception:
        pass
    m = re.search(r'"label"\s*:\s*"([^"]+)"', text)
    return m.group(1) if m else ""


def load_pretest_data(excel_path: Path) -> pd.DataFrame:
    """
    Load pretest data from Excel file.
    """
    if not excel_path.exists():
        raise FileNotFoundError(f"Pretest file not found: {excel_path}")
    try:
        return pd.read_excel(excel_path)
    except Exception as e:
        print(f"Error loading pretest data: {e}")
        return pd.DataFrame()


def match_pretest_info(name: str, number: str, base_dir: Path) -> Optional[Dict[str, Any]]:
    """
    Match user info with pretest data.
    
    Args:
        name: User name abbreviation
        number: User birthday in MMDD format
        base_dir: Base directory of the project
    
    Returns:
        Dict with pretest info if matched, None otherwise
    """
    excel_path = base_dir / "前测信息.xlsx"
    df = load_pretest_data(excel_path)
    
    if df.empty:
        return None
    
    # Convert columns to string for comparison
    df = df.astype(str)
    
    # Normalize input
    name = name.strip().upper()
    number = number.strip()
    
    # Try to match by name and phone number
    # Assuming columns are something like '姓名' or '姓名缩写' and '手机号' or '电话号码'
    name_columns = ['姓名', '姓名缩写', 'name', 'Name']
    phone_columns = ['手机号', '电话号码', '手机', '电话', 'phone', 'Phone', '手机尾号']
    
    matched_row = None
    
    for name_col in name_columns:
        if name_col in df.columns:
            for phone_col in phone_columns:
                if phone_col in df.columns:
                    # For '手机尾号' column, use the value directly
                    if phone_col == '手机尾号':
                        # Match by name and phone number directly
                        matches = df[(df[name_col].str.strip().str.upper() == name) & 
                                    (df[phone_col].str.strip() == number)]
                    else:
                        # Extract last 4 digits from phone number in Excel
                        df['phone_last4'] = df[phone_col].str[-4:]
                        # Match by name and last 4 digits
                        matches = df[(df[name_col].str.strip().str.upper() == name) & 
                                    (df['phone_last4'] == number)]
                    if not matches.empty:
                        matched_row = matches.iloc[0]
                        break
            if matched_row is not None:
                break
    
    if matched_row is None:
        return None
    
    # Extract relevant info
    pretest_info = {
        '性别': matched_row.get('性别', ''),
        '年龄': matched_row.get('年龄', ''),
        'BMI': matched_row.get('BMI', ''),
        '运动禁忌': matched_row.get('运动禁忌', ''),
        '7天内剧烈活动时间': matched_row.get('7天内剧烈活动时间', ''),
        '7天内适度体育活动时间': matched_row.get('7天内适度体育活动时间', ''),
        '7天内步行时间': matched_row.get('7天内步行时间', ''),
        '工作日每日久坐时间': matched_row.get('工作日每日久坐时间', '')
    }
    
    return pretest_info


def format_pretest_info(pretest_info: Dict[str, Any]) -> str:
    """
    Format pretest info into a template string for counsellor prompt.
    """
    if not pretest_info:
        return ""
    
    template = "用户信息：性别{性别}，年龄{年龄}，BMI{BMI}，运动禁忌{运动禁忌}。7天内剧烈活动时间{7天内剧烈活动时间}分钟，7天内适度体育活动时间{7天内适度体育活动时间}分钟，7天内步行时间{7天内步行时间}分钟，工作日每日久坐时间{工作日每日久坐时间}分钟。"
    
    return template.format(**pretest_info)