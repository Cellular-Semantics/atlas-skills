"""Pin the catch rate of `h5ad-obs --check` (see obs_catch_rate.py).

Every catchable class caught every time, by its own code; no control and no
not-catchable class ever flagged. A change to the checker that loses a catch,
or starts flagging a fine file, fails here.
"""
import pytest

catch_rate = pytest.importorskip("obs_catch_rate", reason="needs h5ad-obs[parquet]")


@pytest.fixture(scope="module")
def measured():
    return {(r["file"], r["class"]): r for r in catch_rate.measure()["classes"]}


def test_every_class_applies_somewhere(measured):
    for key, row in measured.items():
        assert row["n"] > 0, key


def test_every_catchable_class_is_caught_by_its_own_code(measured):
    for key, row in measured.items():
        if row["group"] == "catchable":
            assert row["caught"] == row["n"], key


def test_no_control_is_ever_flagged(measured):
    for key, row in measured.items():
        if row["group"] == "control":
            assert row["flagged"] == 0, key


def test_what_a_file_check_cannot_see_is_not_claimed(measured):
    """The stated limit: values, names and counts that still add up pass."""
    for key, row in measured.items():
        if row["group"] == "not catchable":
            assert row["flagged"] == 0, key


def test_every_check_code_is_exercised(measured):
    """A rule with no mutation behind it has no measured rate."""
    import json

    from h5ad_obs.schema import schema
    exercised = {row["code"] for row in measured.values() if row["code"]}
    reachable = set(schema("check")["properties"]["problems"]["items"]["properties"]
                    ["code"]["enum"])
    # About the file, not about what is in it: covered by the unit tests instead.
    plumbing = {"unknown_kind", "missing_file", "unreadable", "not_json", "not_a_profile"}
    assert reachable - plumbing == exercised, json.dumps(sorted(reachable - plumbing - exercised))
