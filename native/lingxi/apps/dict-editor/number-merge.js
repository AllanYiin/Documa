const slot = "[@number]";
const settingsKeys = new Set(["numberFormat", "numberPatterns", "mergeExclusions", "segmentationExclusions", "measurementUnits"]);
export const numberPatternPosLabels = Object.freeze({
  Neu: "數量詞（Neu）",
  Nd: "時間詞（Nd）",
  Nc: "地方詞（Nc）"
});
export const measurementCategories = Object.freeze({
  weight: "重量",
  length: "長度",
  volume: "體積",
  currency: "貨幣",
  science: "科學",
  count: "計數"
});
export const measurementUnitKey = (unit) => unit.replace(/[A-Z]/g, (ch) => ch.toLowerCase());

export function canonicalNumberPattern(input) {
  const source = input.trim();
  const pattern = source.includes(slot)
    ? source
    : source.replaceAll(source.includes("@number") ? "@number" : "@num", slot);
  const [prefix, suffix, ...extra] = pattern.split(slot);
  if (suffix === undefined || extra.length || !(prefix.trim() || suffix.trim())
      || /[@\[\]\p{Cc}]/u.test(prefix + suffix) || new TextEncoder().encode(pattern).length > 255) {
    throw new TypeError("樣板須有一個 @number 標籤和固定文字，例如 @num個");
  }
  return pattern;
}

export function readNumberSettings(value = {}) {
  if (!value || typeof value !== "object" || Array.isArray(value)
      || Object.keys(value).some((key) => !settingsKeys.has(key))) {
    throw new TypeError("數字樣板設定格式錯誤");
  }
  const {
    numberFormat = "dotDecimal", numberPatterns = [], mergeExclusions = [],
    segmentationExclusions = [], measurementUnits = []
  } = value;
  if (!["dotDecimal", "integerOnly", "commaDecimal"].includes(numberFormat) ||
      ![numberPatterns, mergeExclusions, segmentationExclusions, measurementUnits].every(Array.isArray)) {
    throw new TypeError("數字格式或排除清單不合法");
  }
  const seenPatterns = new Set();
  const patterns = numberPatterns.map((entry) => {
    const { pattern, pos = "Neu", enabled = true } = entry ?? {};
    if (typeof pattern !== "string" || canonicalNumberPattern(pattern) !== pattern ||
        seenPatterns.has(pattern) || !Object.hasOwn(numberPatternPosLabels, pos) || typeof enabled !== "boolean" ||
        Object.keys(entry).some((key) => !["pattern", "pos", "enabled"].includes(key))) {
      throw new TypeError("樣板須使用唯一的正式格式和受支援的詞性");
    }
    seenPatterns.add(pattern);
    return { pattern, pos, enabled };
  });
  const seenExclusions = new Set();
  const exclusions = segmentationExclusions.map((entry) => {
    const { word, pattern = null, protectWhole = false } = entry ?? {};
    const key = JSON.stringify([word, pattern]);
    if (typeof word !== "string" || !word.trim() || /[\r\n]/.test(word) || seenExclusions.has(key) ||
        (pattern !== null && (typeof pattern !== "string" || canonicalNumberPattern(pattern) !== pattern)) ||
        typeof protectWhole !== "boolean" ||
        Object.keys(entry).some((field) => !["word", "pattern", "protectWhole"].includes(field))) {
      throw new TypeError("推論排除須為唯一的非空完整詞");
    }
    seenExclusions.add(key);
    return { word, pattern, protectWhole };
  });
  if (mergeExclusions.some((word) => typeof word !== "string" || !word.trim())) {
    throw new TypeError("排除整併的詞條不可為空");
  }
  const seenUnits = new Set();
  const units = measurementUnits.map((entry) => {
    const { unit, category } = entry ?? {};
    const key = typeof unit === "string" ? measurementUnitKey(unit) : "";
    const compact = /^[\p{Alphabetic}²³]+$/u.test(key) && /\p{Alphabetic}/u.test(key);
    const abbreviation = /^[a-z]+\.?(?: [a-z]+\.?)*$/u.test(key);
    const cubicSymbol = /^[a-z]+\^?3$/u.test(key);
    if ([...key].length > 24 || !(compact || abbreviation || cubicSymbol) ||
        seenUnits.has(key) || !Object.hasOwn(measurementCategories, category) ||
        Object.keys(entry).some((field) => !["unit", "category"].includes(field))) {
      throw new TypeError(`單位名稱須唯一，並使用 1 至 24 個字元的單位名稱或符號：${unit ?? ""}`);
    }
    seenUnits.add(key);
    return { unit, category };
  });
  return {
    numberFormat, numberPatterns: patterns,
    mergeExclusions: [...new Set(mergeExclusions)], segmentationExclusions: exclusions,
    ...(units.length ? { measurementUnits: units } : {})
  };
}

export function saveNumberRule(settings, input, original = null) {
  const next = readNumberSettings(settings);
  const pattern = canonicalNumberPattern(input.pattern);
  const index = next.numberPatterns.findIndex((entry) => entry.pattern === original);
  if (original !== null && index === -1) throw new Error("找不到要編輯的規則。");
  if (next.numberPatterns.some((entry, position) => position !== index && entry.pattern === pattern)) {
    throw new Error("這個數字樣板已存在。");
  }
  const rule = { pattern, pos: input.pos, enabled: input.enabled };
  if (index === -1) {
    next.numberPatterns.push(rule);
  } else {
    next.numberPatterns[index] = rule;
    if (original !== pattern) {
      const renamed = new Map();
      next.segmentationExclusions = next.segmentationExclusions.filter((exclusion) => {
        if (exclusion.pattern !== original && exclusion.pattern !== pattern) return true;
        exclusion.pattern = pattern;
        const previous = renamed.get(exclusion.word);
        if (previous) {
          previous.protectWhole ||= exclusion.protectWhole;
          return false;
        }
        renamed.set(exclusion.word, exclusion);
        return true;
      });
    }
  }
  return readNumberSettings(next);
}

export function removeNumberRule(settings, pattern) {
  const next = readNumberSettings(settings);
  next.numberPatterns = next.numberPatterns.filter((entry) => entry.pattern !== pattern);
  next.segmentationExclusions = next.segmentationExclusions.filter((entry) => entry.pattern !== pattern);
  return next;
}

export function mainDictionaryDocument(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new TypeError("詞典根節點必須是 JSON object");
  }
  if (Object.hasOwn(value, "schemaVersion") && !Array.isArray(value.schemaVersion)) {
    if (value.schemaVersion !== 2 || !value.entries || typeof value.entries !== "object" ||
        Array.isArray(value.entries) || !Object.hasOwn(value, "numberSettings") ||
        Object.keys(value).some((key) => !["schemaVersion", "entries", "numberSettings"].includes(key))) {
      throw new TypeError("主詞典版本或欄位不合法");
    }
    return { entries: value.entries, numberSettings: readNumberSettings(value.numberSettings) };
  }
  return { entries: value, numberSettings: null };
}

export function wrapDictionaryEntries(entries, numberSettings) {
  return numberSettings
    ? { schemaVersion: 2, entries, numberSettings: readNumberSettings(numberSettings) }
    : entries;
}

function protectedMergeWords(settings) {
  return new Set([
    ...settings.mergeExclusions,
    ...settings.segmentationExclusions.filter(({ protectWhole }) => protectWhole).map(({ word }) => word)
  ]);
}

export function previewNumberMerge(rows, settings, pattern, pos, matchedIndices) {
  const excluded = protectedMergeWords(settings);
  const existing = settings.numberPatterns.find((entry) => entry.pattern === pattern);
  const candidates = matchedIndices.map((index) => {
    const row = rows[index];
    const oldPos = row.tag ?? row.pos;
    const metadata = Boolean(row.affect || row.rawValue?.length > 4 ||
      (row.entity && row.entity !== "None") || (row.emotion && row.emotion !== "None"));
    const reason = excluded.has(row.word) ? "excluded"
      : metadata ? "metadata"
      : oldPos !== pos ? "pos"
      : "eligible";
    return { index, row, reason };
  });
  return { rows, pattern, pos, candidates, conflict: Boolean(existing && existing.pos !== pos) };
}

export function applyNumberMerge(preview, rows, settings, selected, replacePos) {
  if (preview.rows !== rows) throw new Error("詞典已變更，請重新預覽");
  if (preview.conflict && !replacePos) throw new Error("請確認是否更換既有樣板的詞性");
  const excluded = protectedMergeWords(settings);
  const allowed = new Set(preview.candidates.filter(({ reason, row }) =>
    reason !== "excluded" && !excluded.has(row.word)).map(({ index }) => index));
  if ([...selected].some((index) => !allowed.has(index))) {
    throw new Error("選取項目已變更或受到保護，請重新預覽");
  }
  const entry = { pattern: preview.pattern, pos: preview.pos, enabled: true };
  const existing = settings.numberPatterns.findIndex(({ pattern }) => pattern === preview.pattern);
  const numberPatterns = settings.numberPatterns.slice();
  if (existing < 0) numberPatterns.push(entry);
  else numberPatterns[existing] = entry;
  return {
    rows: rows.filter((_, index) => !selected.has(index)),
    settings: { ...settings, numberPatterns },
    removed: preview.candidates.filter(({ index }) => selected.has(index)).map(({ row }) => row)
  };
}
