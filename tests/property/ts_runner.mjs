import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";

const modules = new Map();

for await (const line of createInterface({ input: process.stdin })) {
  const { module, fn, args } = JSON.parse(line);
  try {
    if (!modules.has(module)) modules.set(module, await import(pathToFileURL(module).href));
    const value = await modules.get(module)[fn](...args);
    process.stdout.write(JSON.stringify({ ok: value }) + "\n");
  } catch (error) {
    process.stdout.write(JSON.stringify({ error: String(error) }) + "\n");
  }
}
