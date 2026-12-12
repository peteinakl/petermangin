// Serves the static site, and relays PostHog traffic through /rly/* on this
// domain so analytics isn't dropped by blockers that block posthog.com hosts.
const RELAY = "/rly";
const API_HOST = "us.i.posthog.com";
const ASSET_HOST = "us-assets.i.posthog.com";

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname === "/forecast.json") return forecast(request, ctx);
    if (url.pathname === RELAY || url.pathname.startsWith(RELAY + "/")) {
      return relay(request, url, ctx);
    }
    return env.ASSETS.fetch(request);
  },
};

async function relay(request, url, ctx) {
  let path = url.pathname.slice(RELAY.length) || "/";
  let search = url.search;
  // index.html sends /rly/z/<base64url of path+query> so blocklist path rules don't match.
  if (path.startsWith("/z/")) {
    try {
      const b64 = path.slice(3).replace(/-/g, "+").replace(/_/g, "/");
      const decoded = new URL(atob(b64 + "=".repeat((4 - (b64.length % 4)) % 4)), "https://relay.invalid");
      path = decoded.pathname;
      search = decoded.search;
    } catch {
      return new Response("Bad relay path", { status: 400 });
    }
  }
  const isAsset = path.startsWith("/static/") || path.startsWith("/array/");
  const target = `https://${isAsset ? ASSET_HOST : API_HOST}${path}${search}`;

  if (isAsset && request.method === "GET") {
    const cache = caches.default;
    const hit = await cache.match(request);
    if (hit) return hit;
    const res = await fetch(target, { cf: { cacheTtl: 3600 } });
    if (res.ok) ctx.waitUntil(cache.put(request, res.clone()));
    return res;
  }

  const headers = new Headers(request.headers);
  headers.delete("cookie");
  const ip = request.headers.get("cf-connecting-ip");
  if (ip) headers.set("x-forwarded-for", ip);
  return fetch(target, {
    method: request.method,
    headers,
    body: ["GET", "HEAD"].includes(request.method) ? undefined : request.body,
    redirect: "manual",
  });
}

// Fixed sites only. Keep visitors' network details out of upstream requests.
// Order matches the four city pins, then the Southern Alps near Aoraki.
const sites = [[-36.85,174.76],[-41.29,174.78],[-43.53,172.64],[-45.03,168.66],[-43.6,170.14]];
async function forecast(request, ctx) {
  if (request.method !== "GET") return new Response(null, {status:405});
  const key = new Request(new URL("/forecast.json", request.url));
  const cache = caches.default;
  const hit = await cache.match(key);
  if (hit) return hit;
  const results = await Promise.allSettled(sites.map(async ([lat, lon]) => {
    const url = new URL("https://api.met.no/weatherapi/locationforecast/2.0/compact");
    url.search = new URLSearchParams({lat,lon});
    const response = await fetch(url, {
      headers: {"User-Agent":"PeterManginMap/1.0 https://www.petermangin.co.nz/"},
      signal: AbortSignal.timeout(5000)
    });
    if (!response.ok) throw Error("Forecast unavailable");
    if (response.status === 203) console.warn("MET forecast API version deprecated");
    const {properties} = await response.json();
    const hour = properties.timeseries.find(row => Math.abs(Date.parse(row.time) - Date.now()) < 3600000 && Date.parse(row.time) <= Date.now());
    const temp = hour?.data.instant.details.air_temperature;
    const symbol = hour?.data.next_1_hours?.summary.symbol_code || hour?.data.next_6_hours?.summary.symbol_code;
    if (!Number.isFinite(temp) || !symbol) throw Error("Incomplete forecast");
    return {temp:Math.round(temp), symbol:symbol.split("_")[0], time:hour.time};
  }));
  const rows = results.map(result => result.value ?? null);
  const available = rows.some(Boolean);
  const response = Response.json(rows, {
    status:available ? 200 : 503,
    headers:{"Cache-Control":available ? "public, max-age=900, s-maxage=3600" : "no-store"}
  });
  if (available) ctx.waitUntil(cache.put(key, response.clone()));
  return response;
}
