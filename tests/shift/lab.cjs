const assert = require("node:assert/strict");
const {plan, run, day} = require("../../app/static/js/pages/shift_lab.js");
const mon = "2027-01-11", sat = day(mon, 5);
const days = Array.from({length: 35}, (_, i) => plan(day(mon, i)));
for (let id = 0; id < 5; id++) {
    assert.equal(days.filter(d => d.primary === id).length, 7);
    assert.equal(days.filter(d => d.weekend && d.primary === id).length, 2);
}
for (const p of days) {
    const {ownerAt} = run(p.date);
    assert.equal(new Set([p.primary, p.cover, p.late, p.reserve]).size, 4);
    assert.equal(ownerAt(p.start - 1), null);
    assert.equal(ownerAt(p.start), p.primary);
    assert.equal(ownerAt(p.lunch), p.weekend ? null : p.cover);
    assert.equal(ownerAt(p.lunch + 60), p.primary);
    assert.equal(ownerAt(1080), p.weekend ? p.primary : p.late);
    assert.equal(ownerAt(1140), null);
}
assert.equal(plan(sat).lunch, 780);
const missed = run(sat, {[sat]: {absent:true}});
assert.equal(missed.ownerAt(900), null);
assert.deepEqual(missed.messages.filter(m => m.address === "@lab_sre_manager").map(m=>m.time), [630,750]);
assert.equal(missed.messages.find(m=>m.address === "@lab_infra_lead").time,750);
const alt = run(mon, {[mon]: {decline:true,lateAbsent:true}}, {tg:false});
assert.equal(alt.ownerAt(alt.p.lunch), alt.p.late);
assert.equal(alt.ownerAt(1080), alt.p.reserve);
assert.ok(alt.messages.every(m=>m.channel === "slack"));
assert.equal(run(day(mon,4)).events.filter(e=>e.key==="forecast").length,2);
const page = run(sat,{[sat]:{alerts:[780,840]}}).messages.filter(m=>m.key==="alert");
assert.ok(page.some(m=>m.time===780 && m.address==="@lab_sre_manager"));
assert.ok(page.some(m=>m.time===840 && m.address.startsWith("@sre_lab_")));
