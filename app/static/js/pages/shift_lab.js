// Pure simulation. Contacts are display-only and never enter a delivery provider.
const shiftLab = (() => {
    const roster = typeof document === "undefined" ? require("../../../services/sre_roster.json")
        : JSON.parse(document.getElementById("sre-lab").dataset.roster);
    const lead = roster.find(u => u.role === "manager");
    const people = roster.filter(u => u.role === "responder")
        .map(({name}, i) => ({name, tg: "@sre_lab_0" + (i + 1), slack: "U-LAB-00" + (i + 1)}));
    const clock = n => [Math.floor(n / 60), n % 60].map(x => String(x).padStart(2, "0")).join(":");
    const day = (date, offset) => new Date(Date.parse(date) + offset * 86400000).toISOString().slice(0, 10);

    function plan(date, settings = {}) {
        const index = Date.parse(date) / 86400000;
        const id = (index % 5 + 5) % 5;
        const weekend = settings.weekend ?? [0, 6].includes(new Date(date).getUTCDay());
        const order = [0, 1, 2, 3, 4].map(n => (id + n) % 5);
        for (const [i, key] of ["primary", "cover", "late", "reserve"].entries()) {
            const j = order.indexOf(settings[key]);
            if (j >= i) [order[i], order[j]] = [order[j], order[i]];
        }
        // Seeded per date so reloading a schedule never moves an accepted break.
        let seed = Math.imul(index, 2654435761);
        seed = Math.imul(seed ^ (seed >>> 16), 2246822507);
        const lunch = weekend ? 780 : settings.lunch ?? 720 + ((seed >>> 0) % 9) * 15;
        return {date, weekend, primary: order[0], cover: order[1], late: order[2], reserve: order[3],
            start: weekend ? 600 : 540, end: weekend ? 1140 : 1080, lunch};
    }

    function run(date, settings = {}, options = {}) {
        const config = settings[date] || {};
        const p = plan(date, config);
        const events = [];
        const at = (time, key, recipient, owner, detail = "") =>
            events.push({time, key, recipient, owner, detail});
        const {primary, cover, late, reserve, start, end, lunch, weekend} = p;
        at(start - 5, "remind", primary);
        at(start, "start", "team");
        if (config.absent) {
            at(start + (weekend ? 30 : 10), "missed", "manager");
            if (weekend) at(750, "escalate", "lead");
            if (config.rescue) at(start + (weekend ? 31 : 11), "confirm", cover, cover);
        } else {
            at(start, "confirm", primary, primary);
        }
        if (!config.absent || config.rescue) {
            const main = config.absent ? cover : primary;
            if (weekend) {
                at(lunch, "break", "team", null);
                at(lunch + 60, "return", main, main);
            } else {
                const partner = config.absent ? reserve : cover;
                at(lunch - 5, "request", partner);
                if (config.decline) {
                    at(lunch - 4, "decline", main);
                    at(lunch - 3, "request", late);
                }
                const substitute = config.decline ? late : partner;
                at(lunch, "accept", substitute, substitute);
                at(lunch + 60, "return", main, main);
            }
        }
        if (new Date(date).getUTCDay() === 5) {
            for (const n of [1, 2]) {
                const next = day(date, n);
                at(1020, "forecast", "team", undefined, next + " " + people[plan(next, settings[next]).primary].name);
            }
        }
        const tomorrow = day(date, 1);
        at(1050, "tomorrow", "team", undefined, people[plan(tomorrow, settings[tomorrow]).primary].name);
        if (!weekend) {
            at(1075, "remind", late);
            at(end, "handover", "team", null);
            if (config.lateAbsent) {
                at(end, "missed", reserve);
                at(end, "confirm", reserve, reserve);
            } else at(end, "confirm", late, late);
        }
        at(1140, "finish", "team", null);
        for (const time of config.sos || []) {
            if (time >= start && time < 1140) at(time, "sos", "manager");
        }
        events.sort((a, b) => a.time - b.time);
        for (const time of config.alerts || []) {
            const active = events.reduce((id,e) => e.time <= time && e.owner !== undefined ? e.owner : id, null);
            at(time, "alert", active ?? "manager");
        }
        events.sort((a,b) => a.time - b.time);
        const messages = [];
        for (const event of events) {
            const {recipient, time, key, detail} = event;
            const person = people[recipient];
            const send = (channel, address) => {
                if (options[channel] !== false) messages.push({time, key, detail, channel, address});
            };
            send("tg", person ? person.tg : "@lab_sre_team");
            send("slack", person ? person.slack : "#lab-sre");
            if (["manager", "lead"].includes(recipient)) send("tg", "@lab_sre_manager");
            if (recipient === "lead") send("tg", "@lab_infra_lead");
        }
        const ownerAt = time => events.reduce((owner, e) =>
            e.time <= time && e.owner !== undefined ? e.owner : owner, null);
        return {p, events, messages, ownerAt};
    }
    return {plan, run, people, lead, day, clock};
})();

if (typeof module !== "undefined") module.exports = shiftLab;

if (typeof document !== "undefined") $(function () {
    const root = $("#sre-lab");
    if (!root.length) return;
    const {plan, run, people, day, clock} = shiftLab;
    const t = key => i18n.t("rotations.lab." + key);
    const store = "incidentrelay.sre.exercise.2";
    try { localStorage.removeItem("incidentrelay.sre.exercise.1"); } catch (_) {}
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(store)) || {}; } catch (_) {}
    const settings = saved.days || {};
    const options = saved.channels || {};
    let date = new Date(Date.now() + 10800000).toISOString().slice(0, 10);
    let time = plan(date, settings[date]).lunch;
    const person = id => id == null ? "-" : people[id].name;
    function button(container, label, action) {
        return $("<button>", {type: "button", class: "btn"}).text(label).on("click", action).appendTo(container);
    }
    function row(parent) { return $("<div>", {class: "lab-row"}).appendTo(parent); }
    function toggle(parent, key, object, value) {
        const label = $("<label>").appendTo(parent);
        $("<input>", {type: "checkbox"}).prop("checked", value).on("change", function () {
            object[key] = this.checked;
            render();
        }).appendTo(label);
        label.append(document.createTextNode(" " + t(key)));
    }
    function render() {
        const config = settings[date] ||= {};
        const {p, events, messages, ownerAt} = run(date, settings, options);
        const box = root.empty();
        const header = row(box);
        $("<strong>").text(t("title")).appendTo(header);
        $("<span>", {class:"summary-hint"}).text(t("note")).appendTo(header);
        const nav = row(box);
        function move(next) {
            date = next;
            time = plan(date, settings[date]).lunch;
            render();
        }
        button(nav, "-7", () => move(day(date, -7)));
        $("<input>", {type:"date", value:date, min:"2000-01-01", max:"2099-12-31"})
            .on("change", function () { if (this.value && this.validity.valid) move(this.value); }).appendTo(nav);
        button(nav, "+7", () => move(day(date, 7)));
        toggle(nav, "weekend", config, p.weekend);
        button(nav, t("reset"), () => { delete settings[date]; move(date); });
        const week = $("<div>", {class:"lab-week"}).appendTo(box);
        const monday = day(date, -((new Date(date).getUTCDay()+6)%7));
        for (let i=0; i<7; i++) {
            const d = day(monday,i);
            const item = plan(d,settings[d]);
            const caption = new Date(d).toLocaleDateString(document.documentElement.lang || "en",
                {weekday:"short",day:"numeric",month:"short",timeZone:"UTC"});
            const card = button(week, caption, () => move(d)).attr("aria-pressed", d === date);
            $("<strong>").text(person(item.primary)).appendTo(card);
            $("<small>").text(clock(item.start)+" - "+clock(item.end)).appendTo(card);
            $("<small>").text(clock(item.lunch)+" / "+(item.weekend ? "-" : person(item.cover))).appendTo(card);
            $("<small>").text(item.weekend ? "" : "18:00 / "+person(item.late)).appendTo(card);
        }
        const roles = row(box);
        (p.weekend ? ["primary","cover"] : ["primary","cover","late","reserve"]).forEach(key => {
            const label = $("<label>").text(t(p.weekend && key === "cover" ? "reserve" : key)+" ").appendTo(roles);
            const select = $("<select>").appendTo(label);
            people.forEach((u,i) => select.append(new Option(u.name,i)));
            select.val(p[key]).on("change", function () {
                const keys = ["primary","cover","late","reserve"];
                keys.forEach(k => {config[k] = p[k];});
                config[keys.find(k=>p[k]===Number(this.value))] = p[key];
                config[key] = Number(this.value);
                render();
            });
        });
        if (!p.weekend) button(roles,t("random"),()=>{
            config.lunch = 720 + ((p.lunch - 720)/15 + 1 + Math.floor(Math.random()*8))%9*15;
            time = config.lunch;
            render();
        });
        const controls = row(box);
        toggle(controls,"absent",config,!!config.absent);
        if (config.absent) toggle(controls,"rescue",config,!!config.rescue);
        if (!p.weekend) {
            toggle(controls,"decline",config,!!config.decline);
            toggle(controls,"lateAbsent",config,!!config.lateAbsent);
        }
        const state = row(box);
        const current = $("<strong>", {"aria-live":"polite"}).appendTo(state);
        const slider = $("<input>", {type:"range", min:530,max:1140,step:1,"aria-label":"MSK"}).appendTo(state);
        const sos = button(state, "SOS", () => {
            (config.sos ||= []).push(time);
            render();
        });
        button(state, t("alert"), () => {
            (config.alerts ||= []).push(time);
            render();
        });
        const steps = row(box);
        const channels = row(box);
        toggle(channels,"tg",options,options.tg!==false);
        toggle(channels,"slack",options,options.slack!==false);
        const count = $("<strong>").appendTo(channels);
        const log = $("<div>",{class:"lab-log"}).appendTo(box);
        function update() {
            const on = ownerAt(time);
            current.text(clock(time)+" MSK / "+(on != null ? person(on) :
                p.weekend && time>=780 && time<840 && (!config.absent || config.rescue) ? t("break") : t("empty")));
            slider.val(time);
            sos.prop("disabled",time<p.start || time>=1140 || (config.sos||[]).some(n=>Math.abs(n-time)<5));
            log.empty();
            const shown = messages.filter(m=>m.time<=time).reverse();
            count.text(t("log")+" ("+shown.length+")");
            shown.forEach(m=>{
                const line = row(log);
                $("<code>").text(clock(m.time)).appendTo(line);
                $("<span>").text(t(m.channel)+" / "+m.address).appendTo(line);
                $("<strong>").text(t(m.key)+" "+m.detail).appendTo(line);
            });
        }
        slider.on("input",function(){time=Number(this.value);update();});
        for (const e of events) button(steps,clock(e.time)+" "+t(e.key),()=>{time=e.time;update();});
        const directory = $("<details>").appendTo(box);
        $("<summary>").text(t("directory")).appendTo(directory);
        for (const u of [...people, {name:shiftLab.lead.name+" / Lead",tg:"@lab_sre_manager",slack:"U-LAB-006"}]) $("<div>").text([u.name,u.tg,u.slack].join(" / ")).appendTo(directory);
        update();
        try { localStorage.setItem(store,JSON.stringify({days:settings,channels:options})); } catch (_) {}
    }
    render();
});

// The server mailbox is separate from the local time-travel exercise.
if (typeof document !== "undefined") $(function () {
    const lab = $("#sre-lab");
    if (!lab.length) return;
    const panel = $("<section>", {class:"page-stack", id:"sre-mailbox"}).insertBefore(lab.closest("details")).hide();
    const label = key => i18n.t("rotations.lab." + key);
    function load(test) {
        apiRequest(test ? "POST" : "GET", "/api/rotations/shift-mailbox", test ? {} : undefined, data => {
            if (!Object.keys(data.people).length) return;
            panel.empty().show();
            $("<strong>").text("SRE / IncidentRelay / " + label("log")).appendTo(panel);
            $("<div>").text(label("primary")+" / "+(data.people[data.current]?.name || label("empty"))).appendTo(panel);
            const buttons = $("<div>").appendTo(panel);
            $("<button>", {type:"button",class:"btn"}).text(shiftLabel("refresh")).on("click",()=>load(false)).appendTo(buttons);
            $("<button>", {type:"button",class:"btn"}).text(label("alert")+" / IncidentRelay").on("click",()=>load(true)).appendTo(buttons);
            const directory = $("<details>").appendTo(panel);
            $("<summary>").text(label("directory")+" / IncidentRelay").appendTo(directory);
            Object.values(data.people).forEach(u=>$("<div>").text([u.name,u.tg,u.slack].join(" / ")).appendTo(directory));
            const log = $("<div>").css({maxHeight:"220px",overflow:"auto"}).appendTo(panel);
            data.messages.forEach(m=>{
                const at = new Date(m.at).toLocaleString(document.documentElement.lang || "en",{timeZone:"Europe/Moscow"});
                const key = ["cover","cancel","handover"].includes(m.key) ? shiftLabel(m.key) : label(m.key);
                $("<div>").text([at+" MSK",key,m.detail,m.addresses.join(", ")].join(" / ")).appendTo(log);
            });
        }, xhr=>{if(test) showApiError(xhr);});
    }
    load(false);
});
