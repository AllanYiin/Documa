import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { readWorkspacePath, workspacePaths } from "./workspace.mjs";

const [command, ...argumentsFromUser] = process.argv.slice(2);
const installRoot = dirname(process.execPath);
const paths = workspacePaths(await readWorkspacePath(installRoot));

if (command === "frequency") {
  const defaults = [
    "--dictionary", paths.dictionary,
    "--segmenter", join(installRoot, "tools", "lingxi.exe"),
    "--assets", join(installRoot, "models")
  ];
  if (!argumentsFromUser.includes("--dictionary")) {
    defaults.push("--state", paths.frequency, "--workbench", join(paths.root, "rules"));
  }
  if (!argumentsFromUser.includes("--corpus")) {
    for (const name of ["trident-traindata-ckip.txt", "news-ckip.txt", "ptt-ckip.txt"]) {
      defaults.push("--corpus", join(paths.training, name));
    }
  }
  process.argv.splice(2, process.argv.length, ...defaults, ...argumentsFromUser);
  await import("../batch/frequency-job.mjs");
} else if (command === "migrate-emotions") {
  const taxonomy = fileURLToPath(new URL("../emotion-taxonomy.json", import.meta.url));
  process.argv.splice(2, process.argv.length, "--dictionary", paths.dictionary, "--taxonomy", taxonomy, ...argumentsFromUser);
  await import("../batch/migrate-emotions.mjs");
} else {
  throw new Error("請指定 frequency 或 migrate-emotions。");
}
