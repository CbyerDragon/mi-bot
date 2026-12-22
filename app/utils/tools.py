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
    If removal would empty the entire result, fall back to the original text —
    a legitimate response that happens to contain the word 'selected' should not
    be silenced and replaced with the fallback error message.
    """
    if not text:
        return ""
    lines = (text or "").splitlines()
    kept = [ln for ln in lines if "selected" not in ln.lower()]
    result = "\n".join(kept).strip()
    if not result and text.strip():
        return text.strip()
    return result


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


