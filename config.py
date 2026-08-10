import os
from dotenv import load_dotenv

load_dotenv()

LLM_CONFIG = {
    "api_key": os.getenv("OPENAI_API_KEY", "sk-xxx"),
    "base_url": os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
    "model": os.getenv("LLM_MODEL", "gpt-4o"),
    "temperature": 0.1,
    "max_tokens": 2048,
}

DB_PATH = os.path.join(os.path.dirname(__file__), "demo_state.db")

# 会话过期清理：创建超过该小时数的会话将被惰性清理删除
SESSION_TTL_HOURS = 24
