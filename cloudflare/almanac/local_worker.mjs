// The Almanac's Worker on this computer, as every test starts it.
import { readdirSync } from "node:fs";
import { Miniflare, convertV4MiniflareOptions } from "miniflare";

const HERE = new URL(".", import.meta.url).pathname;
const FILES = ["worker.js", ...readdirSync(HERE).filter((name) => name.endsWith(".js") && name !== "worker.js")];   // the first one is the Worker

export const localWorker = (bindings) => new Miniflare(convertV4MiniflareOptions({
  modules: FILES.map((name) => ({ type: "ESModule", path: HERE + name })), modulesRoot: HERE, compatibilityDate: "2026-10-01", ...bindings }));
