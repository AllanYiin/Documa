import { readFile, readdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { canonical, hashFile, runTextTool } from "./rule-build-runtime.mjs";

async function captureShards(root, signal) {
  const folder = join(root, "annotations");
  const files = [];
  for (const source of (await readdir(folder, { withFileTypes: true })).filter((item) => item.isDirectory())) {
    for (const batch of (await readdir(join(folder, source.name), { withFileTypes: true }))
      .filter((item) => item.isFile() && /^batch-.*\.jsonl$/u.test(item.name))) {
      signal?.throwIfAborted();
      files.push({ path: source.name + "/" + batch.name, sha256: await hashFile(join(folder, source.name, batch.name)) });
    }
  }
  if (!files.length) throw new Error("找不到已選語料的標註分片");
  return files.sort((left, right) => left.path.localeCompare(right.path, "en"));
}

export async function trainCanonicalModel({
  python = "python", script, corpus, affectDirectory, baseline, executable, converter,
  staging, dictionary, signal
}) {
  if (!script || !corpus || !affectDirectory) throw new Error("全量建模尚未設定本機訓練來源");
  const shards = await captureShards(corpus, signal);
  const config = join(staging, "number-settings-source.json");
  const jsonModels = join(staging, "trained-models");
  const assets = join(staging, "trained-assets");
  await writeFile(config, canonical(dictionary) + "\n", { flag: "wx" });
  await runTextTool(python, [
    "-B", script, "build", "--output-dir", corpus, "--build-model-dir", jsonModels,
    "--number-settings-from", config, "--rule-assets", baseline, "--rule-segmenter", executable
  ], signal);
  await runTextTool(converter, [jsonModels, assets, affectDirectory], signal);
  if (canonical(shards) !== canonical(await captureShards(corpus, signal))) {
    throw new Error("訓練標註在建置期間已變更");
  }
  return {
    assets, shards,
    fingerprint: (await readFile(join(jsonModels, "model-fingerprint.txt"), "utf8")).trim(),
  };
}
