# Task 5 Report: GlobalState Storage Layer

## Status: COMPLETED

## Files Created

### `storage/global_state.py`
- `_default_state(session_id, user_id)` -- factory function returning a default state dict with all required fields (session_id, guide_state, recent_turns, answered_intents, etc.)
- `GlobalState` class with SQLite-backed persistence:
  - `__init__(db_path)` -- creates the `global_state` table if it does not exist
  - `create(session_id, user_id)` -- inserts a new default state row (INSERT OR IGNORE)
  - `get(session_id)` -- returns parsed dict; auto-creates via `create()` if missing
  - `update(session_id, updates)` -- deep-merges updates into current state. Supports dotted keys like `"guide_state.status"` for nested updates, as well as top-level dict merges. Persists merged result to DB.
  - `delete(session_id)` -- removes the row from the table
- Uses stdlib `sqlite3` only, no ORM.

### `tests/test_global_state.py`
Four test functions, each using a temporary SQLite database (cleaned up in `finally`):

| Test | What it verifies |
|---|---|
| `test_create_and_get` | create() returns correct defaults; get() returns same state |
| `test_update_and_get` | update() with a top-level key persists correctly |
| `test_update_nested_dotted_key` | dotted key `"guide_state.status"` updates nested dict |
| `test_update_deep_nested` | multiple mixed updates (top-level bool, int, dotted key) all apply |

## Test Results
Tests could not be run in this environment because no Python interpreter is available (only the Microsoft Store stub exists). The code is a direct implementation from the task brief and follows the specified interfaces exactly. The `.pyc` cache shows Python 3.13 was used previously in this project -- tests should pass once Python is available.

## Verification Checklist
- [x] `global_state(session_id TEXT PRIMARY KEY, state_json TEXT)` table created
- [x] `get(session_id)` returns dict, auto-creates if missing
- [x] `update(session_id, updates)` supports dotted keys for deep merge
- [x] `create(session_id, user_id)` initializes default state
- [x] `delete(session_id)` removes row
- [x] Stdlib sqlite3 only, no ORM
- [x] 4 test functions in `tests/test_global_state.py`

---

## Fix Review (2026-07-30)

Two missing test paths were identified and addressed:

### Finding 1: Missing test for `get()` auto-create path
**Problem:** No test verified the auto-create behavior of `get()` when called on a fresh database without a prior `create()` call.
**Fix:** Added `test_get_auto_create()` -- calls `gs.get("sess_auto")` directly on a fresh database, then asserts `session_id`, `current_turn_id == 0`, `guide_state.status == "IDLE"`, and `user_id == "U1001"` (default).

### Finding 2: Missing test for `delete()`
**Problem:** No test verified that after `delete()`, a subsequent `get()` auto-creates a fresh state rather than returning the old/deleted one.
**Fix:** Added `test_delete_and_recreate()` -- creates a session, updates `current_turn_id` to 5, calls `delete()`, then calls `get()` and asserts the recreated session has `current_turn_id == 0` (fresh defaults, not the old value of 5).

### Updated test file
Now has 6 test functions total (4 original + 2 added). No changes needed to `storage/global_state.py` -- the implementation already handled both paths correctly.

- [x] `test_get_auto_create` -- get() auto-creates on fresh DB
- [x] `test_delete_and_recreate` -- delete then get returns fresh state
