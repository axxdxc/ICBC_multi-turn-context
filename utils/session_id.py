import uuid


def new_session_id() -> str:
    """生成全局唯一的会话 ID（UUID4 hex，带 sess_ 前缀）。"""
    return f"sess_{uuid.uuid4().hex}"
