import copy

import pytest

from ctower.audit import AuditLog, canon
from ctower.scenario import SCENARIOS, build_scenario


def make_log(n=5):
    log = AuditLog()
    for i in range(n):
        log.append("actor", "event", {"i": i, "label": f"item {i}"})
    return log


def test_chain_verifies_and_is_deterministic():
    a, b = make_log(), make_log()
    assert AuditLog.verify(a.entries) == (True, None) and a.entries == b.entries
    assert a.entries[1]["prev"] == a.entries[0]["hash"]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda e: e[2]["data"].update(i=99),  # change content
        lambda e: e[2].update(actor="someone else"),  # change actor
        lambda e: e.pop(2),  # delete an entry
        lambda e: e.insert(2, copy.deepcopy(e[1])),  # duplicate an entry
    ],
)
def test_any_tampering_is_detected(mutate):
    entries = copy.deepcopy(make_log().entries)
    mutate(entries)
    ok, bad = AuditLog.verify(entries)
    assert not ok and bad in (1, 2, 3)


def test_rewriting_a_hash_does_not_hide_tampering():
    entries = copy.deepcopy(make_log().entries)
    entries[1]["data"]["i"] = 42
    from ctower.audit import entry_hash

    entries[1]["hash"] = entry_hash(entries[1])  # attacker recomputes this entry's hash
    assert AuditLog.verify(entries) == (False, 2)  # but the next entry no longer links to it


def test_floats_are_refused_and_canonical_json_is_stable():
    with pytest.raises(TypeError):
        AuditLog().append("a", "e", {"x": 0.5})
    assert canon({"b": 1, "a": [True, "é"]}) == '{"a":[true,"é"],"b":1}'


def test_scenarios():
    healthy, crisis = build_scenario("healthy"), build_scenario("crisis")
    assert sum(a["budget"] for a in healthy["activities"]) == healthy["project"]["bac"] == 500
    ev = lambda s: sum(x["ev"] for x in s["cost_lines"])  # noqa: E731
    ac = lambda s: sum(x["ac"] for x in s["cost_lines"])  # noqa: E731
    assert ev(healthy) / ac(healthy) == pytest.approx(1.0) and ev(crisis) / ac(crisis) < 0.9
    assert set(SCENARIOS) == {"healthy", "cost", "delay", "claims", "crisis"}
    with pytest.raises(ValueError):
        build_scenario("nope")
