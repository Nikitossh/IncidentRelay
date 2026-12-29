import json
from datetime import datetime, timedelta

import pytest

from app.modules.db.models import ShiftEvent
from app.services import shift_management as shifts
from tests.factories import add_user_to_team, create_group, create_rotation, create_team, create_user


def test_preview(client, admin_headers, monkeypatch):
    url = "/api/rotations/shift-preview"
    assert client.post(url, headers=admin_headers, json={}).status_code == 404
    monkeypatch.setenv("INCIDENTRELAY_SHIFT_POLICY", '{"preview":true}')
    page = client.get("/rotations", headers=admin_headers)
    assert page.status_code == 200 and b'id="shift-source"' in page.data
    actions = ["confirm", "cover", "accept", "return", "handover", "accept"]
    response = client.post(url, headers=admin_headers, json={"actions": actions})
    assert response.status_code == 200
    assert response.json["owner"] == 2
    assert not ShiftEvent.select().exists()


def test_expiry_and_sos():
    state = shifts.preview(["confirm", "sos", "cover", "wait"])
    assert state["offer"] is None and state["owner"] == 1
    with pytest.raises(shifts.Conflict):
        shifts.preview(["confirm", "sos", "sos"])
    with pytest.raises(shifts.Conflict):
        shifts.preview(["confirm", "handover", "wait", "accept"])


def test_lifecycle(db, monkeypatch):
    group = create_group()
    team = create_team(group)
    a, b, viewer = [create_user(username=name, group=group) for name in ("alex", "sam", "reader")]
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
        if action == "return":
            assert state["owner"] == a.id and not state["relief"]
    assert state["owner"] == b.id and state["expected"] == a.id
    assert not shifts.attendance(rotation, a, at + timedelta(hours=9))["active"]
