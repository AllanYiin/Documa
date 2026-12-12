import assert from "node:assert/strict";
import { test } from "node:test";
import { parseDictionaryText, serializeDictionaryRows, parseCustomLexiconText, serializeCustomLexicon } from "../core.js";
import {
  applyNumberMerge, canonicalNumberPattern, previewNumberMerge, readNumberSettings,
  removeNumberRule, saveNumberRule
} from "../number-merge.js";
import { parseFrequencyDictionary } from "../batch/frequency-core.mjs";
import { measurementUnitCatalog } from "../measurement-unit-catalog.js";

test("numeric merge removes only reviewed concrete words and preserves metadata and exclusions", () => {
  const input = {
    "一個": ["Neu", 120],
    "三個": ["Neu", 10],
    "壹佰個": ["Neu", 11, null, null, { note: "keep" }],
    "百個": ["Na", 19],
    "一切": ["Neqa", 54]
  };
  const { rows } = parseDictionaryText(JSON.stringify(input));
  const pattern = canonicalNumberPattern("@num個");
  const settings = readNumberSettings({
    mergeExclusions: ["三個", "一切"],
    segmentationExclusions: [{ word: "一個", pattern: "[@number]個", protectWhole: false }]
  });
  const preview = previewNumberMerge(rows, settings, pattern, "Neu", [0, 1, 2, 3]);
  assert.deepEqual(preview.candidates.map(({ reason }) => reason), ["eligible", "excluded", "metadata", "pos"]);
  assert.throws(() => applyNumberMerge(preview, rows.slice(), settings, new Set([0]), false), /重新預覽/);
  assert.throws(() => applyNumberMerge(preview, rows, settings, new Set([1]), false), /受到保護/);
  const changedProtection = readNumberSettings({
    ...settings, segmentationExclusions: [{ word: "一個", pattern, protectWhole: true }]
  });
  assert.throws(() => applyNumberMerge(preview, rows, changedProtection, new Set([0]), false), /受到保護/);
  const applied = applyNumberMerge(preview, rows, settings, new Set([0]), false);
  assert.deepEqual(applied.removed.map(({ word }) => word), ["一個"]);
  const revision = serializeDictionaryRows(applied.rows, applied.settings);
  const loaded = parseDictionaryText(revision);
  assert.deepEqual(loaded.numberSettings.numberPatterns, [{ pattern, pos: "Neu", enabled: true }]);
  assert.deepEqual(JSON.parse(revision).entries["壹佰個"], input["壹佰個"]);
  assert.deepEqual(JSON.parse(revision).entries["一切"], input["一切"]);
  assert.deepEqual(parseFrequencyDictionary(revision).numberSettings, loaded.numberSettings);
  assert.equal(Object.hasOwn(parseFrequencyDictionary(revision).entries, pattern), false);
});

test("structured custom lexicon round-trips disabled patterns and independent exclusions", () => {
  const source = {
    schemaVersion: 2, id: "quantity", domain: "count", enabled: true, priority: 0,
    entries: [{ word: "百年好合", pos: "VH" }],
    numberSettings: {
      numberPatterns: [{ pattern: "[@number]年", pos: "Nd", enabled: false }],
      mergeExclusions: ["一切"],
      segmentationExclusions: [{ word: "百年好合", pattern: "[@number]年", protectWhole: true }]
    }
  };
  const parsed = parseCustomLexiconText(JSON.stringify(source));
  assert.deepEqual(JSON.parse(serializeCustomLexicon(parsed)), parsed);
  assert.throws(() => parseCustomLexiconText(JSON.stringify({ ...source, schemaVersion: 1 })), /版本 2/);
});

test("an exact exception keeps a word even if the active numeric pattern matches it", () => {
  const { rows } = parseDictionaryText('{"一切":["Neqa",40],"三切":["Neu",12]}');
  const settings = readNumberSettings({ mergeExclusions: ["一切"] });
  const preview = previewNumberMerge(rows, settings, "[@number]切", "Neu", [0, 1]);
  const revised = applyNumberMerge(preview, rows, settings, new Set([1]), false);
  assert.deepEqual(revised.rows.map(({ word, tag }) => [word, tag]), [["一切", "Neqa"]]);
});

test("a rank pattern can be saved beside a count pattern with no matching words", () => {
  const rows = [{ id: 1, word: "3名", tag: "Neu" }];
  const settings = readNumberSettings({ numberPatterns: [{ pattern: "[@number]名" }] });
  const pattern = canonicalNumberPattern("第@num名");
  const preview = previewNumberMerge(rows, settings, pattern, "Neu", []);
  const result = applyNumberMerge(preview, rows, settings, new Set(), false);
  assert.deepEqual(result.rows, rows);
  assert.deepEqual(result.removed, []);
  assert.deepEqual(result.settings.numberPatterns.map((item) => item.pattern), ["[@number]名", "第[@number]名"]);
});

test("measurement units round-trip without adding manual patterns", () => {
  const measurementUnits = [
    { unit: "克拉", category: "weight" },
    { unit: "公分", category: "length" },
    { unit: "品脫", category: "volume" },
    { unit: "mL", category: "volume" },
    { unit: "fl oz", category: "volume" },
    { unit: "fl. oz.", category: "volume" },
    { unit: "美元", category: "currency" },
    { unit: "焦耳", category: "science" },
    { unit: "莫爾", category: "science" },
    { unit: "匹馬", category: "count" },
    { unit: "匹布", category: "count" }
  ];
  const settings = readNumberSettings({ measurementUnits });
  const dictionary = parseDictionaryText(serializeDictionaryRows([], settings));
  assert.deepEqual(dictionary.numberSettings.measurementUnits, measurementUnits);
  assert.deepEqual(dictionary.numberSettings.numberPatterns, []);
  assert.throws(() => readNumberSettings({ measurementUnits: [
    { unit: "kg", category: "weight" }, { unit: "KG", category: "weight" }
  ] }), /單位名稱須唯一/);
  assert.throws(() => readNumberSettings({ measurementUnits: [
    { unit: "fl.. oz", category: "volume" }
  ] }), /單位名稱須唯一/);
});

test("all catalog spellings are valid and potentially ambiguous aliases are optional", () => {
  const units = Object.entries(measurementUnitCatalog).flatMap(([category, { recommended, optional }]) =>
    [...recommended, ...optional].map((unit) => ({ unit, category })));
  const settings = readNumberSettings({ measurementUnits: units });
  assert.deepEqual(settings.measurementUnits, units);
  for (const [category, unit] of [["weight", "oz"], ["length", "in"], ["volume", "gal"], ["currency", "分"], ["science", "J"]]) {
    assert.ok(measurementUnitCatalog[category].optional.includes(unit));
    assert.ok(!measurementUnitCatalog[category].recommended.includes(unit));
  }
});

test("renaming a number rule preserves its exclusions and leaves other settings intact", () => {
  const original = readNumberSettings({
    numberPatterns: [{ pattern: "[@number]里" }, { pattern: "第[@number]季", pos: "Nd" }],
    mergeExclusions: ["一里"],
    segmentationExclusions: [
      { word: "一里", pattern: "[@number]里" },
      { word: "一里", pattern: "[@number]公里", protectWhole: true },
      { word: "原樣", pattern: null }
    ],
    measurementUnits: [{ unit: "kg", category: "weight" }]
  });
  const next = saveNumberRule(original, { pattern: "@num公里", pos: "Neu", enabled: false }, "[@number]里");
  assert.deepEqual(next.numberPatterns, [
    { pattern: "[@number]公里", pos: "Neu", enabled: false },
    { pattern: "第[@number]季", pos: "Nd", enabled: true }
  ]);
  assert.deepEqual(next.segmentationExclusions, [
    { word: "一里", pattern: "[@number]公里", protectWhole: true },
    { word: "原樣", pattern: null, protectWhole: false }
  ]);
  assert.deepEqual(next.mergeExclusions, original.mergeExclusions);
  assert.deepEqual(next.measurementUnits, original.measurementUnits);
  assert.equal(original.numberPatterns[0].pattern, "[@number]里");
  assert.throws(() => saveNumberRule(next, {
    pattern: "第@num季", pos: "Nd", enabled: true
  }, "[@number]公里"), /已存在/);

  const removed = removeNumberRule(next, "[@number]公里");
  assert.deepEqual(removed.numberPatterns, [next.numberPatterns[1]]);
  assert.deepEqual(removed.segmentationExclusions, [next.segmentationExclusions[1]]);
});

test("matching floor terms with the Nc tag can be merged and keep the Nc rule on reload", () => {
  const { rows } = parseDictionaryText(JSON.stringify({
    "一樓": ["Nc", 10202], "10樓": ["Nc", 10], "七樓": ["Nc", 368],
    "八樓": ["Nd", 10], "地下室": ["Nc", 100]
  }));
  const pattern = canonicalNumberPattern("@num樓");
  const settings = saveNumberRule(readNumberSettings(), { pattern, pos: "Nc", enabled: true });
  const preview = previewNumberMerge(rows, settings, pattern, "Nc", [0, 1, 2, 3]);
  assert.deepEqual(preview.candidates.map(({ reason }) => reason), ["eligible", "eligible", "eligible", "pos"]);
  const selected = new Set(preview.candidates.filter(({ reason }) => reason === "eligible").map(({ index }) => index));
  const merged = applyNumberMerge(preview, rows, settings, selected, false);
  assert.deepEqual(merged.rows.map(({ word }) => word), ["八樓", "地下室"]);
  const reloaded = parseDictionaryText(serializeDictionaryRows(merged.rows, merged.settings));
  assert.deepEqual(reloaded.numberSettings.numberPatterns, [{ pattern, pos: "Nc", enabled: true }]);
});
