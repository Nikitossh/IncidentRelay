"""Private training mailbox. No provider calls, even if chat integrations exist."""

import json
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.db import database_proxy as db
from app.modules.common import as_utc_aware, as_utc_naive, utc_now
from app.modules.db.models import Rotation, RotationOverride, ShiftEvent, Team, TeamUser, User
from app.services.oncall import get_current_oncall_user
from app.services.shift_management import policy, attendance


ROSTER = json.loads(Path(__file__).with_name("sre_roster.json").read_text(encoding="utf-8"))
LEAD = next(person["login"] for person in ROSTER if person["role"] == "manager")


def lab_team():
    if not policy().get("preview"):
        return None
    return Team.get_or_none(Team.slug == "sre", Team.active, Team.deleted == False)  # noqa: E712


def roster(team):
    configured = policy().get("rotations", {})
    rotations = list(Rotation.select().where(Rotation.team == team, Rotation.enabled,
                     Rotation.deleted == False, Rotation.id.in_(list(map(int, configured)))))  # noqa: E712
    ids = sorted({uid for r in rotations for uid in configured[str(r.id)]["humans"]})
    users = User.select().join(TeamUser).where(TeamUser.team == team, TeamUser.active,
            User.active, User.deleted == False, User.id.in_(ids)).order_by(User.id)  # noqa: E712
    return rotations, {u.id: dict(name=u.display_name or u.username, login=u.username,
                       tg=f"@sre_lab_{ids.index(u.id)+1:02d}", slack=f"U-LAB-{ids.index(u.id)+1:03d}")
                       for u in users}


def record(team, key, at, action, people, user=None, level=0, detail=""):
    person = people.get(user)
    addresses = [person["tg"], person["slack"]] if person else ["@lab_sre_team", "#lab-sre"]
    if level:
        addresses.append("@lab_sre_manager")
    if level > 1:
        addresses.append("@lab_infra_lead")
    payload = dict(key=action, addresses=addresses, detail=detail)
    ShiftEvent.insert(occurrence=f"lab:{team.id}:{key}", version=1, actor_id=0,
                      action=action, target_id=user, snapshot=json.dumps(payload),
                      created_at=at).on_conflict_ignore().execute()


def tick(at):
    team = lab_team()
    if not team:
        return
    rotations, people = roster(team)
    if not people:
        return
    for r in rotations:
        local = as_utc_aware(at).astimezone(ZoneInfo(r.timezone))
        config = policy()["rotations"][str(r.id)]
        today = local.date()
        hours = config.get("dates", {}).get(today.isoformat(), config.get(str(today.isoweekday())))
        if not hours:
            continue
        def instant(hhmm):
            return as_utc_naive(datetime.fromisoformat(f"{today}T{hhmm}").replace(tzinfo=local.tzinfo))

        start, end = map(instant, hours)
        if at < start - timedelta(minutes=5) or at >= end + timedelta(minutes=5):
            continue
        events = [(start - timedelta(minutes=5), "remind", start), (start, "start", None),
                  (end, "finish", None)]
        weekend = today.weekday() >= 5
        if start <= instant("17:30") < end:
            events.append((instant("17:30"), "tomorrow", None))
            if today.weekday() == 4:
                events.append((instant("17:00"), "forecast", None))
        if weekend:
            events.extend([(instant("13:00"), "break", None), (instant("14:00"), "return", end-timedelta(minutes=1))])
        for item in RotationOverride.select().where(RotationOverride.rotation == r,
                RotationOverride.starts_at >= start, RotationOverride.ends_at <= end):
            events.extend([(item.starts_at-timedelta(minutes=5), "request", item.starts_at),
                           (item.starts_at, "accept", item.starts_at), (item.ends_at, "return", item.ends_at)])
        for when, action, target in events:
            if not when <= at < when + timedelta(minutes=5):
                continue
            who = get_current_oncall_user(r, target) if target else None
            detail = r.name
            if action in ("tomorrow", "forecast"):
                for n in range(1, 3 if action == "forecast" else 2):
                    for rotation in rotations:
                        candidate = get_current_oncall_user(rotation, instant("10:00") + timedelta(days=n))
                        if candidate and candidate.id in people:
                            detail += f" / {today + timedelta(days=n)} " + people[candidate.id]["name"]
            record(team, f"{r.id}:{when}:{action}", when, action, people, who.id if who else None, detail=detail)
        if start <= at < end:
            delay = 30 if weekend else (0 if hours[0] == "18:00" else 10)
            due = start + timedelta(minutes=delay)
            if at >= due and not attendance(r, None, at)["owner"]:
                high = weekend and at >= instant("12:30")
                action = "escalate" if high else "missed"
                record(team, f"{r.id}:{today}:{action}", at, action, people, level=2 if high else 1, detail=r.name)
                backup = Rotation.get_or_none(Rotation.team == team, Rotation.on_call_role == "secondary",
                                              Rotation.enabled, Rotation.deleted == False)  # noqa: E712
                reserve = get_current_oncall_user(backup, at) if backup else None
                if reserve and reserve.id in people:
                    record(team, f"{r.id}:{today}:{action}:reserve", at, action, people, reserve.id, detail=r.name)


def job():
    with db.connection_context():
        tick(utc_now())


def mailbox(team, actor, test=False):
    rotations, people = roster(team)
    now = utc_now()
    current = None
    for rotation in rotations:
        effective = get_current_oncall_user(rotation, now)
        if effective:
            state = attendance(rotation, actor, now)
            current = state.get("relief") or state.get("owner") or effective.id
            if state.get("expected") != state.get("planned") and not state.get("relief"):
                current = effective.id
            break
    if test and people:
        record(team, f"p1:{actor.id}:{now:%Y%m%d%H%M}", now, "alert", people, current,
               level=0 if current in people else 1, detail=actor.username)
    rows = (ShiftEvent.select().where(ShiftEvent.occurrence.startswith(f"lab:{team.id}:"))
            .order_by(ShiftEvent.created_at.desc(), ShiftEvent.id.desc()).limit(60))
    lead = (User.select().join(TeamUser).where(TeamUser.team == team, TeamUser.active,
            TeamUser.role == "manager", User.username == LEAD, User.active,
            User.deleted == False).first())  # noqa: E712
    if lead:
        people[lead.id] = dict(name=f"{lead.display_name} / Lead", login=lead.username,
                               tg="@lab_sre_manager", slack="U-LAB-006")
    return dict(people=people, current=current, messages=[
        dict(json.loads(row.snapshot), at=as_utc_aware(row.created_at).isoformat()) for row in rows])
