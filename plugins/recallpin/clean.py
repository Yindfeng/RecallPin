"""Sanitize visible text before it reaches SQLite, including the title and project."""
import re
import unicodedata

_PRIVATE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)", re.S)
_CREDENTIALS = re.compile(
    r"""(?aix)
    (?: \b(?:[a-z0-9]+_)*(?:api[-_ ]?key|auth(?:orization)?|cookie|set-cookie|secret|client_secret|
            access[-_ ]?token|refresh[-_ ]?token|token|password|passwd|pwd|private[-_ ]?key)\b
        |密钥|口令|密码|令牌 )
    ["']?\s*(?:[:=：＝]|为|是)\s*[^\n]+
    | \bbearer\s+[^\s]+
    | \b(?:sk-[\w-]{8,}|gh[pousr]_[\w-]{8,}|github_pat_[\w-]+|AKIA[A-Z0-9]{16}|
           xox[baprs]-[\w-]+|eyJ[\w-]{6,}\.[\w-]+\.[\w-]+)
    | [a-z][a-z0-9+.-]{1,20}://[^\s/]+:[^\s/]+@[^\s]+
    | data:[^,\s]{0,120};base64,[A-Za-z0-9+/=\r\n]+
    | (?<![\w-])[A-Za-z0-9_+/=-]{36,}(?![\w-])
    """)
_CONTEXT = re.compile(r"<(environment_context|system|developer|instructions|tool_output|"
                      r"attachment|attachments|image|file_content|ide_context|"
                      r"private_reasoning|reasoning|collaboration_mode)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.I | re.S)

def clean(text):
    if not isinstance(text, str):
        return ""
    text = re.sub(r"[０-９Ａ-Ｚａ-ｚ]+", lambda m: unicodedata.normalize("NFKC", m[0]),
                  text.replace("\x00", " "))
    text = _CONTEXT.sub(" ", text)
    text = _CREDENTIALS.sub(" ", _PRIVATE.sub(" ", text))
    return " ".join(text.split())


