import { mkdir, mkdtemp, open, readFile, readdir, realpath, rename, rm, unlink, writeFile } from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { randomUUID } from "node:crypto";
import { measurementUnitKey, readNumberSettings, wrapDictionaryEntries } from "./number-merge.js";
import { trainCanonicalModel } from "./rule-training-job.mjs";
import { assessCoverage, effectiveEntries, masterEntries, validateCoverageDocuments } from "./rule-coverage.mjs";
import { analyzeLines, canonical, compileDictionary, digest, hashAssets, hashFile, loadRecord } from "./rule-build-runtime.mjs";

const idPattern = /^[a-f0-9]{64}$/u;
const idOf = (value) => digest(canonical(value));
const digestOf = (value) => digest(Buffer.from(value, "utf8"));
const validId = (id) => {
  if (typeof id !== "string" || !idPattern.test(id)) throw new Error("版本識別不合法");
  return id;
};

export class RuleWorkspaceConflict extends Error {
  constructor(message) {
    super(message);
    this.name = "RuleWorkspaceConflict";
    this.status = 409;
  }
}

async function readOptional(path, fallback = null) {
  try {
    return await loadRecord(path);
  } catch (error) {
    if (error.code === "ENOENT") return fallback;
    throw error;
  }
}

async function writeRecord(path, value) {
  const temporary = join(dirname(path), "." + randomUUID() + ".tmp");
  let committed = false;
  try {
    await writeFile(temporary, canonical(value) + "\n", { flag: "wx", flush: true });
    await rename(temporary, path);
    committed = true;
  } finally {
    if (!committed) await unlink(temporary).catch(() => {});
  }
}

async function removeOwnedDirectory(root, directory, namePattern = /^(scan|build)-[A-Za-z0-9_-]+$/u) {
  const parent = await realpath(root);
  const actual = await realpath(directory);
  if (dirname(actual) !== parent || !namePattern.test(actual.slice(parent.length + 1))) {
    throw new Error("無法確認工作暫存位置");
  }
  await rm(actual, { recursive: true, force: true });
}

function priorApprovalMatches(previous, row, entries) {
  return previous && previous.ruleId === row.ruleId && previous.pos === row.originalPos &&
    previous.entryFingerprint === idOf(row.words.map((word) => [word, entries[word]]));
}

function rebaseDraftUnits(draft, current, target) {
  if (!draft) return null;
  const entriesByName = (units = []) => new Map(units.map((entry) => [measurementUnitKey(entry.unit), entry]));
  const before = entriesByName(current.measurementUnits);
  const after = entriesByName(target.measurementUnits);
  const pending = entriesByName(draft.numberSettings.measurementUnits);
  // Apply only changes made in the active unit table so pending-only units stay in the draft.
  for (const key of before.keys()) {
    if (!after.has(key)) pending.delete(key);
  }
  for (const [key, entry] of after) {
    const previous = before.get(key);
    if (entry.unit !== previous?.unit || entry.category !== previous?.category) pending.set(key, entry);
  }
  const numberSettings = readNumberSettings({ ...draft.numberSettings, measurementUnits: [...pending.values()] });
  const rev = idOf(numberSettings);
  return rev === idOf(target) ? null : { rev, numberSettings };
}

const summarizeRows = (report, hidden) => report.rows
  .filter((row) => row.words.every((word) => !hidden.has(word)))
  .map(({ evidence, counterexample, ...row }) => ({ ...row, hasConflictExample: Boolean(counterexample) }));

export function createRuleWorkspace({ directory, masterPath, baseline, executable, converter, training, corpusDirectories = [] }) {
  const root = resolve(directory);
  const pointerFile = join(root, "state.json");
  const scans = join(root, "scans");
  const bundles = join(root, "bundles");
  const lockPath = join(root, "work.lock");
  const draftFile = join(root, "draft.json");

  async function initialize() {
    await Promise.all([mkdir(scans, { recursive: true }), mkdir(bundles, { recursive: true })]);
  }

  const state = () => readOptional(pointerFile, { currentScan: null, active: null, ready: null, history: [] });
  const readDraft = (snapshot) => Object.hasOwn(snapshot, "draft") ? snapshot.draft : readOptional(draftFile);
  const activeHistory = (snapshot) => snapshot.history ?? [snapshot.active].filter(Boolean);
  const readMaster = () => readFile(masterPath, "utf8");

  async function exclusive(action) {
    await initialize();
    let lock;
    try {
      lock = await open(lockPath, "wx");
    } catch (error) {
      if (error.code === "EEXIST") throw new RuleWorkspaceConflict("另有規則操作正在執行");
      throw error;
    }
    try {
      await lock.writeFile(canonical({ process: process.pid, startedAt: new Date().toISOString(), job: randomUUID() }));
      return await action();
    } finally {
      await lock.close();
      await unlink(lockPath);
    }
  }

  async function storedBundle(id) {
    if (!id) return null;
    const folder = join(bundles, validId(id));
    const manifest = await loadRecord(join(folder, "manifest.json"));
    if (manifest.id !== id) throw new Error("版本指紋不一致");
    return { folder, manifest };
  }

  async function verifyBundle(id) {
    const bundle = await storedBundle(id);
    if (!bundle) throw new Error("找不到建置版本");
    const { folder, manifest } = bundle;
    const { id: recorded, ...payload } = manifest;
    if (idOf(payload) !== recorded) throw new Error("版本清單完整性檢查失敗");
    for (const section of ["effective", "compatible"]) {
      const modelDir = join(folder, section);
      if (canonical(await hashAssets(modelDir)) !== canonical(manifest.models[section]) ||
          await hashFile(join(modelDir, "Dict.json")) !== manifest.dictionaries[section]) {
        throw new Error("模型資產或有效詞典雜湊不一致");
      }
    }
    return bundle;
  }

  async function workspaceCorpus() {
    for (const directory of corpusDirectories) {
      const entries = await readdir(directory, { withFileTypes: true }).catch((error) => {
        if (error.code === "ENOENT") return [];
        throw error;
      });
      const names = entries.filter((entry) => entry.isFile() && entry.name.toLowerCase().endsWith(".txt"))
        .map(({ name }) => name).sort();
      if (names.length) {
        return Promise.all(names.map(async (name) => {
          const path = join(directory, name);
          return { name, path, hash: await hashFile(path) };
        }));
      }
    }
    throw new Error("工作區 corpora 沒有可掃描的 TXT 語料。");
  }

  async function checkInputs(report) {
    const masterText = await readMaster();
    if (digestOf(masterText) !== report.masterHash ||
        canonical(report.baselineAssets) !== canonical(await hashAssets(baseline))) {
      throw new RuleWorkspaceConflict("母字典或基線已變更，請重新掃描");
    }
    for (const { name, path, hash } of report.corpus ?? []) {
      if (await hashFile(path).catch(() => null) !== hash) {
        throw new RuleWorkspaceConflict("語料「" + name + "」已變更或無法讀取，請重新掃描");
      }
    }
    return masterText;
  }

  async function currentReport(id, snapshot) {
    if (snapshot.currentScan !== id) throw new RuleWorkspaceConflict("預覽已過期，請重新掃描");
    return loadRecord(join(scans, validId(id) + ".json"));
  }

  function showBundle(bundle) {
    if (!bundle) return null;
    const { manifest } = bundle;
    return { id: manifest.id, ruleset: manifest.ruleset, excludedCount: manifest.excludedWords.length };
  }

  async function interruptedLock() {
    let owner;
    try {
      owner = await readOptional(lockPath);
    } catch (error) {
      if (error instanceof SyntaxError) return null;
      throw error;
    }
    if (!owner) return null;
    if (!Number.isSafeInteger(owner.process) || owner.process <= 0 || typeof owner.job !== "string") {
      throw new Error("無法確認鎖檔持有者，請核對本機工作狀態");
    }
    try {
      process.kill(owner.process, 0);
      return null;
    } catch (error) {
      if (error.code === "ESRCH") return owner;
      if (error.code === "EPERM") return null;
      throw error;
    }
  }

  async function activeSettings(snapshot) {
    const bundle = await storedBundle(snapshot.active);
    if (bundle) {
      const report = await loadRecord(join(scans, validId(bundle.manifest.scan) + ".json"));
      return report.numberSettings;
    }
    return masterEntries(await readMaster()).numberSettings;
  }

  async function buildBundle(snapshot, report, review, { signal, progress, retrain, unitsOnly, inheritedModels }) {
    const masterText = await checkInputs(report);
    const { entries } = masterEntries(masterText);
    const active = await storedBundle(snapshot.active);
    const approved = new Set(unitsOnly ? Object.keys(active?.manifest.approvals ?? {}) : review.approvals);
    for (const row of report.rows) {
      if (row.reason === "covered" && priorApprovalMatches(active?.manifest.approvals[row.id], row, entries)) {
        approved.add(row.id);
      }
    }

    const staging = await mkdtemp(join(root, "build-"));
    try {
      let trained = null;
      if (retrain) {
        if (!training) throw new Error("本機尚未指定訓練標註與 Python 環境");
        progress?.({ stage: "training" });
        trained = await trainCanonicalModel({
          ...training, baseline, executable, converter, staging, signal,
          dictionary: wrapDictionaryEntries(entries, report.numberSettings)
        });
      }
      const models = trained?.assets ?? inheritedModels ?? baseline;
      let accepted = [];
      let attempt = 0;
      while (approved.size) {
        const evaluationDir = join(staging, "verify-" + ++attempt);
        await mkdir(evaluationDir);
        const check = await assessCoverage({
          executable, converter, baseline: models, normalization: baseline, staging: evaluationDir, masterText,
          numberSettings: report.numberSettings, documents: report.documents, corpus: report.corpus,
          onlyIds: [...approved], signal, progress
        });
        accepted = check.rows.filter((row) => row.reason === "covered" &&
          (!unitsOnly || priorApprovalMatches(active?.manifest.approvals[row.id], row, entries)));
        const confirmed = new Set(accepted.map(({ id }) => id));
        const rejected = [...approved].filter((id) => !confirmed.has(id));
        if (!rejected.length) break;
        for (const id of rejected) approved.delete(id);
        if (approved.size) {
          await removeOwnedDirectory(staging, evaluationDir, /^verify-\d+$/u);
        }
      }
      if (accepted.length < review.approvals.length ||
          review.approvals.some((id) => !accepted.some((row) => row.id === id))) {
        throw new RuleWorkspaceConflict("整批移除會改變推論，請減少核准範圍並重試");
      }

      const words = accepted.flatMap(({ words }) => words).sort();
      const folder = join(staging, "bundle");
      await mkdir(folder);
      for (const [name, entriesForBuild] of [
        ["effective", effectiveEntries(entries, words)], ["compatible", entries],
      ]) {
        progress?.({ stage: name });
        await compileDictionary(converter, models, join(folder, name),
          wrapDictionaryEntries(entriesForBuild, report.numberSettings), signal,
          name === "effective" && words.length > 0, baseline);
      }
      const manifest = {
        schemaVersion: 1, ruleset: report.ruleset, masterHash: report.masterHash,
        scan: report.id, review: review.id, baselineAssets: report.baselineAssets,
        trained: trained ? { fingerprint: trained.fingerprint, shards: trained.shards } :
          (unitsOnly ? active?.manifest.trained ?? null : null),
        excludedWords: words,
        approvals: Object.fromEntries(accepted.map((row) => [row.id, {
          ruleId: row.ruleId, pos: row.originalPos,
          entryFingerprint: idOf(row.words.map((word) => [word, entries[word]])),
        }])),
        dictionaries: {
          effective: await hashFile(join(folder, "effective", "Dict.json")),
          compatible: await hashFile(join(folder, "compatible", "Dict.json"))
        },
        models: {
          effective: await hashAssets(join(folder, "effective")),
          compatible: await hashAssets(join(folder, "compatible"))
        }
      };
      manifest.id = idOf(manifest);
      await writeRecord(join(folder, "manifest.json"), manifest);
      await checkInputs(report);
      signal?.throwIfAborted();
      const dest = join(bundles, manifest.id);
      try {
        await rename(folder, dest);
      } catch (error) {
        if (!["EEXIST", "EPERM", "ENOTEMPTY"].includes(error.code)) throw error;
      }
      await verifyBundle(manifest.id);
      signal?.throwIfAborted();
      return manifest;
    } finally {
      await removeOwnedDirectory(root, staging);
    }
  }

  return {
    async importMaster(text) {
      masterEntries(text);
      return exclusive(async () => {
        await mkdir(dirname(masterPath), { recursive: true });
        await writeFile(masterPath, text, { flag: "wx", flush: true });
        return { imported: true };
      }).catch((error) => {
        if (error.code === "EEXIST") throw new RuleWorkspaceConflict("主詞典已存在，請直接開啟現有主詞典");
        throw error;
      });
    },

    async editingDictionary() {
      const snapshot = await state();
      const masterText = await readMaster();
      const master = masterEntries(masterText);
      const active = await storedBundle(snapshot.active);
      const settings = await readDraft(snapshot);
      return {
        id: snapshot.active, masterHash: digestOf(masterText),
        text: canonical(wrapDictionaryEntries(
          effectiveEntries(master.entries, active?.manifest.excludedWords ?? []),
          settings?.numberSettings ?? (active ? await activeSettings(snapshot) : master.versioned ? master.numberSettings : null)
        ))
      };
    },

    async saveVisible({ text, expectedActive, expectedHash }) {
      const visible = masterEntries(text);
      return exclusive(async () => {
        const snapshot = await state();
        const masterText = await readMaster();
        if (snapshot.active !== expectedActive || digestOf(masterText) !== expectedHash) {
          throw new RuleWorkspaceConflict("主詞典或生效版本已變更，請重新開啟");
        }
        const raw = masterEntries(masterText);
        const active = await storedBundle(snapshot.active);
        const hidden = active?.manifest.excludedWords ?? [];
        if (hidden.some((word) => Object.hasOwn(visible.entries, word))) {
          throw new RuleWorkspaceConflict("已排除詞條須由建置版本恢復");
        }
        const full = Object.fromEntries([
          ...Object.entries(visible.entries),
          ...hidden.filter((word) => Object.hasOwn(raw.entries, word)).map((word) => [word, raw.entries[word]])
        ]);
        const document = wrapDictionaryEntries(full, raw.versioned ? raw.numberSettings : null);
        await writeRecord(masterPath, document);
        await writeRecord(pointerFile, { ...snapshot, currentScan: null, ready: null });
        return { masterHash: await hashFile(masterPath) };
      });
    },

    async rulesDraft() {
      const snapshot = await state();
      return await readDraft(snapshot) ?? { rev: null, numberSettings: await activeSettings(snapshot) };
    },

    async saveRulesDraft({ baseRev, numberSettings }) {
      const settings = readNumberSettings(numberSettings);
      return exclusive(async () => {
        const snapshot = await state();
        const prior = await readDraft(snapshot);
        if ((prior?.rev ?? null) !== baseRev) throw new RuleWorkspaceConflict("數字規則草稿已變更");
        const draft = { rev: idOf(settings), numberSettings: settings };
        if (prior?.rev === draft.rev) return prior;
        await writeRecord(pointerFile, { ...snapshot, draft, currentScan: null, ready: null });
        return draft;
      });
    },

    async unitSettings() {
      const snapshot = await state();
      const settings = await activeSettings(snapshot);
      return { id: snapshot.active, measurementUnits: settings.measurementUnits };
    },

    async saveUnits({ expectedActive, measurementUnits, signal, progress }) {
      return exclusive(async () => {
        const snapshot = await state();
        if (snapshot.active !== expectedActive) throw new RuleWorkspaceConflict("目前版本已變更，請重開單位表");
        const active = await storedBundle(snapshot.active);
        const current = await activeSettings(snapshot);
        const settings = readNumberSettings({ ...current, measurementUnits });
        if (canonical(current.measurementUnits) === canonical(settings.measurementUnits)) return showBundle(active);
        const previous = active?.manifest.excludedWords.length
          ? await loadRecord(join(scans, validId(active.manifest.scan) + ".json")) : null;
        const identity = {
          unitUpdate: true,
          masterHash: digestOf(await readMaster()),
          ruleset: idOf(settings),
          baselineAssets: await hashAssets(baseline),
          documentsHash: previous?.documentsHash ?? idOf([])
        };
        const report = { id: idOf(identity), ...identity, numberSettings: settings,
          documents: previous?.documents ?? [], corpus: previous?.corpus ?? [], rows: [] };
        const review = { scan: report.id, approvals: [], active: snapshot.active };
        review.id = idOf(review);
        const manifest = await buildBundle(snapshot, report, review, {
          signal, progress, unitsOnly: true, inheritedModels: active ? join(active.folder, "compatible") : baseline
        });
        const draft = rebaseDraftUnits(await readDraft(snapshot), current, settings);
        await writeRecord(join(scans, report.id + ".json"), report);
        signal?.throwIfAborted();
        await writeRecord(pointerFile, { ...snapshot, draft, currentScan: null, ready: null, active: manifest.id,
          history: [...new Set([...activeHistory(snapshot), manifest.id])] });
        return { ...showBundle({ manifest }), restoredCount: (active?.manifest.excludedWords.length ?? 0) -
          manifest.excludedWords.length };
      });
    },

    async discardRulesDraft({ baseRev }) {
      return exclusive(async () => {
        const snapshot = await state();
        const draft = await readDraft(snapshot);
        if (!draft || draft.rev !== baseRev) throw new RuleWorkspaceConflict("草稿已變更");
        const numberSettings = await activeSettings(snapshot);
        await writeRecord(pointerFile, { ...snapshot, draft: null, currentScan: null, ready: null });
        return { rev: null, numberSettings };
      });
    },

    async preview({ text, numberSettings, lexicon, signal }) {
      if (typeof text !== "string" || !text.trim() || Buffer.byteLength(text) > 65_536) {
        throw new Error("請輸入有效例句");
      }
      await initialize();
      const snapshot = await state();
      const bundle = await storedBundle(snapshot.active);
      const staging = await mkdtemp(join(root, "scan-"));
      try {
        const args = [];
        const draft = join(staging, "rules.json");
        const settings = readNumberSettings(numberSettings ?? (await this.rulesDraft()).numberSettings);
        await writeRecord(draft, settings);
        args.push("--number-settings", draft);
        if (lexicon) {
          const path = join(staging, "domain.json");
          await writeRecord(path, lexicon);
          args.push("--lexicon", path);
        }
        let original;
        let proposed;
        await analyzeLines(executable, bundle ? join(bundle.folder, "effective") : baseline,
          [text], (row) => { original = row; }, signal);
        await analyzeLines(executable, bundle ? join(bundle.folder, "compatible") : baseline,
          [text], (row) => { proposed = row; }, signal, args);
        return { original, proposed, active: snapshot.active };
      } finally {
        await removeOwnedDirectory(root, staging);
      }
    },

    async recover(expectedJob) {
      const owner = await interruptedLock();
      if (!owner || owner.job !== expectedJob) throw new RuleWorkspaceConflict("工作狀態已變更");
      await unlink(lockPath);
      return { recovered: true };
    },

    async status() {
      const snapshot = await state();
      const active = await storedBundle(snapshot.active);
      const currentScan = snapshot.currentScan !== active?.manifest.scan ? snapshot.currentScan : null;
      const review = currentScan ? await readOptional(join(scans, validId(currentScan) + ".review.json")) : null;
      return { currentScan,
        review: review?.active === snapshot.active ? { id: review.id, approvals: review.approvals.length } : null,
        interrupted: (await interruptedLock())?.job ?? null,
        active: showBundle(active),
        ready: showBundle(await storedBundle(snapshot.ready)), canRetrain: Boolean(training) };
    },

    async scan({ numberSettings, documents, useCorpus = false, signal, progress }) {
      return exclusive(async () => {
        const snapshot = await state();
        const masterText = await readMaster();
        const draft = await readDraft(snapshot);
        const settings = readNumberSettings(numberSettings ?? draft?.numberSettings ?? await activeSettings(snapshot));
        const samples = validateCoverageDocuments(documents);
        const corpus = useCorpus ? await workspaceCorpus() : [];
        const baselineAssets = await hashAssets(baseline);
        const staging = await mkdtemp(join(root, "scan-"));
        try {
          const result = await assessCoverage({
            executable, converter, baseline, staging, masterText, numberSettings: settings,
            documents: samples, corpus, signal, progress
          });
          const identity = {
            masterHash: digestOf(masterText), ruleset: idOf(settings), baselineAssets, documentsHash: idOf(corpus.length ? { samples, corpus } : samples)
          };
          const id = idOf(identity);
          const report = { id, ...identity, numberSettings: settings, documents: samples, corpus, rows: result.rows };
          await checkInputs(report);
          signal?.throwIfAborted();
          await writeRecord(join(scans, id + ".json"), report);
          await writeRecord(pointerFile, { ...snapshot, currentScan: id, ready: null });
          const active = await storedBundle(snapshot.active);
          const hidden = new Set(active?.manifest.excludedWords ?? []);
          return { id, ruleset: report.ruleset, corpus: corpus.map(({ name }) => name), rows: summarizeRows(report, hidden) };
        } finally {
          await removeOwnedDirectory(root, staging);
        }
      });
    },

    async getScan(id) {
      const snapshot = await state();
      const report = await currentReport(id, snapshot);
      const active = await storedBundle(snapshot.active);
      return { id, ruleset: report.ruleset, numberSettings: report.numberSettings,
        corpus: (report.corpus ?? []).map(({ name }) => name),
        rows: summarizeRows(report, new Set(active?.manifest.excludedWords ?? [])) };
    },

    async scanEvidence(id, rowId) {
      const snapshot = await state();
      const report = await currentReport(id, snapshot);
      const active = await storedBundle(snapshot.active);
      const hidden = new Set(active?.manifest.excludedWords ?? []);
      const row = report.rows.find((item) => item.id === rowId);
      if (!row || row.words.some((word) => hidden.has(word))) throw new RuleWorkspaceConflict("詞條已不可供審核");
      const samples = new Map(report.documents.map(({ documentId, text }) =>
        [canonical([documentId, digest(text)]), text]));
      return { counterexample: row.counterexample ?? null,
        examples: row.evidence.slice(0, 8).map(({ documentId, sentence, start, end, text }) => ({
          documentId, start, end, text: text ?? samples.get(canonical([documentId, sentence]))
        })) };
    },

    async review(id, approvals) {
      if (!Array.isArray(approvals) || new Set(approvals).size !== approvals.length) {
        throw new Error("請一次核准有效且不重複的候選");
      }
      return exclusive(async () => {
        const snapshot = await state();
        const report = await currentReport(id, snapshot);
        await checkInputs(report);
        const active = await storedBundle(snapshot.active);
        const hidden = new Set(active?.manifest.excludedWords ?? []);
        const eligible = new Set(summarizeRows(report, hidden)
          .filter(({ reason }) => reason === "covered").map(({ id }) => id));
        if (approvals.some((id) => !eligible.has(id))) {
          throw new RuleWorkspaceConflict("所選詞條已不符合排除條件");
        }
        const review = { scan: id, approvals: [...approvals].sort(), active: snapshot.active };
        review.id = idOf(review);
        await writeRecord(join(scans, id + ".review.json"), review);
        await writeRecord(pointerFile, { ...snapshot, ready: null });
        return { id: review.id, approvals: review.approvals.length };
      });
    },

    async build(id, { reviewId, signal, progress, retrain = false } = {}) {
      return exclusive(async () => {
        const snapshot = await state();
        const report = await currentReport(id, snapshot);
        const review = await readOptional(join(scans, id + ".review.json"));
        if (!review || review.id !== reviewId || review.active !== snapshot.active) {
          throw new RuleWorkspaceConflict("審核版本已變更，請重新確認");
        }
        const manifest = await buildBundle(snapshot, report, review, { signal, progress, retrain });
        await writeRecord(pointerFile, { ...snapshot, ready: manifest.id });
        return showBundle({ manifest });
      });
    },

    async activate(id, expectedActive) {
      return exclusive(async () => {
        const snapshot = await state();
        if (snapshot.ready !== id || snapshot.active !== expectedActive) {
          throw new RuleWorkspaceConflict("待啟用版本已變更");
        }
        const bundle = await verifyBundle(id);
        const report = await currentReport(bundle.manifest.scan, snapshot);
        await checkInputs(report);
        await writeRecord(pointerFile, { ...snapshot, active: id, ready: null,
          history: [...new Set([...activeHistory(snapshot), id])] });
        return showBundle(bundle);
      });
    },

    async rollback(id, expectedActive) {
      return exclusive(async () => {
        const snapshot = await state();
        if (snapshot.active !== expectedActive) throw new RuleWorkspaceConflict("目前版本已變更");
        if (!activeHistory(snapshot).includes(id)) throw new RuleWorkspaceConflict("只能回到曾經啟用的版本");
        const bundle = await verifyBundle(id);
        const prior = await readDraft(snapshot);
        const current = await activeSettings(snapshot);
        const target = await activeSettings({ active: id });
        const draft = prior?.rev === idOf(current) ? null : rebaseDraftUnits(prior, current, target);
        await writeRecord(pointerFile, { ...snapshot, draft, active: id, ready: null, currentScan: null });
        return showBundle(bundle);
      });
    },

    async versions() {
      await initialize();
      const snapshot = await state();
      return {
        active: snapshot.active,
        versions: await Promise.all((await readdir(bundles)).filter((id) => idPattern.test(id))
          .map(async (id) => ({ ...showBundle(await storedBundle(id)), everActive: activeHistory(snapshot).includes(id) })))
      };
    },

    async frequencyContext() {
      const snapshot = await state();
      if (!snapshot.active) return null;
      const bundle = await verifyBundle(snapshot.active);
      const report = await loadRecord(join(scans, validId(bundle.manifest.scan) + ".json"));
      return {
        id: snapshot.active, excludedWords: bundle.manifest.excludedWords,
        numberSettings: report.numberSettings, assets: join(bundle.folder, "compatible")
      };
    },

    async withFrequencySnapshot(expectedActive, update) {
      return exclusive(async () => {
        if ((await state()).active !== expectedActive) {
          throw new RuleWorkspaceConflict("詞頻統計期間生效版本已變更，請重新計算");
        }
        return update();
      });
    },

    async visibleDictionary(expectedActive) {
      const snapshot = await state();
      if (expectedActive !== undefined && expectedActive !== snapshot.active) {
        throw new RuleWorkspaceConflict("現用詞典版本已變更，請重新載入");
      }
      const bundle = await storedBundle(snapshot.active);
      if (!bundle) return { id: null, text: await readMaster() };
      const path = join(bundle.folder, "effective", "Dict.json");
      const bytes = await readFile(path);
      if (digest(bytes) !== bundle.manifest.dictionaries.effective) {
        throw new Error("有效詞典雜湊不一致");
      }
      return { id: snapshot.active, text: bytes.toString("utf8") };
    }
  };
}