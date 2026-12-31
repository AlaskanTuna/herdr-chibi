import pytest

from tools import soak


def candidate(**changes):
    return dict(dict(tag="v1.0.2", checked=100, installed_at=100, soaked=0,
                     silent=0, baseline=["Old"]), **changes)


def seen(**changes):
    return dict(dict(installed="v1.0.2", app_open=True, answered_at=None,
                     errors=set(), edited=False), **changes)


@pytest.mark.parametrize("changes,now,credit", [
    ({"answered_at": 101}, 400, 300),
    ({"answered_at": 100}, 400, 0),
    ({"answered_at": 500}, 400, 0),
    ({"answered_at": 200}, 9000, 600),
    ({"answered_at": 50}, 80, 0),
    ({"answered_at": 110, "installed": None}, 400, 0),
    ({"answered_at": 110, "installed": "v1.0.1"}, 400, 0),
    ({"answered_at": 110, "app_open": False}, 400, 0),
])
def test_clock(changes, now, credit):
    c = candidate()
    assert soak.advance(c, seen(**changes), now)["soaked"] == credit
    assert c == candidate()


@pytest.mark.parametrize("state,signals,kind", [
    ({"soaked": 14399}, {}, "wait"),
    ({"soaked": 14400}, {"errors": {"Old"}}, "publish"),
    ({"soaked": 14400}, {"installed": None}, "wait"),
    ({"soaked": 14400}, {"edited": True}, "hold"),
    ({"soaked": 14400}, {"errors": {"Old", "New"}}, "hold"),
    ({"baseline": []}, {"errors": {"Old"}}, "hold"),
    ({"silent": 1799}, {}, "wait"),
    ({"silent": 1800}, {}, "hold"),
])
def test_decisions(state, signals, kind):
    result, reason = soak.decide(candidate(**state), seen(**signals))
    assert result == kind
    if kind == "hold":
        assert reason


def test_first_install_and_silence():
    c = soak.advance(candidate(installed_at=None), seen(), 1000)
    assert c["installed_at"] == 1000 and c["silent"] == 0
    for i, opened in enumerate([None, False, True, True, True], 1):
        c = soak.advance(c, seen(app_open=opened), 1000 + 600*i)
    assert c["silent"] == 1800
    assert soak.decide(c, seen())[0] == "hold"


def test_day():
    c = candidate()
    for i in range(1, 289):
        now = 100 + i*300
        s = seen(app_open=i <= 144, answered_at=now if i <= 47 else 14200)
        c = soak.advance(c, s, now)
        assert soak.decide(c, s)[0] == "wait"
    assert c["soaked"] == 14100 and not c["silent"]
    s = seen(answered_at=now+1)
    assert soak.decide(soak.advance(c, s, now+300), s)[0] == "publish"


def test_an_answer_before_the_first_check_counts():
    c = soak.advance(candidate(installed_at=None), seen(answered_at=990), 1000)
    c = soak.advance(c, seen(answered_at=990), 3000)
    assert c["silent"] == 0
