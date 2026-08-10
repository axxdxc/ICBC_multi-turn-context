from utils.session_id import new_session_id


def test_new_session_id_prefix_and_format():
    sid = new_session_id()
    assert sid.startswith("sess_")
    hex_part = sid[len("sess_"):]
    assert len(hex_part) == 32
    int(hex_part, 16)  # 非 hex 会抛 ValueError


def test_new_session_id_unique():
    ids = {new_session_id() for _ in range(1000)}
    assert len(ids) == 1000
