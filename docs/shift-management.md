# Shift attendance pilot

This fork extends IncidentRelay with optional attendance observations. The default is off.
Set INCIDENTRELAY_SHIFT_POLICY to a JSON object in the web environment. Recreate web after editing.

```json
{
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

Only listed rotations are enabled. Windows use the rotation time zone and ISO weekdays.
Members must be active responders or managers on the team and listed in humans.
Use the Rotations page to confirm, request cover or handover, accept, decline or return.
A request alone does not affect routing. Acceptance creates a native override for the
remaining window. Returning from cover ends it early. Existing incidents keep their
assignees. Conflicting overrides and stale revisions are rejected. SOS records an event.
The calendar link opens the native team calendar.
