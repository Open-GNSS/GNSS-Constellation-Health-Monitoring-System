// The Almanac's Worker on this computer, as every test starts it.
import { readdirSync, readFileSync } from "node:fs";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";

const HERE = new URL(".", import.meta.url).pathname;
const FILES = ["worker.js", ...readdirSync(HERE).filter((name) => name.endsWith(".js") && name !== "worker.js")];   // the first one is the Worker

export const localWorker = (bindings) => new Miniflare(convertV4MiniflareOptions({
  modules: FILES.map((name) => ({ type: "ESModule", path: HERE + name })), modulesRoot: HERE, compatibilityDate: "2026-10-01", ...bindings }));

// Every migration in order, as the single statements D1's exec takes.
const folder = new URL("./migrations/", import.meta.url);
const allMigrations = readdirSync(folder).sort().map((name) => readFileSync(new URL(name, folder), "utf8")).join("\n");
export const migrationStatements = (() => {
  const cleanedLines = allMigrations.split("\n").map((line) => line.replace(/--.*$/, "").trim());
  const statements = [];
  let current = "";
  let inTrigger = false;

  for (const line of cleanedLines) {
    if (!line) continue;
    if (!inTrigger && /^CREATE TRIGGER /i.test(line)) inTrigger = true;
    current = current ? `${current} ${line}` : line;
    if (!line.endsWith(";")) continue;
    if (inTrigger && !/END;$/i.test(line)) continue;
    statements.push(current.slice(0, -1).replace(/\s+/g, " ").trim());
    current = "";
    inTrigger = false;
  }

  if (current.trim()) statements.push(current.replace(/\s+/g, " ").trim());
  return statements;
})();
