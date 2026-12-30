import json
from datetime import datetime, timedelta

import pytest

from app.modules.db.models import ShiftEvent
from app.services import shift_management as shifts
from tests.factories import add_user_to_team, create_group, create_rotation, create_team, create_user


def test_expiry_and_sos():
    people = [1, 2]
    def apply(state, action, actor=1, now=0):
        return shifts.transition(state, actor, 1, action, 2, people, now, 32400)
    state = apply(apply(shifts.initial(), "confirm"), "sos")
    with pytest.raises(shifts.Conflict):
        apply(state, "sos")
    pending = apply(state, "handover")
    with pytest.raises(shifts.Conflict):
        apply(pending, "accept", 2, 1800)
    assert apply(pending, "accept", 2, 1799)["owner"] == 2


@pytest.mark.parametrize("slug", ["sre", "regular"])
def test_lifecycle(db, monkeypatch, slug):
    group = create_group()
    team = create_team(group, slug=slug)
    a, b, viewer = [create_user(username=name, group=group) for name in ("primary-user", "cover-user", "reader")]
    for person in (a, b, viewer):
        add_user_to_team(team, person, role="viewer" if person == viewer else "responder")
    at = datetime(2026, 12, 28, 9)
    rotation = create_rotation(team, users=[a], start_at=at - timedelta(days=1))
    config = {"1": ["09:00", "18:00"], "humans": [a.id, b.id, viewer.id]}
    monkeypatch.setenv("INCIDENTRELAY_SHIFT_POLICY", json.dumps({"rotations": {rotation.id: config}}))
    assert not shifts.attendance(rotation, a, at - timedelta(seconds=1))["active"]
    state = shifts.attendance(rotation, a, at)
    assert state["targets"] == [b.id]
    confirm = dict(revision=state["revision"], action="confirm")
    with pytest.raises(shifts.Conflict):
        shifts.attendance(rotation, b, at, confirm)
    state = shifts.attendance(rotation, a, at, confirm)
    with pytest.raises(shifts.Conflict):
        shifts.attendance(rotation, a, at, confirm)
    for actor, action in [(a, "cover"), (b, "accept"), (a, "return"), (a, "handover"), (b, "accept")]:
        state = shifts.attendance(rotation, actor, at, dict(revision=state["revision"], action=action, target=b.id))
        if slug == "sre":
            assert state["expected"] == (state["relief"] or state["owner"])
        if action == "return":
            assert state["owner"] == a.id and not state["relief"]
    assert state["owner"] == b.id and state["expected"] == (b.id if slug == "sre" else a.id)
    assert not shifts.attendance(rotation, a, at + timedelta(hours=9))["active"]
