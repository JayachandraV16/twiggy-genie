from datetime import datetime, timedelta, timezone

from app.agent import store
from app.agent.gate import Pending
from app.agent.types import Session
from app.models import ChatSession

FUTURE = datetime(2026, 12, 23, 12, 10, tzinfo=timezone.utc)


def user(text):
    return {"role": "user", "text": text}


def call_msg(*ids):
    return {"role": "assistant", "text": None, "tool_calls": [{"id": i, "name": "view_cart", "args": {}} for i in ids]}


def result(i):
    return {"role": "tool", "call_id": i, "name": "view_cart", "content": "{}", "is_error": False}


def test_nothing_saved_gives_an_empty_session(db, make_user):
    s = store.load(db, make_user().id)
    assert s.messages == [] and s.pending is None


def test_roundtrip_keeps_messages_and_the_pending_preview(db, make_user):
    u = make_user()
    pending = Pending("cf_1", FUTURE, True, 1)
    store.save(db, u.id, Session([user("hi"), call_msg("a"), result("a"), {"role": "assistant", "text": "ok", "tool_calls": []}], pending))
    db.expire_all()
    loaded = store.load(db, u.id)
    assert [m["role"] for m in loaded.messages] == ["user", "assistant", "tool", "assistant"]
    assert loaded.pending == pending


def test_saving_twice_keeps_one_row_and_the_latest_text(db, make_user):
    u = make_user()
    s = Session([user("one")])
    store.save(db, u.id, s)
    s.messages.append(user("two"))  # an in-place change must still be saved
    store.save(db, u.id, s)
    db.expire_all()
    assert db.query(ChatSession).count() == 1
    assert [m["text"] for m in store.load(db, u.id).messages] == ["one", "two"]


def test_users_never_see_each_others_sessions(db, make_user):
    a, b = make_user(), make_user()
    store.save(db, a.id, Session([user("secret of A")], Pending("cf_a", FUTURE, False)))
    assert store.load(db, b.id).messages == [] and store.load(db, b.id).pending is None
    store.clear(db, b.id)  # clearing B's empty session must not touch A's
    assert store.load(db, a.id).messages[0]["text"] == "secret of A"


def test_clear_removes_the_session(db, make_user):
    u = make_user()
    store.save(db, u.id, Session([user("x")]))
    store.clear(db, u.id)
    store.clear(db, u.id)  # twice is fine
    assert store.load(db, u.id).messages == []


def test_a_damaged_pending_preview_becomes_none(db, make_user):
    u = make_user()
    db.add(ChatSession(user_id=u.id, messages=[], pending={"confirmation_id": "cf_1"}))
    db.commit()
    assert store.load(db, u.id).pending is None


# ---- repair: a cut-off turn must not leave a broken history ----------------------------------

def test_repair_drops_a_tool_call_with_no_result():
    messages = [user("a"), {"role": "assistant", "text": "hi", "tool_calls": []}, user("b"), call_msg("x")]
    assert store.repair(messages) == messages[:3]


def test_repair_drops_a_call_with_only_some_results():
    messages = [user("a"), call_msg("x", "y"), result("x")]
    assert store.repair(messages) == [user("a")]


def test_repair_keeps_a_complete_exchange():
    messages = [user("a"), call_msg("x", "y"), result("x"), result("y"), {"role": "assistant", "text": "done", "tool_calls": []}]
    assert store.repair(messages) == messages


def test_load_repairs_a_damaged_row(db, make_user):
    u = make_user()
    db.add(ChatSession(user_id=u.id, messages=[user("a"), call_msg("x")], pending=None))
    db.commit()
    assert store.load(db, u.id).messages == [user("a")]


# ---- trim: old messages go, but never in the middle of a tool exchange ------------------------

def test_trim_does_nothing_for_a_short_history():
    messages = [user("a"), call_msg("x"), result("x")]
    assert store.trim(messages, keep=10) == messages


def test_trim_starts_at_a_user_message():
    messages = [user("1"), call_msg("a"), result("a"), user("2"), call_msg("b"), result("b"), user("3")]
    # keep=5 would start at result("a"); the cut must move forward to the next user message
    assert store.trim(messages, keep=5) == messages[3:]


def test_trim_with_no_user_message_in_the_tail_gives_nothing():
    messages = [user("1")] + [result(str(i)) for i in range(5)]
    assert store.trim(messages, keep=3) == []


def test_save_trims_a_long_history(db, make_user):
    u = make_user()
    long = []
    for i in range(50):
        long += [user(f"q{i}"), {"role": "assistant", "text": f"a{i}", "tool_calls": []}]
    store.save(db, u.id, Session(long))
    saved = store.load(db, u.id).messages
    assert len(saved) <= store.MAX_MESSAGES and saved[0]["role"] == "user" and saved[-1]["text"] == "a49"
