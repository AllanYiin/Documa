import {
  canonicalNumberPattern, numberPatternPosLabels,
  readNumberSettings, removeNumberRule, saveNumberRule
} from "./number-merge.js";

const steps = ["rules", "preview", "review", "build"];
const reasons = {
  covered: "完整覆蓋", metadata: "含專名、情感或附註", protected: "已設例外",
  aliasConflict: "同形詞的詞性不同", posConflict: "詞性不同", noWinner: "規則未勝出",
  standaloneChanged: "單獨詞形的結果不同", contextChanged: "整句推論結果改變",
  contextNotCovered: "部分例句仍需要詞條", neighborChanged: "其他例句的結果改變",
  insufficientEvidence: "句子或來源不足"
};
const stageNames = {
  standalone: "掃描詞條", context: "核對整句結果", training: "訓練模型",
  effective: "編譯有效詞典", compatible: "建立相容版", corpus: "讀取全量語料"
};
const display = (value) => value?.replace("[@number]", "@num") ?? "";
const short = (id) => id?.slice(0, 10) ?? "原始版本";
const el = (id) => document.getElementById(id);
const node = (tag, content, className) => {
  const result = document.createElement(tag);
  if (content !== undefined) result.textContent = content;
  if (className) result.className = className;
  return result;
};
const button = (label, action) => {
  const result = node("button", label, "button button--text");
  result.type = "button";
  result.addEventListener("click", action);
  return result;
};

export async function callRuleWorkspace(action, data) {
  if (window.lingxiStudio?.workbench) return window.lingxiStudio.workbench(action, data);
  const response = await fetch("/api/rule-workspace", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, data })
  });
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error);
  return payload;
}

export function connectRuleWorkbench({ context, setSource, open, saveCustom, onVersionChange, ask, download, openFlow, canActivate }) {
  let draft = null;
  let status = {};
  let scope = "dictionary";
  let step = "rules";
  let formEntry = null;
  let scan = null;
  let review = null;
  let ready = null;
  let job = null;
  let busy = false;
  let imported = [];
  let selected = new Set();
  let versionList = [];
  let sourceIdentity;
  let topMode;

  const settings = () => readNumberSettings(scope === "custom" ? context().custom?.numberSettings : draft?.numberSettings);
  const eligible = () => scan?.rows.filter((row) => row.reason === "covered") ?? [];
  const say = (text) => {
    el(topMode === "versions" ? "versions-summary" : "rule-info").textContent = text;
  };
  const available = () => scope === "custom" ? Boolean(context().custom) : Boolean(draft);
  async function refreshStatus() {
    status = await callRuleWorkspace("status");
  }

  function renderRules() {
    if (!available()) return;
    const config = settings();
    el("rule-format").value = config.numberFormat;
    const rows = [
      ...config.numberPatterns.map((value, index) => ({
        kind: "pattern", index, value, title: display(value.pattern),
        detail: numberPatternPosLabels[value.pos] + (value.enabled ? " · 已啟用" : " · 已停用")
      })),
      ...config.mergeExclusions.map((word, index) => ({
        kind: "exception", index, list: "mergeExclusions", value: { word, type: "merge" },
        title: word, detail: "整併時留下這個詞"
      })),
      ...config.segmentationExclusions.map((value, index) => ({
        kind: "exception", index, list: "segmentationExclusions",
        value: { ...value, type: value.pattern ? "pattern" : "inference" },
        title: value.word, detail: (value.pattern ? "不用 " + display(value.pattern) : "不用任何數字樣板") +
          (value.protectWhole ? " · 分詞時切成一個詞" : "")
      }))
    ];
    const filter = el("rule-kind-filter").value;
    const search = el("rule-search").value.trim().toLowerCase().replace("[@number]", "@num");
    const shown = rows.filter((row) => (filter === "all" || filter === row.kind) &&
      (row.title + " " + row.detail).toLowerCase().includes(search));
    el("rule-list").replaceChildren(...shown.map((row) => {
      const li = node("li");
      const name = node("strong", row.title);
      const actions = node("div", undefined, "rule-flow__actions");
      actions.append(button("編輯 " + row.title, () => editRule(row)),
        button("刪除 " + row.title, () => apply(async () => {
          if (!await ask({ title: "刪除規則", message: row.title, confirmLabel: "刪除" })) return;
          const next = settings();
          if (row.kind === "pattern") await save(removeNumberRule(next, row.value.pattern));
          else {
            next[row.list ?? "measurementUnits"].splice(row.index, 1);
            await save(next);
          }
        })));
      li.append(name, node("span", row.detail), actions);
      return li;
    }));
    el("rule-list-empty").hidden = shown.length > 0;
  }

  function render() {
    const loaded = available();
    el("number-rules-unloaded").hidden = loaded;
    el("number-rules-loaded").hidden = !loaded;
    el("number-rules-source").value = scope;
    el("number-rules-source").disabled = busy;
    el("rule-flow-state").textContent = (scope === "custom" ? "自訂辭典 · 試跑" :
      "使用中 " + short(status.active?.id) + " · " + (draft?.rev ? "已儲存草稿" : "規則已載入"));
    document.querySelectorAll("[data-rule-step]").forEach((item) => {
      const value = item.dataset.ruleStep;
      item.setAttribute("aria-current", value === step ? "step" : "false");
      item.disabled = busy || (value === "review" && !scan) || (value === "build" && !review);
      item.hidden = scope === "custom" && ["review", "build"].includes(value);
    });
    document.querySelectorAll("[data-rule-panel]").forEach((item) => { item.hidden = item.dataset.rulePanel !== step; });
    el("rule-scan").hidden = el("rule-scan-corpus").hidden = scope === "custom";
    el("rule-job-cancel").hidden = !job;
    el("rule-job-cancel").textContent = "取消工作";
    for (const id of ["rule-add", "rule-format", "rule-scan-corpus", "rule-select-eligible", "rule-approve", "rule-build", "rule-activate"]) {
      el(id).disabled = busy;
    }
    el("rule-add").hidden = !el("rule-edit").hidden;
    el("rule-discard").hidden = scope === "custom" || !draft?.rev || draft.rev === status.active?.ruleset;
    el("rule-discard").disabled = busy;
    el("rule-build").hidden = Boolean(ready);
    el("rule-activate").hidden = !ready;
    el("rule-retrain-label").hidden = !status.canRetrain || Boolean(ready);
    el("rule-build-summary").textContent = ready
      ? "待啟用 " + short(ready.id) + " · 排除 " + ready.excludedCount + " 筆"
      : "審核已確認。建置會再次比較排除前後的推論。";
    if (step === "rules") renderRules();
  }

  function move(next, focus = true) {
    step = next;
    render();
    if (focus) document.querySelector('[data-rule-panel="' + next + '"] h2')?.focus();
  }

  function clearAnalysis() {
    scan = null;
    review = null;
    ready = null;
    selected = new Set();
    el("rule-comparison").hidden = true;
    el("rule-review-list").replaceChildren();
  }

  async function save(config) {
    const numberSettings = readNumberSettings(config);
    if (scope === "custom") await saveCustom(numberSettings);
    else draft = await callRuleWorkspace("saveRules", { baseRev: draft.rev, numberSettings });
    clearAnalysis();
    say("草稿已儲存，可以試跑例句。");
    render();
  }

  async function apply(action) {
    if (busy) return;
    busy = true;
    render();
    try {
      await action();
    } catch (error) {
      say(error.message);
    } finally {
      busy = false;
      render();
    }
  }

  function showFields() {
    const kind = el("rule-edit-kind").value;
    el("rule-edit-value-label").textContent = kind === "pattern" ? "樣板" : "哪個詞";
    el("rule-edit-value").placeholder = kind === "pattern" ? "@num樓" : "例如 一公里、百年好合";
    document.querySelectorAll("[data-edit-field]").forEach((item) => { item.hidden = item.dataset.editField !== kind; });
    const type = el("rule-edit-exception").value;
    const showPattern = kind === "exception" && type === "pattern";
    el("rule-protect-whole-row").hidden = kind !== "exception" || type === "merge";
    el("rule-exception-help").textContent = {
      merge: "例如讓「一公里」繼續留在詞典裡，分詞時仍可套用數字規則。",
      inference: "例如讓「百年好合」不用任何數字樣板。要維持整個詞，請先把它加入詞典，再勾選下方。",
      pattern: "例如讓「五月」不用 @num月，其他樣板仍可套用。"
    }[type];
    el("rule-edit-exception-pattern-row").hidden = !showPattern;
    el("rule-edit-exception-pattern").required = showPattern;
  }

  function editRule(row = null) {
    formEntry = row;
    el("rule-edit").reset();
    el("rule-edit-kind").disabled = Boolean(row);
    el("rule-edit-kind").value = row?.kind ?? "pattern";
    el("rule-edit-value").value = display(row?.value.pattern && row.kind === "pattern" ?
      row.value.pattern : row?.value.word);
    el("rule-edit-pos").value = row?.value.pos ?? "Neu";
    el("rule-edit-enabled").checked = row?.value.enabled ?? true;
    el("rule-protect-whole").checked = row?.value.protectWhole ?? false;
    el("rule-edit-exception").value = row?.value.type ?? "merge";
    if (row?.kind === "exception") el("rule-edit-exception-pattern").value = display(row.value.pattern);
    el("rule-edit").hidden = false;
    showFields();
    el("rule-add").hidden = true;
    el("rule-edit-value").focus();
  }

  function showTokens(result, target) {
    el(target).replaceChildren(...result.tokens.map((token) => node("li", token.w + " · " + token.t +
      (token.ruleKind === "measurement" ? " · 單位" : token.ruleKind === "pattern" ? " · 樣板" : ""))));
  }

  function readDocuments() {
    const typed = el("rule-documents").value.split(/\r?\n/u).filter((line) => line.trim()).map((line) => {
      const tab = line.indexOf("\t");
      if (tab < 1 || !line.slice(tab + 1).trim()) throw new Error("覆蓋例句每行需要來源名稱、Tab 與句子");
      return { documentId: line.slice(0, tab).trim(), text: line.slice(tab + 1) };
    });
    return [...typed, ...imported];
  }

  async function runJob(action, data) {
    return waitForJob(await callRuleWorkspace(action, data));
  }

  async function waitForJob(initial) {
    let state = initial;
    job = state.id;
    render();
    try {
      while (state.status === "running") {
        const part = state.progress;
        if (part) say((stageNames[part.stage] ?? "處理中") +
          (part.source ? " " + part.source : "") + (part.processed === undefined ? "" :
            " " + part.processed + (part.total === undefined ? "" : " / " + part.total)));
        await new Promise((resolve) => setTimeout(resolve, 250));
        state = await callRuleWorkspace("job", { id: job });
      }
      if (state.status !== "complete") throw new Error(state.error ?? "本機工作未完成");
      return state.result;
    } finally {
      job = null;
      render();
    }
  }

  function renderReview() {
    const covered = eligible().length;
    const sources = scan?.corpus?.length ? "語料 " + scan.corpus.join("、") + "。 " : "";
    const updateSummary = () => {
      el("rule-review-summary").textContent = sources + "可排除 " + covered + " 筆，已勾選 " + selected.size + " 筆。";
    };
    updateSummary();
    el("rule-review-list").replaceChildren(...(scan?.rows ?? []).map((row) => {
      const item = node("li");
      if (row.reason === "covered") {
        const select = node("input");
        select.type = "checkbox";
        select.checked = selected.has(row.id);
        select.setAttribute("aria-label", "本次排除 " + row.words.join("、"));
        select.addEventListener("change", () => {
          if (select.checked) selected.add(row.id);
          else selected.delete(row.id);
          updateSummary();
        });
        item.append(select);
      } else item.append(node("span", "保留"));
      const reason = node("div");
      reason.append(node("span", (reasons[row.reason] ?? row.reason) + " · " + row.sentenceCount + " 句"));
      if (row.sentenceCount || row.hasConflictExample) {
        const details = node("details");
        const output = node("ul");
        details.append(node("summary", "查看例句"), output);
        details.addEventListener("toggle", async () => {
          if (!details.open || output.childNodes.length) return;
          try {
            const { examples, counterexample } = await callRuleWorkspace("evidence", { id: scan.id, rowId: row.id });
            output.replaceChildren(...examples.map((sample) => node("li", sample.documentId + " · " + sample.text)));
            if (counterexample) {
              const conflict = node("li");
              conflict.append(node("strong", "偵測到差異的句子"), node("p", counterexample.documentId + " · " + counterexample.text),
                node("p", "移除前 " + counterexample.before), node("p", "移除後 " + counterexample.after));
              output.prepend(conflict);
            }
          } catch (error) { say(error.message); }
        });
        reason.append(details);
      }
      item.append(node("strong", row.words.join("、")),
        node("span", display(row.definition)), node("span", row.originalPos + " → " + (row.outputPos ?? "—")), reason);
      return item;
    }));
  }

  async function renderVersions() {
    await refreshStatus();
    versionList = (await callRuleWorkspace("versions")).versions;
    el("versions-summary").textContent = "使用中 " + short(status.active?.id) + " · 已排除 " +
      (status.active?.excludedCount ?? 0) + " 筆";
    el("versions-recover").hidden = !status.interrupted;
    el("versions-list").replaceChildren(...versionList.map((version) => {
      const item = node("li");
      item.append(node("strong", short(version.id)), node("span", "排除 " + version.excludedCount + " 筆"));
      if (version.id === status.active?.id) item.append(node("span", "使用中"));
      else if (version.everActive) item.append(button("復原到 " + short(version.id), () => apply(async () => {
        if (!await canActivate() || !await ask({ title: "復原已驗證版本",
          message: "有效詞典和數字規則會一起切換。", confirmLabel: "復原版本" })) return;
        await callRuleWorkspace("rollback", { id: version.id, expectedActive: status.active?.id ?? null });
        clearAnalysis();
        await onVersionChange();
        await renderVersions();
      })));
      return item;
    }));
  }

  el("number-rules-open").addEventListener("click", open);
  el("number-rules-source").addEventListener("change", ({ target }) => setSource(target.value));
  el("rule-kind-filter").addEventListener("change", renderRules);
  el("rule-search").addEventListener("input", renderRules);
  el("rule-format").addEventListener("change", ({ target }) => {
    const value = target.value;
    void apply(() => save({ ...settings(), numberFormat: value }));
  });
  el("rule-add").addEventListener("click", () => editRule());
  el("rule-discard").addEventListener("click", () => void apply(async () => {
    if (!await ask({ title: "捨棄規則草稿", message: "改回目前生效的規則設定。", confirmLabel: "捨棄草稿" })) return;
    draft = await callRuleWorkspace("discardRules", { baseRev: draft.rev });
    clearAnalysis();
    el("rule-edit").hidden = true;
    move("rules");
    say("已恢復目前生效的規則設定。");
  }));
  el("rule-edit-kind").addEventListener("change", showFields);
  el("rule-edit-exception").addEventListener("change", showFields);
  el("rule-edit-cancel").addEventListener("click", () => {
    el("rule-edit").hidden = true;
    render();
    el("rule-add").focus();
  });
  el("rule-edit").addEventListener("submit", (event) => {
    event.preventDefault();
    void apply(async () => {
      const config = settings();
      const kind = el("rule-edit-kind").value;
      const text = el("rule-edit-value").value.trim();
      if (!text) throw new Error("請輸入規則內容");
      if (kind === "pattern") {
        await save(saveNumberRule(config, { pattern: text, pos: el("rule-edit-pos").value,
          enabled: el("rule-edit-enabled").checked }, formEntry?.value.pattern ?? null));
      } else {
        if (formEntry) config[formEntry.list].splice(formEntry.index, 1);
        const type = el("rule-edit-exception").value;
        if (type === "merge") config.mergeExclusions.push(text);
        else {
          if (el("rule-protect-whole").checked && !context().hasWord(scope, text)) {
            throw new Error("請先把「" + text + "」加入詞典，再設定分詞時切成一個詞。");
          }
          config.segmentationExclusions.push({
            word: text, pattern: type === "pattern" ? canonicalNumberPattern(el("rule-edit-exception-pattern").value) : null,
            protectWhole: el("rule-protect-whole").checked
          });
        }
        await save(config);
      }
      el("rule-edit").hidden = true;
      render();
      el("rule-add").focus();
    });
  });
  document.querySelectorAll("[data-rule-step]").forEach((item) =>
    item.addEventListener("click", () => move(item.dataset.ruleStep)));
  el("rule-preview").addEventListener("submit", (event) => {
    event.preventDefault();
    void apply(async () => {
      const result = await callRuleWorkspace("preview", {
        text: el("rule-preview-text").value,
        ...(scope === "custom" ? { lexicon: context().custom } : {})
      });
      showTokens(result.original, "rule-preview-before");
      showTokens(result.proposed, "rule-preview-after");
      el("rule-comparison").hidden = false;
    });
  });
  el("rule-document-files").addEventListener("change", ({ target }) => void apply(async () => {
    const next = [];
    for (const file of target.files) {
      if (file.size > 4 * 1024 * 1024) throw new Error("例句文字檔每份至多 4 MB");
      const text = await file.text();
      for (const line of text.split(/\r?\n/u).filter((row) => row.trim())) next.push({ documentId: file.name, text: line });
    }
    imported = next;
    const preview = el("rule-import-preview");
    preview.hidden = !next.length;
    preview.replaceChildren(...next.slice(0, 4).map(({ documentId, text }) =>
      node("li", documentId + " · " + [...text].slice(0, 90).join(""))));
    say("已預覽匯入 " + imported.length + " 則例句，掃描前可重新選檔。");
  }));
  function scanRules(useCorpus) {
    return apply(async () => {
      if (!await canActivate()) return;
      const documents = useCorpus ? [] : readDocuments();
      move("preview");
      clearAnalysis();
      scan = await runJob("scan", { documents, useCorpus });
      renderReview();
      move("review");
      say("掃描完成，請核對哪些詞可由規則接手。");
    });
  }
  el("rule-scan-corpus").addEventListener("click", () => void scanRules(true));
  el("rule-scan").addEventListener("submit", (event) => {
    event.preventDefault();
    void scanRules(false);
  });
  el("rule-select-eligible").addEventListener("click", () => {
    selected = new Set(eligible().map(({ id }) => id));
    renderReview();
  });
  el("rule-approve").addEventListener("click", () => void apply(async () => {
    review = await callRuleWorkspace("review", { id: scan.id, approvals: [...selected] });
    ready = null;
    move("build");
  }));
  el("rule-build").addEventListener("click", () => void apply(async () => {
    if (!await canActivate()) return;
    ready = await runJob("build", { id: scan.id, reviewId: review.id, retrain: el("rule-retrain").checked });
    say("建置通過，等待啟用。");
    render();
    el("rule-activate").focus();
  }));
  el("rule-activate").addEventListener("click", () => void apply(async () => {
    if (!await canActivate()) return;
    await callRuleWorkspace("activate", { id: ready.id, expectedActive: status.active?.id ?? null });
    clearAnalysis();
    await refreshStatus();
    await onVersionChange();
    move("rules");
    say("新版本已啟用，詞典清單已更新。");
  }));
  el("rule-job-cancel").addEventListener("click", async () => {
    if (job) await callRuleWorkspace("cancel", { id: job });
  });
  el("versions-open-flow").addEventListener("click", openFlow);
  el("versions-export").addEventListener("click", () => void apply(async () => {
    const visible = await callRuleWorkspace("visible");
    download(visible.text, "LingXi-有效詞典.json", "application/json");
  }));
  el("versions-recover").addEventListener("click", () => void apply(async () => {
    await callRuleWorkspace("recover", { job: status.interrupted });
    await renderVersions();
  }));

  async function recoverFlow() {
    if (status.runningJob && !job && !busy) {
      void apply(async () => {
        const live = await callRuleWorkspace("job", { id: status.runningJob });
        const result = await waitForJob(live);
        if (live.kind === "scan") {
          scan = result;
          renderReview();
          move("review");
        } else {
          ready = result;
          move("build");
        }
      });
    } else if (status.currentScan && !scan && !busy) {
      scan = await callRuleWorkspace("report", { id: status.currentScan });
      review = status.review;
      ready = status.ready;
      renderReview();
      move(review ? "build" : "review", false);
    }
  }

  return {
    update({ mode, source, dictionary }) {
      const openedMode = topMode !== mode;
      topMode = mode;
      if (mode === "versions" && openedMode) {
        void renderVersions().catch((error) => { el("versions-summary").textContent = error.message; });
      }
      if (mode !== "numbers") return;
      const changed = scope !== source || sourceIdentity !== dictionary;
      scope = source;
      sourceIdentity = dictionary;
      if (changed) {
        el("number-rules-source").value = source;
        el("rule-edit").hidden = true;
        if (step === "review" || step === "build" || scope === "custom") step = "rules";
      }
      render();
      if (scope === "dictionary" && dictionary && (changed || !draft)) {
        void Promise.all([callRuleWorkspace("rules"), refreshStatus()]).then(([result]) => {
          draft = result;
          if (topMode === "numbers" && scope === "dictionary") {
            render();
            return recoverFlow();
          }
        }, (error) => say(error.message));
      }
    },
    scanCorpus() {
      return scanRules(true);
    },
    async reload() {
      clearAnalysis();
      if (step === "review" || step === "build") move("rules", false);
      draft = await callRuleWorkspace("rules");
      await refreshStatus();
      render();
    }
  };
}