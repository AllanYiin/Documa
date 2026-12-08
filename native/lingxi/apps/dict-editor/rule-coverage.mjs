import { createReadStream } from "node:fs";
import { createInterface } from "node:readline";
import { join } from "node:path";
import { mainDictionaryDocument, readNumberSettings, wrapDictionaryEntries } from "./number-merge.js";
import {
  analyzeLines, canonical, compileDictionary, digest, readNormalization, textNormalizer
} from "./rule-build-runtime.mjs";

export const coverageThreshold = Object.freeze({ sentences: 3, documents: 2 });
const isConfigured = (candidate) => candidate.scope === "main";
const isNumeric = (token) => token.ruleKind === "pattern" || token.ruleKind === "measurement";
const sameTokens = (left, right) => left.length === right.length && left.every((token, index) => {
  const other = right[index];
  return token.w === other.w && token.t === other.t && token.s === other.s && token.e === other.e;
});
const spansWord = (token, word) => token.s === 0 && token.e === Buffer.byteLength(word);
const memberHasMetadata = (entry) => entry.slice(2).some((field) =>
  field != null && field !== "" && field !== "None"
);
const resultMatchesSpan = (item, start, end) => item.byteStart === start && item.byteEnd === end;

export function masterEntries(masterText) {
  const { entries, numberSettings } = mainDictionaryDocument(JSON.parse(masterText.replace(/^\uFEFF/u, "")));
  if (Object.values(entries).some((entry) =>
    !Array.isArray(entry) || typeof entry[0] !== "string" || !Number.isFinite(entry[1])
  )) throw new Error("母字典含有無效詞條，請在分析前修正");
  return { entries, versioned: numberSettings !== null, numberSettings: readNumberSettings(numberSettings ?? undefined) };
}

export function validateCoverageDocuments(documents) {
  if (!Array.isArray(documents) || documents.length > 50_000) {
    throw new Error("覆蓋驗證例句須為陣列，且至多 50,000 筆");
  }
  if (documents.some(({ documentId, text } = {}) => (
    typeof documentId !== "string" || !documentId.trim() || documentId.length > 240 ||
    typeof text !== "string" || !text.trim() || Buffer.byteLength(text) > 65_536
  ))) throw new Error("每個例句須含來源文件識別與有效文字");
  return documents.map(({ documentId, text }) => ({ documentId, text }));
}

function groupEntries(entries, normalize, settings) {
  const exceptions = new Set([
    ...settings.mergeExclusions,
    ...settings.segmentationExclusions.map((entry) => entry.word)
  ].map(normalize));
  const byKey = new Map();
  for (const [word, entry] of Object.entries(entries)) {
    const key = normalize(word);
    if (!byKey.has(key)) byKey.set(key, { key, id: digest(key), words: [], pos: entry[0] });
    const group = byKey.get(key);
    group.words.push(word);
    if (exceptions.has(key)) group.reason = "protected";
    else if (!group.reason && memberHasMetadata(entry)) group.reason = "metadata";
    else if (!group.reason && group.pos !== entry[0]) group.reason = "aliasConflict";
  }
  return [...byKey.values()].sort((left, right) => left.id.localeCompare(right.id, "en"));
}

function coverageStart(group, result) {
  const word = group.words[0];
  const candidates = result.candidates.filter((item) =>
    isConfigured(item) && resultMatchesSpan(item, 0, Buffer.byteLength(word))
  );
  if (!candidates.length) return false;
  const token = result.tokens.find((item) => spansWord(item, word));
  const winner = candidates.find((candidate) => candidate.decision === "selected");
  group.ruleId = winner?.ruleId ?? null;
  group.definition = winner?.definition ?? candidates[0].definition;
  group.ruleKind = winner?.ruleKind ?? candidates[0].ruleKind;
  group.outputPos = token?.t ?? null;
  if (!group.reason) {
    if (candidates.some((item) => item.reasonCode === "posConflict")) group.reason = "posConflict";
    else if (!winner || !token || !isNumeric(token)) group.reason = "noWinner";
    else if (token.t !== group.pos) group.reason = "posConflict";
  }
  group.before = result.tokens;
  return true;
}

function occurrences(text, word) {
  const spans = [];
  for (let at = text.indexOf(word); at >= 0; at = text.indexOf(word, at + Math.max(1, word.length))) {
    const start = Buffer.byteLength(text.slice(0, at));
    spans.push([start, start + Buffer.byteLength(word)]);
  }
  return spans;
}

export function effectiveEntries(entries, approvedWords) {
  const hidden = new Set(approvedWords);
  return Object.fromEntries(Object.entries(entries).filter(([word]) => !hidden.has(word)));
}

async function* coverageBatches(samples, corpus, matcher, signal, progress) {
  const batchSize = 8192;
  for (let index = 0; index < samples.length; index += batchSize) {
    yield samples.slice(index, index + batchSize);
  }
  for (const { path, name } of corpus) {
    const stream = createReadStream(path, { encoding: "utf8", signal });
    const lines = createInterface({ input: stream, crlfDelay: Infinity });
    let batch = [];
    let processed = 0;
    try {
      for await (const line of lines) {
        signal?.throwIfAborted();
        const text = (name.endsWith("-ckip.txt") ? line.replaceAll("|", "") : line).trim();
        if (!text) continue;
        if (matcher.test(text)) batch.push({ documentId: name, text, fromCorpus: true });
        if (++processed % batchSize === 0) progress({ stage: "corpus", source: name, processed });
        if (batch.length === batchSize) {
          yield batch;
          batch = [];
        }
      }
      if (batch.length) yield batch;
      progress({ stage: "corpus", source: name, processed });
    } finally {
      lines.close();
      stream.destroy();
    }
  }
}

export async function assessCoverage({
  executable, converter, baseline, normalization = baseline, staging, masterText, numberSettings, documents, corpus = [],
  onlyIds, signal, progress = () => {}
}) {
  const source = masterEntries(masterText);
  const settings = readNumberSettings(numberSettings ?? source.numberSettings);
  const samples = validateCoverageDocuments(documents);
  const variants = await readNormalization(converter, normalization, signal);
  const normalize = textNormalizer(variants);
  const before = await compileDictionary(converter, baseline, join(staging, "baseline"),
    wrapDictionaryEntries(source.entries, settings), signal, false, normalization);
  const limit = onlyIds ? new Set(onlyIds) : null;
  const groups = groupEntries(source.entries, normalize, settings).filter((group) => !limit || limit.has(group.id));
  const candidates = [];
  progress({ stage: "standalone", processed: 0, total: groups.length });
  await analyzeLines(executable, before, groups.map(({ words }) => words[0]), (row, index) => {
    const group = groups[index];
    if (coverageStart(group, row)) candidates.push(group);
    if ((index + 1) % 250 === 0 || index + 1 === groups.length) {
      progress({ stage: "standalone", processed: index + 1, total: groups.length });
    }
  }, signal);

  const eligible = candidates.filter((candidate) => !candidate.reason);
  let trial = before;
  if (eligible.length) {
    trial = await compileDictionary(converter, baseline, join(staging, "trial"),
      wrapDictionaryEntries(effectiveEntries(source.entries, eligible.flatMap(({ words }) => words)), settings),
      signal, false, normalization);
    const aliases = eligible.flatMap((group) => group.words.map((word) => ({ group, word })));
    const checks = [];
    await analyzeLines(executable, before, aliases.map(({ word }) => word), (row) => checks.push(row), signal);
    await analyzeLines(executable, trial, aliases.map(({ word }) => word), (row, index) => {
      const { group, word } = aliases[index];
      const winner = row.tokens.find((token) => spansWord(token, word));
      if (!winner || winner.ruleId !== group.ruleId || winner.t !== group.pos ||
          !sameTokens(checks[index].tokens, row.tokens)) group.reason = "standaloneChanged";
    }, signal);
  }

  for (const group of eligible) {
    group.sentences = new Set();
    group.documents = new Set();
    group.evidence = new Map();
  }
  let unrelatedChange = false;
  if (eligible.length) {
    progress({ stage: "context", processed: 0 });
    // Removing a dictionary edge can only affect text that contains its normalized surface.
    const rawVariants = new Map();
    for (const [surface, canonical] of Object.entries(variants)) {
      if (!rawVariants.has(canonical)) rawVariants.set(canonical, []);
      rawVariants.get(canonical).push(surface);
    }
    const escape = (text) => text.replace(/[\\^$.*+?()[\]{}|]/gu, "\\$&");
    const alternatives = eligible.map(({ key }) => Array.from(key, (char) => {
      const spellings = rawVariants.get(char);
      return spellings ? "(?:" + [char, ...spellings].map(escape).join("|") + ")" : escape(char);
    }).join(""));
    const matcher = new RegExp(alternatives.join("|"), "iu");
    let processed = 0;
    for await (const matching of coverageBatches(samples, corpus, matcher, signal, progress)) {
      const baselineSamples = [];
      await analyzeLines(executable, before, matching.map(({ text }) => text), (row) => baselineSamples.push(row), signal);
      await analyzeLines(executable, trial, matching.map(({ text }) => text), (row, index) => {
        const sample = matching[index];
        const normalized = normalize(sample.text);
        const original = baselineSamples[index].tokens;
        const drift = !sameTokens(original, row.tokens);
        const recordConflict = (group, reason) => {
          group.reason ??= reason;
          if (!group.counterexample) {
            const describe = (tokens) => tokens.map(({ w, t }) => w + "（" + t + "）").join(" / ");
            group.counterexample = { documentId: sample.documentId, text: sample.text,
              before: describe(original), after: describe(row.tokens) };
          }
        };
        let sentence;
        let affected = false;
        for (const group of eligible) {
          const spans = occurrences(normalized, group.key);
          if (!spans.length) continue;
          affected = true;
          if (group.reason === "standaloneChanged") continue;
          if (drift) {
            recordConflict(group, "contextChanged");
            continue;
          }
          for (const [start, end] of spans) {
            const token = row.tokens.find((item) => item.s === start && item.e === end);
            if (!token) continue; // A longer token stayed unchanged; not coverage evidence.
            if (row.candidates.some((item) => resultMatchesSpan(item, start, end) && item.reasonCode === "posConflict")) {
              recordConflict(group, "posConflict");
              break;
            }
            if (token.ruleId !== group.ruleId || token.t !== group.pos) {
              recordConflict(group, "contextNotCovered");
              break;
            }
            sentence ??= digest(sample.text);
            group.sentences.add(sentence);
            group.documents.add(sample.documentId);
            if (group.evidence.size < 8) {
              group.evidence.set(canonical([sample.documentId, sentence]), {
                documentId: sample.documentId, sentence, start, end,
                ...(sample.fromCorpus ? { text: sample.text } : {})
              });
            }
          }
        }
        if (drift && !affected) unrelatedChange = true;
        if (++processed % 250 === 0) progress({ stage: "context", processed });
      }, signal);
    }
  }
  if (unrelatedChange) {
    for (const group of eligible) group.reason ??= "neighborChanged";
  }

  const rows = candidates.map((group) => {
    const sentenceCount = group.sentences?.size ?? 0;
    const documentCount = group.documents?.size ?? 0;
    const reason = group.reason ?? (
      sentenceCount < coverageThreshold.sentences || documentCount < coverageThreshold.documents
        ? "insufficientEvidence" : "covered"
    );
    return {
      id: group.id, words: group.words, originalPos: group.pos, outputPos: group.outputPos,
      ruleId: group.ruleId, ruleKind: group.ruleKind, definition: group.definition, reason,
      sentenceCount, documentCount, evidence: Array.from(group.evidence?.values() ?? []),
      ...(group.counterexample ? { counterexample: group.counterexample } : {})
    };
  });
  return { rows, settings, before };
}