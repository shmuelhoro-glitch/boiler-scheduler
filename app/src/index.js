// Boiler app: calendar page + JSON store (KV). The GitHub Action reads /api/schedule.
import PAGE from "./page.html";
import ICON_SVG from "./icon.svg";
import ICON_PNG from "./icon.png";

const MANIFEST = JSON.stringify({
  name: "׳”׳“׳•׳“", short_name: "׳”׳“׳•׳“", lang: "he", dir: "rtl",
  start_url: "/", display: "standalone", background_color: "#f4f1ea", theme_color: "#f4f1ea",
  icons: [
    { src: "/icon.png", sizes: "512x512", type: "image/png", purpose: "any" },
    { src: "/icon.svg", sizes: "any", type: "image/svg+xml" },
  ],
});
// minimal service worker: needed so phones offer "install"; always goes to the network
const SW = `self.addEventListener("fetch", e => e.respondWith(fetch(e.request)));`;
const STATIC = {
  "/manifest.json": [MANIFEST, "application/manifest+json"],
  "/sw.js": [SW, "text/javascript"],
  "/icon.svg": [ICON_SVG, "image/svg+xml"],
  "/icon.png": [ICON_PNG, "image/png"],
};

const DEFAULTS = { weekday: "20:30", friday: "12:00" };
const KEY = "schedule";

const json = (data, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });

async function load(env) {
  return (await env.SCHED.get(KEY, "json")) || { days: {}, status: null };
}

// Israel local time parts
function nowIL() {
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Jerusalem", year: "numeric", month: "2-digit",
      day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
      .formatToParts(new Date()).map(x => [x.type, x.value]));
  return { day: `${p.year}-${p.month}-${p.day}`, hm: `${p.hour}:${p.minute}`, minute: Number(p.minute) };
}

async function dispatch(env, why) {
  const r = await fetch(
    `https://api.github.com/repos/${env.GH_REPO}/actions/workflows/run.yml/dispatches`,
    { method: "POST", body: JSON.stringify({ ref: "main" }),
      headers: { authorization: `Bearer ${(env.GH_TOKEN || "").replace(/[ן»¿\s]/g, "")}`, accept: "application/vnd.github+json",
                 "user-agent": "boiler-app" } });
  console.log("dispatch", why, r.status);
  return r.ok;
}

export default {
  // runs every minute: start the GitHub job exactly when something is due
  async scheduled(_event, env) {
    const data = await load(env);
    const t = nowIL();
    const st = data.status || {};
    const reasons = [];
    if (data.days[t.day]?.time === t.hm) reasons.push("start");
    if (st.off_at && Date.now() >= Date.parse(st.off_at) && st.off_sent !== st.off_at) reasons.push("off");
    if (t.minute % 10 === 0) reasons.push("check");
    if (!reasons.length) return;
    if (await dispatch(env, reasons.join("+")) && reasons.includes("off")) {
      data.status = { ...st, off_sent: st.off_at };
      await env.SCHED.put(KEY, JSON.stringify(data));
    }
  },

  async fetch(req, env) {
    const url = new URL(req.url);
    if (url.pathname === "/") {
      return new Response(PAGE, { headers: { "content-type": "text/html; charset=utf-8" } });
    }
    if (STATIC[url.pathname]) {
      const [body, type] = STATIC[url.pathname];
      return new Response(body, { headers: { "content-type": type, "cache-control": "public, max-age=86400" } });
    }
    if (!url.pathname.startsWith("/api/")) return new Response("not found", { status: 404 });
    if (req.headers.get("x-pin") !== env.PIN) return json({ error: "pin" }, 401);

    const data = await load(env);

    if (url.pathname === "/api/schedule" && req.method === "GET") {
      return json({ ...data, defaults: DEFAULTS });
    }

    const day = url.pathname.match(/^\/api\/day\/(\d{4}-\d{2}-\d{2})$/)?.[1];
    if (day && req.method === "PUT") {
      const body = await req.json();
      if (!/^\d{2}:\d{2}$/.test(body.time || "")) return json({ error: "time" }, 400);
      const minutes = body.minutes == null || body.minutes === "" ? null : Number(body.minutes);
      if (minutes !== null && !(minutes >= 0 && minutes <= 60)) return json({ error: "minutes" }, 400);
      data.days[day] = { time: body.time, minutes };
    } else if (day && req.method === "DELETE") {
      delete data.days[day];
    } else if (url.pathname === "/api/status" && req.method === "POST") {
      data.status = { ...(data.status || {}), ...(await req.json()), at: new Date().toISOString() };
    } else {
      return json({ error: "bad request" }, 400);
    }

    // drop days older than 7 days
    const cutoff = new Date(Date.now() - 7 * 864e5).toISOString().slice(0, 10);
    for (const d of Object.keys(data.days)) if (d < cutoff) delete data.days[d];

    await env.SCHED.put(KEY, JSON.stringify(data));
    return json({ ok: true, days: data.days });
  },
};
