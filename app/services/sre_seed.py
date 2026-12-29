"""Reproducible, provider-free SRE sandbox. Call seed inside a transaction."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.login import hash_password
from app.modules.db import rotations_repo as rr, groups_repo, teams_repo
from app.modules.db.models import (
    EscalationPolicy, EscalationPolicyRule, Group, Rotation, RotationOverride, Team, User,
)
from app.services.shift_lab import ROSTER

ZONE = ZoneInfo("Europe/Moscow")
SHIFTS = [
    ("День 09-18", 0, [(range(5), "09:00", "18:00")]),
    ("Вечер 18-19", 2, [(range(5), "18:00", "19:00")]),
    ("Выходные 10-19", 0, [(range(5, 7), "10:00", "13:00"), (range(5, 7), "14:00", "19:00")]),
    ("Резерв 09-19", 3, [(range(5), "09:00", "19:00"), (range(5, 7), "10:00", "19:00")]),
]


def utc(day, minutes):
    start = datetime.combine(day, datetime.min.time(), ZONE) + timedelta(minutes=minutes)
    return start.astimezone(timezone.utc).replace(tzinfo=None)


def index(day):
    return (day - datetime(1970, 1, 1).date()).days


def lunch(day):
    seed = index(day) * 2654435761 & 0xffffffff
    return 720 + (((seed ^ (seed >> 16)) * 2246822507 & 0xffffffff) % 9) * 15


def extend(team, today):
    from app.services.oncall import get_scheduled_oncall_user
    rotation = Rotation.get(Rotation.team == team, Rotation.name == SHIFTS[0][0], Rotation.enabled)
    count = 0
    for n in range(42):
        day = today + timedelta(days=n)
        if day.weekday() >= 5:
            continue
        a = utc(day, lunch(day))
        b = a + timedelta(hours=1)
        if RotationOverride.select().where(RotationOverride.rotation == rotation,
                RotationOverride.starts_at < b, RotationOverride.ends_at > a).exists():
            continue
        # The next calendar slot is the lunch partner, including on Fridays.
        partner = get_scheduled_oncall_user(rotation, a)
        if not partner:
            continue
        from app.modules.db.models import TeamUser
        members = {u.username: u.id for u in User.select().join(TeamUser).where(
            TeamUser.team == team, TeamUser.active, User.active, TeamUser.role == "responder")}
        order = [p["login"] for p in ROSTER if p["role"] == "responder"]
        if partner.username not in order:
            continue
        uid = members[order[(order.index(partner.username)+1) % len(order)]]
        rr.create_rotation_override(rotation.id, uid, a, b, "SRE / Обед")
        count += 1
    return count


def seed(owner, passwords, today):
    if set(passwords) != {p["login"] for p in ROSTER}:
        raise ValueError("Incomplete SRE credentials")
    group = Group.create(name="SRE", slug="sre")
    team = Team.create(name="SRE", slug="sre", group=group)
    rr.seed_on_call_roles(team.id)
    ids = []
    for person in ROSTER:
        user = User.create(username=person["login"], display_name=person["name"],
            password_hash=hash_password(passwords[person["login"]]), active_group=group,
            locale="ru", timezone=ZONE.key, notify_oncall_shift_start_email=False,
            notify_oncall_shift_end_email=False)
        groups_repo.add_user_to_group(user.id, group.id, role="viewer")
        teams_repo.add_user_to_team(team.id, user.id, role=person["role"])
        if person["role"] == "responder":
            ids.append(user.id)
    groups_repo.add_user_to_group(owner.id, group.id, role="viewer")
    teams_repo.add_user_to_team(team.id, owner.id, role="manager")
    owner.active_group = group
    owner.save(only=[User.active_group])
    rotations = []
    config = {"preview": True, "rotations": {}}
    monday = today - timedelta(days=today.weekday())
    start = utc(monday, 540)
    for name, offset, hours in SHIFTS:
        role = "secondary" if len(rotations) == 3 else "primary"
        rotation = rr.create_rotation(team.id, name, "SRE", start, 86400, timezone=ZONE.key,
                                      handoff_time="09:00", on_call_role=role)
        layer = rr.get_or_create_default_layer(rotation.id)
        for i in range(len(ids)):
            uid = ids[(index(monday) + i + offset) % len(ids)]
            rr.add_rotation_layer_member(layer.id, uid, i+1, starts_at=start)
        rr.replace_rotation_layer_restrictions(layer.id, [
            dict(weekday=w, start_time=a, end_time=b) for days,a,b in hours for w in days])
        rotations.append(rotation)
        if role == "primary":
            config["rotations"][str(rotation.id)] = dict(humans=ids, **{
                str(i+1): [hours[0][1], hours[-1][2]] for i in hours[0][0]})
    for i, rotation in enumerate(rotations[:3]):
        policy = EscalationPolicy.create(team=team, name="SRE / "+rotation.name, enabled=True, repeat_count=0)
        for pos, target, delay in [(1, rotation, 0), (2, rotations[3], [600, 0, 1800][i])]:
            EscalationPolicyRule.create(policy=policy, position=pos, delay_seconds=delay,
                target_type="rotation", target_rotation=target, enabled=True)
    extend(team, today)
    return team, config
