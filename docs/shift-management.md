# Shift attendance pilot

This fork extends IncidentRelay with optional attendance observations. The default is off.
Set INCIDENTRELAY_SHIFT_POLICY to a JSON object in the web environment. Recreate web after editing.

```json
{
  "preview": true,
  "rotations": {
    "12": {
      "humans": [41, 52],
      "offer_minutes": 30,
      "1": ["09:00", "18:00"],
      "2": ["09:00", "18:00"],
      "dates": {"2027-01-04": null, "2027-01-09": ["10:00", "19:00"]}
    }
  }
}
```

Open Rotations for the current SRE duty week. The calendar link opens the
native team calendar. Select a scheduled rotation to check in. Expand the
practice week for a private exercise.

Rotation IDs map to one daytime window per ISO weekday in rotation time.
Date overrides replace weekdays. End is exclusive. Use separate rotations for separate roles.
Only allowlisted active human team responders and managers can act via interactive sessions.
Only the effective assignee can check in. A replacement must accept.
Temporary relief ends on explicit return. Refresh to see changes by another user.
A stale revision receives HTTP 409. Recorded events remain in the database.
Changing a window or role starts a separate history. Review active shifts before editing.

In SRE, accepting a transfer writes a native rotation override ending at the shift boundary. Returning ends the temporary override. Existing incidents and permissions remain unchanged. Other teams retain observation mode.

## Five-person SRE exercise

With preview enabled, open Rotations and choose a date in the practice week.
The five fictional responders rotate by calendar day in Moscow time.
Their Telegram and Slack aliases are labels only. No provider, user account,
credential, live schedule or incident is involved. Per-date changes and channel
filters stay in this browser. Reset day restores the generated roster.

Weekdays run from 09:00 to 18:00 with a one-hour break starting between
12:00 and 14:00. A partner takes coverage. A third responder covers 18:00
to 19:00 with a fourth in reserve. Weekend duty is 10:00 to 19:00 with
no active responder during 13:00 to 14:00. Use the weekend switch for holidays.
Assigning a person to a different role swaps the two positions.

Move the clock or click an event. Test P1 targets the active responder, or
the team and manager when uncovered. SOS alerts the team and manager with
a five-minute cooldown. A missed weekend check-in escalates at 10:30 and
12:30, weekdays at 09:10. The optional backup checks in one minute after
the first warning. The evening backup covers immediately. Friday includes
the weekend forecast. The daily handover preview appears at 17:30.

## Server practice mailbox

A dedicated active team with slug `sre`, preview enabled and a roster of
explicitly configured rotation IDs enables the shared exercise mailbox.
Only team readers can see it. Responders can post a simulated P1 once per
minute. Messages use fictitious aliases in the database, never provider APIs.
The scheduler checks Moscow-time rotations every minute. A missing check-in
sends an exercise message to the manager and scheduled secondary. Weekend
escalation includes the infrastructure lead. The mailbox shows 60 recent
events, shared by team members. Refresh to see updates.

Use the actual rotation selector to check in, offer or accept cover, hand over
or return. Use the same temporary cover for lunch or any other absence. Manager overrides are protected against overlapping requests. The browser time slider remains a separate
private rehearsal and never edits the shared calendar.

## Rebuilding the training team

The shared roster lives in app/services/sre_roster.json. It contains five
responders in calendar order and one manager outside the rotation.
Call app.services.sre_seed.seed(owner, passwords, today) inside a transaction
on an empty SRE namespace. Supply credentials from a secret manager, keyed
by login. Apply the returned policy to both web and scheduler. The initializer
does not delete an existing team. Random lunch times are only used by the private browser rehearsal.
