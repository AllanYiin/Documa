let matcher;

self.onmessage = async ({ data: { pattern, words, numberFormat } }) => {
  try {
    matcher ??= import("./wasm/lingxi_wasm.js").then(async (module) => {
      await module.default();
      return module;
    });
    const module = await matcher;
    const match = numberFormat === "integerOnly" ? module.matchingIntegerWords : module.matchingNumberWords;
    if (typeof match !== "function") {
      throw new TypeError("匹配器版本過舊，請執行 npm run build:wasm。");
    }
    const matches = [];
    const batchSize = 2048;
    for (let offset = 0; offset < words.length; offset += batchSize) {
      const batch = words.slice(offset, offset + batchSize);
      for (const index of match(pattern, batch, numberFormat === "commaDecimal")) {
        matches.push(offset + index);
      }
      self.postMessage({ progress: Math.min(offset + batch.length, words.length) });
    }
    self.postMessage({ matches });
  } catch (error) {
    const hint = error instanceof TypeError
      ? "若匹配器已建置，請執行 npm run stage:wasm 後重試。首次使用請執行 npm run build:wasm。"
      : "";
    self.postMessage({ error: `無法掃描詞典。${error.message}${hint ? `。${hint}` : ""}` });
  }
};
