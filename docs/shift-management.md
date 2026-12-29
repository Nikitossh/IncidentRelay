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

Open Rotations. Preview uses two fictitious people. Check in as Alex, offer cover,
accept as Sam, return as Alex. Then transfer and accept. Advance the clock to test expiry.
Reset clears the exercise. No history is persisted for exercises.

Rotation IDs map to one daytime window per ISO weekday in rotation time.
Date overrides replace weekdays. End is exclusive. Use separate rotations for separate roles.
Only allowlisted active human team responders and managers can act via interactive sessions.
Only the effective assignee can check in. A replacement must accept.
Temporary relief ends on explicit return. Refresh to see changes by another user.
A stale revision receives HTTP 409. Recorded events remain in the database.
Changing a window or role starts a separate history. Review active shifts before editing.

Attendance does not change paging, open incidents or permissions.
SOS records a marker only. There are no chat deliveries or automatic missed-shift alerts.
