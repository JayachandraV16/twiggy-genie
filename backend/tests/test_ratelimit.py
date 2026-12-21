from starlette.requests import Request

from app.deps import client_key
from app.services.ratelimit import RateLimiter


def test_allows_up_to_the_limit_then_blocks():
    rl = RateLimiter(limit=3, window_seconds=60)
    assert [rl.check("a", now=t) for t in (0, 1, 2)] == [0, 0, 0]
    assert rl.check("a", now=3) > 0


def test_wait_time_is_until_the_oldest_hit_leaves_the_window():
    rl = RateLimiter(limit=2, window_seconds=60)
    rl.check("a", now=0)
    rl.check("a", now=10)
    assert rl.check("a", now=20) == 40  # the hit at t=0 leaves at t=60


def test_window_slides():
    rl = RateLimiter(limit=2, window_seconds=60)
    rl.check("a", now=0)
    rl.check("a", now=10)
    assert rl.check("a", now=59) > 0
    assert rl.check("a", now=60) == 0  # the hit at t=0 is gone


def test_blocked_requests_are_not_counted():
    rl = RateLimiter(limit=1, window_seconds=60)
    rl.check("a", now=0)
    for t in range(1, 50):
        rl.check("a", now=t)  # all blocked
    assert rl.check("a", now=60) == 0  # waiting is enough


def test_clients_are_counted_separately():
    rl = RateLimiter(limit=1, window_seconds=60)
    assert rl.check("a", now=0) == 0 and rl.check("b", now=0) == 0
    assert rl.check("a", now=1) > 0


def make_request(headers=None, client=("9.9.9.9", 1)):
    return Request({"type": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
                    "client": client})


def test_client_key_uses_the_last_forwarded_entry():
    # An attacker can write the first entries. The proxy adds the last one.
    assert client_key(make_request({"X-Forwarded-For": "6.6.6.6, 1.2.3.4"})) == "1.2.3.4"
    assert client_key(make_request({"X-Forwarded-For": " 1.2.3.4 "})) == "1.2.3.4"


def test_client_key_falls_back_to_the_socket_address():
    assert client_key(make_request()) == "9.9.9.9"
    assert client_key(make_request({"X-Forwarded-For": "  "})) == "9.9.9.9"
    assert client_key(make_request(client=None)) == "unknown"
