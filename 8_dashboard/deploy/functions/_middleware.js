// Every request to the published dashboard needs the password (the browser's own login box; any user name).
// Set it once with: npx wrangler pages secret put DASHBOARD_PASSWORD --project-name <project>
// Without it set, nothing is served.

const encoder = new TextEncoder();

async function same(a, b) {
  // compare digests, so the time taken says nothing about the password
  const [x, y] = await Promise.all(
    [a, b].map((s) => crypto.subtle.digest("SHA-256", encoder.encode(s))),
  );
  const u = new Uint8Array(x);
  const v = new Uint8Array(y);
  let diff = 0;
  for (let i = 0; i < u.length; i++) diff |= u[i] ^ v[i];
  return diff === 0;
}

function passwordOf(request) {
  const header = request.headers.get("Authorization") || "";
  if (!header.startsWith("Basic ")) return null;
  try {
    const decoded = new TextDecoder().decode(
      Uint8Array.from(atob(header.slice(6)), (c) => c.charCodeAt(0)),
    );
    return decoded.slice(decoded.indexOf(":") + 1);
  } catch {
    return null;
  }
}

export async function onRequest({ request, env, next }) {
  const expected = env.DASHBOARD_PASSWORD;
  if (!expected)
    return new Response("DASHBOARD_PASSWORD is not set for this project.", { status: 503 });
  const given = passwordOf(request);
  if (given !== null && (await same(given, expected))) return next();
  return new Response("비밀번호가 필요합니다.", {
    status: 401,
    headers: {
      "WWW-Authenticate": 'Basic realm="BiBi dashboard", charset="UTF-8"',
      "Content-Type": "text/plain; charset=utf-8",
    },
  });
}
