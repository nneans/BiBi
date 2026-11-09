// The published dashboard has no server: /api/... answers come from the JSON that export.py saved under /data/.
//   GET  /api/<path>                  -> /data/<path>.json   (query strings such as ?v= are ignored)
//   GET  /api/products/<id>/image     -> /data/products/<id>/image.jpg|.png|.webp
//   POST /api/trace                   -> /data/trace/<hash>.json, only for the example reviews export.py traced
//   anything else that writes         -> 403

const IMAGE_TYPES = [".jpg", ".png", ".webp"];

function json(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8" },
  });
}

// Pages answers a missing file with index.html (the app's own routes), so a hit must not be HTML
async function asset(env, request, path) {
  const r = await env.ASSETS.fetch(new URL(path, request.url));
  const type = r.headers.get("Content-Type") || "";
  return r.ok && !type.startsWith("text/html") ? r : null;
}

// same as export.py: sha256 of "<product id>\n<text>", first 16 hex digits
async function traceKey(product, text) {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(`${product ?? ""}\n${text}`),
  );
  return [...new Uint8Array(digest)]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("")
    .slice(0, 16);
}

export async function onRequest({ request, env }) {
  const path = new URL(request.url).pathname.replace(/^\/api\//, "").replace(/\/+$/, "");

  if (request.method === "POST" && path === "trace") {
    let body;
    try {
      body = await request.json();
    } catch {
      return json(400, { detail: "Bad request" });
    }
    const key = await traceKey(body.product_id, String(body.text ?? "").trim());
    return (
      (await asset(env, request, `/data/trace/${key}.json`)) ??
      json(404, { detail: "공개판에서는 예시 문장만 분석할 수 있습니다." })
    );
  }
  if (request.method !== "GET" && request.method !== "HEAD")
    return json(403, { detail: "공개판에서는 바꿀 수 없습니다." });
  if (path.includes("..")) return json(404, { detail: "Not found" });

  if (/^products\/[^/]+\/image$/.test(path)) {
    for (const ext of IMAGE_TYPES) {
      const r = await asset(env, request, `/data/${path}${ext}`);
      if (r) return r;
    }
    return json(404, { detail: "No photo" });
  }
  return (await asset(env, request, `/data/${path}.json`)) ?? json(404, { detail: "Not found" });
}
