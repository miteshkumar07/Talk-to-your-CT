"""Thinking router: general question types, deterministic and fast."""

import time

from backend.app.llm.think_router import route


def test_simple_organ_questions_stay_fast():
    for q in ["Is my liver okay?", "Are my lungs clear?", "Is my right kidney ok?", "thanks", ""]:
        assert route(q) == (False, []), q


def test_rules():
    assert route("How many cysts do I have?") == (True, ["count"])
    assert route("What is the most important thing in my report?") == (True, ["overview"])
    assert route("Why is my spleen big?") == (True, ["cause"])
    assert route("Is it cancer?") == (True, ["serious"])
    assert route("Are my liver and spleen okay?") == (True, ["multi"])
    assert route("Is there water in my tummy?") == (True, ["lay_term"])


def test_deterministic_and_fast():
    q = "Are my liver and spleen okay, and why?"
    assert len({(route(q)[0], tuple(route(q)[1])) for _ in range(50)}) == 1
    t = time.perf_counter()
    for _ in range(1000):
        route(q)
    assert (time.perf_counter() - t) / 1000 < 0.001  # under 1 ms per question


if __name__ == "__main__":
    test_simple_organ_questions_stay_fast()
    test_rules()
    test_deterministic_and_fast()
    print("PASSED think_router")
