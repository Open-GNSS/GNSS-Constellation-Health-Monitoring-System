import { handleFiles, handleKept } from "./files.js";
import { handleExport, handleHealth, handleHistory, handleSnapshotByKey, handleSnapshotLatest, handleTrace, methodNotAllowed } from "./reads.js";
import { handleReadings } from "./readings.js";
import { ROLE_CONFIG } from "./roles.js";
import { handleWrite } from "./write.js";

const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

function constantTimeEquals(left, right) {
  const a = new TextEncoder().encode(left);
  const b = new TextEncoder().encode(right);
  let diff = a.length ^ b.length;
  const length = Math.max(a.length, b.length);
  for (let i = 0; i < length; i += 1) {
    diff |= (a[i] ?? 0) ^ (b[i] ?? 0);
  }
  return diff === 0;
}

function parseBearer(request) {
  const header = request.headers.get("Authorization");
  if (!header) return null;
  const [scheme, token, ...rest] = header.split(" ");
  if (rest.length || scheme !== "Bearer" || !token) return null;
  return token;
}

export function resolveRole(request, env) {
  const token = parseBearer(request);
  if (!token) return null;
  let role = null;   // every secret is compared, so the time taken never tells which role a token holds
  for (const [roleName, config] of Object.entries(ROLE_CONFIG)) {
    const secret = String(env[config.secret] ?? "");
    if (secret && constantTimeEquals(token, secret) && role === null) role = roleName;
  }
  return role;
}

const unauthorized = () => json(401, { error: "unauthorized", problem: "missing or invalid bearer token" });

export default {
  async fetch(request, env) {
    try {
      const url = new URL(request.url);
      const { pathname } = url;

      if (pathname === "/v1/write") {
        if (request.method !== "POST") return methodNotAllowed("POST");
        const role = resolveRole(request, env);
        if (!role) return unauthorized();
        return await handleWrite(request, env, role);
      }

      if (pathname === "/v1/snapshot/latest") {
        if (request.method !== "GET") return methodNotAllowed("GET");
        return await handleSnapshotLatest(env);
      }

      if (pathname.startsWith("/v1/snapshot/")) {
        if (request.method !== "GET") return methodNotAllowed("GET");
        const key = decodeURIComponent(pathname.slice("/v1/snapshot/".length));
        return await handleSnapshotByKey(env, key);
      }

      if (pathname === "/v1/files" || pathname.startsWith("/v1/files/")) {
        const path = pathname === "/v1/files" ? null : pathname.slice("/v1/files/".length);
        return await handleFiles(request, env, path, request.method === "GET" ? null : resolveRole(request, env));
      }

      if (pathname.startsWith("/v1/kept/")) {
        return await handleKept(request, env, pathname.slice("/v1/kept/".length), resolveRole(request, env));
      }

      if (pathname === "/v1/news-readings") {
        if (request.method !== "GET") return methodNotAllowed("GET");
        return await handleReadings(request, env);
      }

      if (pathname.startsWith("/v1/trace/")) {
        if (request.method !== "GET") return methodNotAllowed("GET");
        const parts = pathname.split("/");
        if (parts.length !== 5 || !parts[3] || !parts[4]) return json(404, { error: "not_found", problem: "unknown path" });
        return await handleTrace(request, env, decodeURIComponent(parts[3]), decodeURIComponent(parts[4]));
      }

      if (pathname.startsWith("/v1/history/")) {
        if (request.method !== "GET") return methodNotAllowed("GET");
        const parts = pathname.split("/");
        if (parts.length !== 5 || !parts[3] || !parts[4]) return json(404, { error: "not_found", problem: "unknown path" });
        return await handleHistory(request, env, decodeURIComponent(parts[3]), decodeURIComponent(parts[4]));
      }

      if (pathname.startsWith("/v1/export/")) {
        if (request.method !== "GET") return methodNotAllowed("GET");
        const role = resolveRole(request, env);
        if (!role) return unauthorized();
        // The news engine reads its own record too: what it has already asked about, answers turned down included.
        const own = role === "news" && pathname === "/v1/export/news_reading";
        if (role !== "export" && !own) return json(403, { error: "forbidden", problem: "token may not read exports" });
        const table = decodeURIComponent(pathname.slice("/v1/export/".length));
        return await handleExport(request, env, table);
      }

      if (pathname === "/v1/health") {
        if (request.method !== "GET") return methodNotAllowed("GET");
        return await handleHealth(env);
      }

      return json(404, { error: "not_found", problem: "unknown path" });
    } catch (error) {
      return json(500, { error: "internal_error", problem: String(error?.message ?? error) });
    }
  },
};
