"""Optional attendance tracking. Accepted coverage uses native overrides for new assignments."""

import json
import os
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from peewee import IntegrityError

from app.modules.common import as_utc_aware
from app.modules.db import rotations_repo
from app.modules.db.models import RotationOverride, ShiftEvent, TeamUser, User
from app.services.oncall import get_current_oncall_user, get_scheduled_oncall_user


class Conflict(Exception):
    """The selected action no longer applies."""


def policy():
    return json.loads(os.getenv("INCIDENTRELAY_SHIFT_POLICY", "{}"))


def initial():
    return dict(owner=None, relief=None, offer=None, expires=None, kind=None, sos=None, version=0)


def available(state, actor, expected, now):
    if not actor:
        return []
    if not state["owner"]:
        return ["confirm"] if actor == expected else []
    if actor == state["offer"] and now < state["expires"]:
        return ["accept", "decline"]
    if actor != state["owner"]:
        return []
    actions = []
    if state["relief"]:
        actions.append("return")
    elif state["offer"] and now < state["expires"]:
        actions.append("cancel")
    else:
        actions.extend(["cover", "handover"])
    if state["sos"] is None or now >= state["sos"] + 300:
        actions.append("sos")
    return actions


def transition(state, actor, expected, action, target, people, now, end, ttl=1800):
    if now >= end or actor not in people or action not in available(state, actor, expected, now):
        raise Conflict
    result = dict(state, version=state["version"] + 1)
    if action in ("cover", "handover"):
        if target not in people or actor == target:
            raise Conflict
        result.update(offer=target, kind=action, expires=min(now + ttl, end))
    elif action == "sos":
        result.update(sos=now)
    else:
        if action == "confirm":
            result.update(owner=actor)
        elif action == "accept":
            if state["owner"] not in people:
                raise Conflict
            if state["kind"] == "cover":
                result.update(relief=actor)
            else:
                result.update(owner=actor)
        elif action == "return":
            result.update(relief=None)
        result.update(offer=None, kind=None, expires=None)
    return result


def window(rotation, at, config):
    local = as_utc_aware(at).astimezone(ZoneInfo(rotation.timezone))
    day = local.date()
    hours = config.get("dates", {}).get(day.isoformat(), config.get(str(day.isoweekday())))
    if not hours:
        return None
    start, end = [datetime.combine(day, time.fromisoformat(t), local.tzinfo) for t in hours]
    if start <= local < end:
        return int(start.timestamp()), int(end.timestamp())
    return None


def sync_override(rotation, at, end, state, result, action, actor, expected):
    """The API holds the rotation lock and wraps log + override in one transaction."""
    if action not in ("accept", "return"):
        return
    if expected != (state["relief"] or state["owner"]):
        raise Conflict
    until = datetime.fromtimestamp(end, timezone.utc).replace(tzinfo=None)
    current = rotations_repo.get_active_override(rotation.id, at)
    if current:
        if current.id != state.get("override_id") or current.user_id != expected:
            raise Conflict
        if current.starts_at == at:
            current.delete_instance()
        else:
            current.ends_at = at
            current.save(only=[RotationOverride.ends_at])
    elif state.get("override_id"):
        raise Conflict
    result.pop("override_id", None)
    if action == "return":
        actor = state["owner"]
        planned = get_scheduled_oncall_user(rotation, at)
        if planned and actor == planned.id:
            return
    if RotationOverride.select().where(RotationOverride.rotation == rotation,
            RotationOverride.starts_at < until, RotationOverride.ends_at > at).exists():
        raise Conflict
    override = rotations_repo.create_rotation_override(rotation.id, actor, at, until, "Shift transfer")
    result["override_id"] = override.id


def attendance(rotation, user, at, command=None):
    config = policy().get("rotations", {}).get(str(rotation.id), {})
    period = window(rotation, at, config) if rotation.enabled else None
    if not period:
        if command is not None:
            raise Conflict
        return {"active": False}
    start, end = period
    now = int(as_utc_aware(at).timestamp())
    planned = get_scheduled_oncall_user(rotation, at)
    effective = get_current_oncall_user(rotation, at)
    expected = effective.id if effective else None
    roster = (User.select().join(TeamUser)
              .where(TeamUser.team == rotation.team_id, TeamUser.active,
                     TeamUser.role.in_(["responder", "manager"]), User.active,
                     User.deleted == False, User.id.in_(config.get("humans", []))))  # noqa: E712
    people = {person.id: person.display_name or person.username for person in roster}
    actor = user.id if user and user.id in people else None
    key = f"{rotation.team_id}:{rotation.id}:{rotation.on_call_role}:{start}:{end}"
    events = list(ShiftEvent.select().where(ShiftEvent.occurrence == key).order_by(ShiftEvent.version))
    state = json.loads(events[-1].snapshot) if events else initial()
    revision = f"{key}:{expected}:{state['version']}"
    if command is not None:
        if command.get("revision") != revision:
            raise Conflict
        action = command.get("action")
        target = command.get("target") if action in ("cover", "handover") else None
        if target is not None and type(target) is not int:
            raise Conflict
        snapshot = transition(state, actor, expected, action, target, people, now, end,
                              config.get("offer_minutes", 30) * 60)
        from app.modules.db.transactions import write_transaction
        try:
            with write_transaction():
                if rotation.team.slug == "sre":
                    sync_override(rotation, at, end, state, snapshot, action, actor, expected)
                ShiftEvent.create(occurrence=key, version=snapshot["version"], actor_id=actor,
                              action=action, target_id=target, snapshot=json.dumps(snapshot), created_at=at)
        except IntegrityError as exc:
            raise Conflict from exc
        from app.services import shift_lab
        team = shift_lab.lab_team()
        if team and rotation.team_id == team.id:
            _, directory = shift_lab.roster(team)
            shift_lab.record(team, revision, at, action, directory, target,
                             level=int(action == "sos"), detail=people[actor])
        return attendance(rotation, user, at)
    options = available(state, actor, expected, now)
    if state["expires"] and now >= state["expires"]:
        state.update(offer=None, expires=None, kind=None)
    for person in (planned, effective):
        if person:
            people.setdefault(person.id, person.display_name or person.username)
    return dict(state, active=True, revision=revision, expected=expected,
                planned=planned.id if planned else None, people=people, actor=actor,
                targets=[p.id for p in roster if p.id != actor], actions=options,
                history=[[e.actor_id, e.action] for e in events], now=now, end=end)
