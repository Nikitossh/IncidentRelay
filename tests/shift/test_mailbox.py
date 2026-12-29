import json
from datetime import datetime

from app.login import create_access_token
from app.services.shift_lab import tick
from tests.factories import create_group, create_team, create_user, add_user_to_team, create_rotation


def test_private_mailbox(client, monkeypatch):
    group = create_group()
    team = create_team(group, slug="sre")
    user = create_user(group=group)
    add_user_to_team(team, user, role="responder")
    rotation = create_rotation(team, users=[user], start_at=datetime(2026, 12, 21, 9))
    monkeypatch.setenv("INCIDENTRELAY_SHIFT_POLICY", json.dumps({"preview": True, "rotations": {
        rotation.id: {"humans": [user.id], "1": ["09:00", "18:00"]}}}))

    def headers(person):
        return {"Authorization": "Bearer " + create_access_token(person)[0]}

    url = "/api/rotations/shift-mailbox"
    assert client.get(url, headers=headers(create_user(group=create_group()))).status_code == 403
    for _ in range(2):
        tick(datetime(2026, 12, 28, 8, 55))
        tick(datetime(2026, 12, 28, 9, 10))
    messages = client.get(url, headers=headers(user)).json["messages"]
    assert {m["key"] for m in messages} == {"missed", "remind"}
    assert len(messages) == 2
    assert "@lab_sre_manager" in messages[0]["addresses"]
    response = client.post(url, json={}, headers=headers(user))
    assert response.status_code == 200
    assert any(m["key"] == "alert" for m in response.json["messages"])


def test_sre_seed(db):
    from app.services.sre_seed import ROSTER, seed, extend
    from app.modules.db.models import RotationOverride, Rotation
    from app.services.oncall import get_current_oncall_user

    today = datetime(2026, 12, 29).date()
    with db.atomic() as tx:
        team, config = seed(create_user(), {p["login"]: "test-only" for p in ROSTER}, today)
        assert len(config["rotations"]) == 3
        assert extend(team, today) == 0
        assert RotationOverride.select().join(Rotation).where(Rotation.team == team).count() == 30
        assert ["".join(w[0] for w in r["name"].split()) for r in ROSTER] == [
            "ЛУ", "ИГ", "ТЛ", "РМ", "НЮ", "ИЕ"]
        day = Rotation.get_by_id(int(next(iter(config["rotations"]))))
        assert get_current_oncall_user(day, datetime(2026, 12, 30, 9, 15)).username == "sre-rm"
        tx.rollback()
