#!/usr/bin/env node

import { createHash } from "node:crypto";
import { mkdtemp, open, readFile, rm, unlink } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import {
  applySampledFrequencies,
  bootstrapState,
  parseFrequencyDictionary,
  parseState,
  writeJsonAtomically
} from "./frequency-core.mjs";
import {
  buildSamplingPlan,
  countAcceptedTokens,
  createNormalizer,
  extractCandidateSentences,
  writeUserDictionary
} from "./candidate-sampling.mjs";
import { runLingxiSegmenter } from "./segmenter-runner.mjs";
import { createRuleWorkspace } from "../rule-workspace.mjs";
import { wrapDictionaryEntries } from "../number-merge.js";

const scriptDirectory = dirname(fileURLToPath(import.meta.url));
const repositoryRoot = resolve(scriptDirectory, "../../..");
const defaultCorpora = [
  "trident-traindata-ckip.txt",
  "news-ckip.txt",
  "ptt-ckip.txt"
].map((name) =>
  resolve(
    repositoryRoot,
    ".corpus-work/model-evaluation/ckip-segmented-sources",
    name
  )
);
const defaultSegmenter = resolve(
  repositoryRoot,
  "target/release",
  process.platform === "win32" ? "lingxi.exe" : "lingxi"
);
const defaultAssets = resolve(repositoryRoot, "assets");

function usage() {
  return `用法：
  node batch/frequency-job.mjs --dictionary <Dict.json> [選項]

選項：
  --workbench <path>         採用指定工作台的生效規則、模型與有效詞條
  --state <path>             狀態檔；預設為 <Dict.json>.frequency-state.json
  --corpus <path>            CKIP 分詞語料，可重複三次；省略時使用專案內三份語料
  --threshold <n>            待計算 canonical 新詞達此數量才執行；預設 20
  --segmenter <path>         LingXi CLI；預設 target/release/lingxi
  --assets <path>            LingXi 模型資產；預設專案 assets
  --bootstrap-existing       首次建立狀態，將既有詞條視為已計算且不改詞頻
  --resample <word>          只重算指定的具體詞條，可重複指定，直接執行
  --force                    未達門檻仍執行
  --dry-run                  計算但不回寫
  --help                     顯示說明

環境變數：LINGXI_DICTIONARY_PATH、LINGXI_FREQUENCY_THRESHOLD、
          LINGXI_SEGMENTER_PATH、LINGXI_ASSETS`;
}

function parsePositiveInteger(raw, label) {
  const value = Number(raw);
  if (!Number.isInteger(value) || value <= 0) throw new TypeError(`${label} 必須是正整數`);
  return value;
}

function parseArgs(argv) {
  const options = {
    dictionary: process.env.LINGXI_DICTIONARY_PATH || "",
    state: "",
    workbench: null,
    corpora: [],
    resample: [],
    threshold: parsePositiveInteger(process.env.LINGXI_FREQUENCY_THRESHOLD || "20", "門檻"),
    segmenter: process.env.LINGXI_SEGMENTER_PATH || defaultSegmenter,
    assets: process.env.LINGXI_ASSETS || defaultAssets,
    bootstrapExisting: false,
    force: false,
    dryRun: false,
    help: false
  };
  for (let index = 0; index < argv.length; index += 1) {
    const argument = argv[index];
    if (argument === "--dictionary") options.dictionary = argv[++index] || "";
    else if (argument === "--state") options.state = argv[++index] || "";
    else if (argument === "--workbench") {
      options.workbench = argv[++index];
      if (!options.workbench) throw new TypeError("--workbench 後須提供資料夾");
    }
    else if (argument === "--corpus") options.corpora.push(argv[++index] || "");
    else if (argument === "--threshold") {
      options.threshold = parsePositiveInteger(argv[++index], "門檻");
    } else if (argument === "--segmenter") options.segmenter = argv[++index] || "";
    else if (argument === "--assets") options.assets = argv[++index] || "";
    else if (argument === "--bootstrap-existing") options.bootstrapExisting = true;
    else if (argument === "--resample") options.resample.push(argv[++index] || "");
    else if (argument === "--force") options.force = true;
    else if (argument === "--dry-run") options.dryRun = true;
    else if (argument === "--help" || argument === "-h") options.help = true;
    else throw new TypeError(`未知參數：${argument}`);
  }
  if (options.corpora.some((path) => !path)) throw new TypeError("--corpus 後必須提供路徑");
  if (options.resample.some((word) => !word.trim())) throw new TypeError("--resample 後必須提供詞條");
  if (!options.segmenter) throw new TypeError("--segmenter 後必須提供路徑");
  if (!options.assets) throw new TypeError("--assets 後必須提供路徑");
  return options;
}

function emit(summary) {
  process.stdout.write(`${JSON.stringify(summary, null, 2)}\n`);
}

function mapToObject(map) {
  return Object.fromEntries(map);
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  if (options.help) {
    process.stdout.write(`${usage()}\n`);
    return;
  }
  if (!options.dictionary) throw new TypeError("缺少 --dictionary <Dict.json>");

  const dictionaryPath = resolve(options.dictionary);
  const statePath = resolve(options.state || `${dictionaryPath}.frequency-state.json`);
  const corpusPaths = (options.corpora.length ? options.corpora : defaultCorpora).map((path) =>
    resolve(path)
  );
  const dictionaryText = await readFile(dictionaryPath, "utf8");
  const { entries: fullDictionary, numberSettings: storedNumberSettings } = parseFrequencyDictionary(dictionaryText);
  const workspace = options.workbench ? createRuleWorkspace({ directory: options.workbench, masterPath: dictionaryPath }) : null;
  const active = workspace ? await workspace.frequencyContext() : null;
  const excluded = new Set(active?.excludedWords ?? []);
  const dictionary = Object.fromEntries(
    Object.entries(fullDictionary).filter(([word]) => !excluded.has(word))
  );
  const numberSettings = active?.numberSettings ?? storedNumberSettings;
  const withCurrentVersion = (update) => workspace
    ? workspace.withFrequencySnapshot(active?.id ?? null, update) : update();
  const normalize = createNormalizer();
  const resample = [...new Set(options.resample.map(normalize))];
  if (resample.length) {
    const words = new Set(Object.keys(dictionary).map(normalize));
    for (const word of resample) {
      if (!words.has(word)) throw new Error("主詞典沒有可重新統計的詞條：" + word);
    }
  }

  let state;
  let stateText;
  try {
    stateText = await readFile(statePath, "utf8");
    state = parseState(stateText);
  } catch (error) {
    if (error?.code !== "ENOENT") throw error;
    if (!options.bootstrapExisting || resample.length) {
      throw new Error(
        `找不到狀態檔 ${statePath}；首次執行請加 --bootstrap-existing，避免重算既有詞條`
      );
    }
    state = bootstrapState(dictionary, new Date().toISOString(), normalize);
    if (!options.dryRun) await withCurrentVersion(() => writeJsonAtomically(statePath, state));
    emit({
      status: options.dryRun ? "bootstrap-dry-run" : "bootstrapped",
      statePath,
      entries: Object.keys(dictionary).length,
      canonicalEntries: Object.keys(state.sampled).length
    });
    return;
  }

  const plan = buildSamplingPlan(dictionary, state, normalize, resample);
  if (plan.length < options.threshold && !options.force && !resample.length) {
    emit({
      status: "below-threshold",
      pending: plan.length,
      threshold: options.threshold,
      remaining: options.threshold - plan.length
    });
    return;
  }
  if (plan.length === 0) {
    emit({ status: "up-to-date", pending: 0, threshold: options.threshold });
    return;
  }

  const lockPath = `${statePath}.lock`;
  const lock = await open(lockPath, "wx").catch((error) => {
    if (error?.code === "EEXIST") throw new Error(`已有詞頻批次正在執行：${lockPath}`);
    throw error;
  });
  let temporaryDirectory = null;
  try {
    await lock.writeFile(`${process.pid}\n`, "utf8");
    temporaryDirectory = await mkdtemp(join(dirname(statePath), ".lingxi-frequency-"));
    const userDictionaryPath = join(temporaryDirectory, "provisional-user-dict.txt");
    await writeUserDictionary(userDictionaryPath, plan);
    const settingsPath = numberSettings ? join(temporaryDirectory, "number-settings.json") : null;
    const settingsJson = numberSettings ? JSON.stringify(numberSettings) : null;
    if (settingsPath) await writeJsonAtomically(settingsPath, numberSettings);
    const numberSettingsSource = settingsJson
      ? { source: "dictionary", sha256: createHash("sha256").update(settingsJson).digest("hex") }
      : { source: "assets" };

    const counts = new Map(plan.map(({ canonical }) => [canonical, 0]));
    const sources = [];
    const generatedByRule = new Map();
    for (let index = 0; index < corpusPaths.length; index += 1) {
      const candidatePath = join(temporaryDirectory, `source-${index}-candidates.txt`);
      const segmentedPath = join(temporaryDirectory, `source-${index}-segmented.jsonl`);
      const source = await extractCandidateSentences(
        corpusPaths[index],
        candidatePath,
        counts.keys(),
        normalize
      );
      let accepted = new Map(plan.map(({ canonical }) => [canonical, 0]));
      let generated = new Map(accepted);
      let ruleCounts = new Map();
      let outputLines = 0;
      if (source.candidateLines > 0) {
        await runLingxiSegmenter({
          executable: resolve(options.segmenter),
          assets: active?.assets ?? resolve(options.assets),
          userDictionary: userDictionaryPath,
          numberSettings: settingsPath,
          input: candidatePath,
          output: segmentedPath
        });
        ({ accepted, generated, generatedByRule: ruleCounts, outputLines } = await countAcceptedTokens(
          segmentedPath,
          counts.keys(),
          normalize
        ));
      }
      if (outputLines !== source.candidateLines) {
        throw new Error(
          `${source.path} 候選句 ${source.candidateLines} 筆，但分詞器輸出 ${outputLines} 筆`
        );
      }
      for (const [word, frequency] of accepted) {
        counts.set(word, counts.get(word) + frequency);
      }
      for (const [rule, count] of ruleCounts) {
        generatedByRule.set(rule, (generatedByRule.get(rule) ?? 0) + count);
      }
      sources.push({
        path: source.path,
        bytes: source.bytes,
        modifiedAt: source.modifiedAt,
        lines: source.lines,
        tokens: source.tokens,
        candidateLines: source.candidateLines,
        rawOccurrences: mapToObject(source.rawOccurrences),
        originalTokenOccurrences: mapToObject(source.originalTokenOccurrences),
        acceptedOccurrences: mapToObject(accepted),
        generatedOccurrences: mapToObject(generated),
        generatedByRule: mapToObject(ruleCounts),
        rejectedOccurrences: Object.fromEntries(
          [...source.rawOccurrences].map(([word, raw]) => [word, raw - accepted.get(word) - generated.get(word)])
        )
      });
    }

    const sampledAt = new Date().toISOString();
    const batchId = `frequency-${sampledAt}`;
    for (const word of resample) delete state.sampled[word];
    const updated = applySampledFrequencies(dictionary, state, counts, {
      sampledAt,
      batchId,
      normalize
    });
    state.lastBatch = {
      id: batchId,
      sampledAt,
      method: "normalized-candidate-resegmentation",
      numberSettings: numberSettingsSource,
      activeBundle: active?.id ?? null,
      generatedByRule: mapToObject(generatedByRule),
      words: updated.length,
      zeroFrequencyWords: updated.filter((item) => item.frequency === 0).length,
      provisional: plan,
      sources
    };

    if (!options.dryRun) {
      await withCurrentVersion(async () => {
        const [currentDictionary, currentState] = await Promise.all([
          readFile(dictionaryPath, "utf8"),
          readFile(statePath, "utf8")
        ]);
        if (currentDictionary !== dictionaryText || currentState !== stateText) {
          throw new Error("統計期間主詞典或詞頻狀態已變更，請重新執行");
        }
        await writeJsonAtomically(dictionaryPath, wrapDictionaryEntries(fullDictionary, storedNumberSettings));
        await writeJsonAtomically(statePath, state);
      });
    }
    emit({
      status: options.dryRun ? "dry-run" : "updated",
      method: state.lastBatch.method,
      numberSettings: numberSettingsSource,
      activeBundle: active?.id ?? null,
      generatedByRule: state.lastBatch.generatedByRule,
      dictionaryPath,
      statePath,
      pending: plan.length,
      updated: updated.length,
      zeroFrequencyWords: state.lastBatch.zeroFrequencyWords,
      provisional: plan,
      sources,
      frequencies: mapToObject(counts)
    });
  } finally {
    if (temporaryDirectory) await rm(temporaryDirectory, { recursive: true, force: true });
    await lock.close();
    await unlink(lockPath).catch(() => {});
  }
}

main().catch((error) => {
  process.stderr.write(`詞頻批次失敗：${error.message}\n`);
  process.exitCode = 1;
});
