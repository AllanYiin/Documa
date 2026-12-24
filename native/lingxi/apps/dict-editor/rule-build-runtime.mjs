import { createHash } from "node:crypto";
import { createReadStream } from "node:fs";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import { spawn } from "node:child_process";
import { join } from "node:path";
import { createInterface } from "node:readline";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";

const modelFiles = ["hmm_bmes.bin", "hmm_pos.bin"];
export const assetFiles = ["dict.bin", ...modelFiles, "affect.bin"];

export const digest = (value) => createHash("sha256").update(value).digest("hex");

export function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value !== null && typeof value === "object") {
    return "{" + Object.keys(value).sort().map((key) =>
      JSON.stringify(key) + ":" + canonical(value[key])).join(",") + "}";
  }
  return JSON.stringify(value);
}

export async function hashFile(path) {
  const hash = createHash("sha256");
  for await (const chunk of createReadStream(path)) hash.update(chunk);
  return hash.digest("hex");
}

export async function hashAssets(directory) {
  const entries = [];
  for (const file of assetFiles) {
    try {
      entries.push([file, await hashFile(join(directory, file))]);
    } catch (error) {
      if (file !== "affect.bin" || error.code !== "ENOENT") throw error;
    }
  }
  return Object.fromEntries(entries);
}

function run(executable, args, signal) {
  signal?.throwIfAborted();
  const child = spawn(executable, args, { stdio: ["pipe", "pipe", "pipe"], windowsHide: true, signal });
  let stderr = "";
  child.stderr.setEncoding("utf8").on("data", (data) => { stderr = (stderr + data).slice(-4096); });
  const done = new Promise((resolve, reject) => {
    child.once("error", reject);
    child.once("close", (code) => {
      if (signal?.aborted) reject(signal.reason);
      else if (code !== 0) reject(new Error(stderr.trim() || ("LingXi 工具結束碼 " + code)));
      else resolve();
    });
  });
  return { child, done };
}

export async function analyzeLines(executable, assets, texts, output, signal, extraArgs = []) {
  if (!texts.length) return;
  const { child, done } = run(
    executable,
    ["--assets", assets, "--format", "jsonl", "--number-diagnostics", "--number-requests", ...extraArgs],
    signal
  );
  const input = Readable.from(function* () {
    for (const text of texts) yield JSON.stringify({ text }) + "\n";
  }());
  const send = pipeline(input, child.stdin);
  const receive = (async () => {
    let index = 0;
    const lines = createInterface({ input: child.stdout, crlfDelay: Infinity });
    try {
      for await (const line of lines) {
        if (index >= texts.length) throw new Error("分詞回應筆數超過輸入");
        output(JSON.parse(line), index++);
      }
      if (index !== texts.length) throw new Error("分詞回應筆數不足");
    } finally {
      lines.close();
    }
  })();
  try {
    await Promise.all([send, receive, done]);
  } catch (error) {
    if (child.exitCode === null && child.signalCode === null) child.kill();
    await Promise.allSettled([send, receive, done]);
    throw error;
  } finally {
    if (child.exitCode === null && child.signalCode === null) child.kill();
  }
}

export async function readNormalization(converter, assets, signal) {
  const { child, done } = run(converter, ["--dictionary-normalization", join(assets, "dict.bin")], signal);
  child.stdin.end();
  let stdout = "";
  const read = (async () => {
    for await (const chunk of child.stdout.setEncoding("utf8")) stdout += chunk;
  })();
  await Promise.all([done, read]);
  return JSON.parse(stdout);
}

export function textNormalizer(variants) {
  return (value) => Array.from(value.replace(/[A-Z]/g, (char) => char.toLowerCase()),
    (char) => Object.hasOwn(variants, char) ? variants[char] : char).join("");
}

export async function runTextTool(command, args, signal) {
  const { child, done } = run(command, args, signal);
  child.stdin.end();
  child.stdout.resume();
  await done;
}

export async function compileDictionary(
  converter, baseline, directory, dictionary, signal, managed = false, normalization = baseline
) {
  signal?.throwIfAborted();
  await mkdir(directory);
  const source = join(directory, "Dict.json");
  await writeFile(source, canonical(dictionary) + "\n", { flag: "wx" });
  const { child, done } = run(converter,
    ["--compile-dictionary", join(normalization, "dict.bin"), source, join(directory, "dict.bin"),
      ...(managed ? ["--managed-models", baseline] : []), "--studio-dictionary"], signal);
  child.stdin.end();
  child.stdout.resume();
  await done;
  for (const file of [...modelFiles, "affect.bin"]) {
    const from = join(baseline, file);
    const to = join(directory, file);
    try {
      await copyFile(from, to);
    } catch (error) {
      if (file !== "affect.bin" || error.code !== "ENOENT") throw error;
    }
  }
  signal?.throwIfAborted();
  return directory;
}

export async function loadRecord(path) {
  return JSON.parse(await readFile(path, "utf8"));
}