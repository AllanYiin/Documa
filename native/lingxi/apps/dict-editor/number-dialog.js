import {
  applyNumberMerge, canonicalNumberPattern, measurementCategories, measurementUnitKey,
  previewNumberMerge, readNumberSettings, removeNumberRule
} from "./number-merge.js";
import { saveNumberRule } from "./number-merge.js";
import { measurementUnitCatalog } from "./measurement-unit-catalog.js";

const pageSize = 30;
const reserved = /[@\[\]]/u;
const reasonText = {
  excluded: "已排除整併",
  metadata: "含附加資料，請複核",
  pos: "詞性不同，請複核",
  eligible: "可整併"
};

function button(text, onClick) {
  const control = document.createElement("button");
  control.className = "button button--quiet";
  control.type = "button";
  control.textContent = text;
  control.addEventListener("click", onClick);
  return control;
}

export function connectNumberDialog({ getSource, read, write, save, exportRevision, prepare, scanCorpus, fail }) {
  const get = (id) => document.getElementById(id);
  const dialog = get("number-merge-dialog");
  const status = get("number-status");
  const input = get("number-input");
  const parts = get("number-parts");
  const prefix = get("number-prefix");
  const suffix = get("number-suffix");
  const chip = get("number-chip");
  const partValues = new Map();
  const pos = get("number-pos");
  const format = get("number-format");
  const previewButton = get("number-preview");
  const applyButton = get("number-apply");
  const saveButton = get("number-save");
  const undoButton = get("number-undo");
  const unitName = get("number-unit-name");
  const unitCategory = get("number-unit-category");
  const unitSave = get("number-unit-save");
  for (const [value, label] of Object.entries(measurementCategories)) {
    unitCategory.add(new Option(label, value));
  }
  const unitExamples = {
    weight: "例如 斤、kg", length: "例如 公分、cm", volume: "例如 公升、mL",
    currency: "例如 新臺幣、美元", science: "例如 焦耳、莫爾", count: "例如 匹馬、@num匹布"
  };
  function renderUnitInput() {
    const category = unitCategory.value;
    get("number-unit-name-label").textContent = category === "count" ? "數字後面的詞" : "單位名稱或縮寫";
    unitName.placeholder = unitExamples[category];
  }
  const displayUnit = (unit, category) => category === "count" ? "@num" + unit : unit;
  const unitCatalog = get("number-unit-catalog");
  const catalogAdd = get("number-unit-catalog-add");
  let worker;
  let preview;
  let previewFormat;
  let outcome;
  let selected = new Set();
  let page = 0;
  let mode;
  let unitsOnly = false;
  let opening = false;
  let opener;
  let editingUnit;
  let catalogSelection;

  const current = () => read(mode, false, unitsOnly);
  const settings = () => readNumberSettings(current().settings ?? undefined);
  const previewIsCurrent = () => Boolean(preview && !outcome &&
    current().rows === preview.rows && previewFormat === settings().numberFormat);
  const rawPattern = () => parts.hidden ? input.value : `${prefix.value}[@number]${suffix.value}`;
  const currentPattern = () => canonicalNumberPattern(rawPattern());

  function showChip(pattern, focus = false) {
    const [before, after] = pattern.split("[@number]");
    prefix.value = before;
    suffix.value = after;
    partValues.set(prefix, before);
    partValues.set(suffix, after);
    parts.hidden = false;
    get("number-input-label").hidden = true;
    if (focus) suffix.focus();
  }

  function removeChip() {
    input.value = parts.hidden ? "" : prefix.value + suffix.value;
    get("number-input-label").hidden = false;
    parts.hidden = true;
    invalidatePreview();
    input.focus();
  }

  function stopScan() {
    worker?.terminate();
    worker = null;
    previewButton.textContent = "掃描詞典";
  }

  function invalidatePreview(message = "") {
    stopScan();
    preview = null;
    outcome = null;
    selected = new Set();
    status.textContent = message;
    renderResults();
  }

  function renderActions() {
    const snapshot = current();
    const editable = previewIsCurrent();
    applyButton.hidden = unitsOnly || !preview || Boolean(outcome);
    applyButton.disabled = !editable || snapshot.saving || (!snapshot.managedRules && !!preview?.conflict && !get("number-change-pos").checked);
    applyButton.textContent = snapshot.managedRules ? "儲存樣板草稿" : selected.size ? "整併後儲存" : "存入詞典";
    get("number-corpus").hidden = unitsOnly || !snapshot.managedRules;
    get("number-corpus").disabled = snapshot.saving;
    saveButton.hidden = snapshot.managedRules || !snapshot.revision || snapshot.saving;
    undoButton.hidden = unitsOnly || !snapshot.undo;
    undoButton.disabled = snapshot.saving;
    previewButton.disabled = snapshot.saving;
    unitSave.disabled = snapshot.saving;
    get("number-close").disabled = snapshot.saving;
    if (unitsOnly) {
      unitName.disabled = snapshot.saving;
      unitCategory.disabled = snapshot.saving;
      get("number-unit-list").querySelectorAll("button").forEach((item) => {
        item.disabled = snapshot.saving;
      });
      if (unitCatalog.open) renderCatalogCount(settings().measurementUnits ?? []);
    }
    get("number-reset").hidden = unitsOnly;
    const revisionStatus = get("number-revision-status");
    revisionStatus.hidden = !snapshot.saving && !snapshot.saved;
    revisionStatus.textContent = snapshot.saving
      ? unitsOnly && snapshot.managedRules ? "正在更新單位與生效詞典…" : "正在儲存變更…" :
      snapshot.saved?.storage === "browser" ? "修訂已儲存於此瀏覽器" : "修訂已自動儲存";
    revisionStatus.title = snapshot.saved?.location ?? "";
    get("number-export").hidden = snapshot.managedRules || !snapshot.saved;
    const previewIsPrimary = !editable && saveButton.hidden;
    previewButton.classList.toggle("button--primary", previewIsPrimary);
    previewButton.classList.toggle("button--quiet", !previewIsPrimary);
  }

  function renderResults() {
    const results = get("number-results");
    results.hidden = !preview;
    if (!preview) {
      renderActions();
      return;
    }
    const items = preview.candidates;
    const editable = previewIsCurrent();
    const pages = Math.max(1, Math.ceil(items.length / pageSize));
    page = Math.min(page, pages - 1);
    get("number-pagination").hidden = pages === 1;
    get("number-prev").disabled = page === 0;
    get("number-next").disabled = page === pages - 1;
    get("number-page").textContent = `第 ${page + 1} / ${pages} 頁`;
    const managed = current().managedRules;
    get("number-conflict").hidden = managed || !editable || !preview.conflict;
    get("number-selection-controls").hidden = managed || !editable;
    const checks = get("number-select-eligible");
    const eligible = items.filter(({ reason }) => reason === "eligible");
    checks.disabled = eligible.length === 0;
    checks.checked = eligible.length > 0 && eligible.every(({ index }) => selected.has(index));
    const excluded = items.filter(({ reason }) => reason === "excluded").length;
    const reportSelection = () => {
      if (outcome) {
        status.textContent = outcome.message;
      } else if (editable && managed) {
        status.textContent = `在 ${preview.rows.length} 筆可見詞條中比對到 ${items.length} 筆。`;
      } else if (editable) {
        status.textContent = `符合 ${items.length} 筆，本次選取整併 ${selected.size} 筆，排除整併 ${excluded} 筆。`;
      } else {
        status.textContent = `顯示上次預覽的 ${items.length} 筆符合詞。請重新預覽以套用目前設定。`;
      }
    };
    reportSelection();

    const list = get("number-candidates");
    list.replaceChildren(...items.slice(page * pageSize, (page + 1) * pageSize).map(({ index, row, reason }) => {
      const li = document.createElement("li");
      const text = document.createElement("span");
      text.id = `number-candidate-${index}`;
      const description = managed ? (reason === "eligible" ? "詞性相同" : reasonText[reason]) :
        outcome?.merged.has(index) ? "已整併" : outcome && reason !== "excluded" ? "保留原詞條" : reasonText[reason];
      const fields = [row.word, row.tag ?? row.pos ?? "未指定詞性", row.frequency, description];
      text.textContent = fields.filter((value) => value !== undefined).join(" · ");
      if (!editable || managed) {
        li.append(text);
        return li;
      }

      const label = document.createElement("label");
      label.className = "check-field";
      const check = document.createElement("input");
      check.type = "checkbox";
      check.checked = selected.has(index);
      check.disabled = reason === "excluded";
      check.setAttribute("aria-label", `本次整併「${row.word}」`);
      check.addEventListener("change", () => {
        if (check.checked) selected.add(index);
        else selected.delete(index);
        renderActions();
        reportSelection();
        checks.checked = eligible.length > 0 && eligible.every((candidate) => selected.has(candidate.index));
      });
      check.setAttribute("aria-describedby", text.id);
      if (reason === "metadata" || reason === "pos") text.className = "number-review";
      label.append(check, text);
      li.append(label);
      if (reason !== "excluded") {
        li.append(button("排除整併", () => editSettings((next) => {
          next.mergeExclusions.push(row.word);
        })));
      }
      return li;
    }));
    renderActions();
  }

  function renderSettings() {
    const config = settings();
    if (unitsOnly) {
      renderUnits(config.measurementUnits ?? []);
      renderUnitCatalog(config.measurementUnits ?? []);
      return;
    }
    format.value = config.numberFormat;
    get("number-saved").replaceChildren(...config.numberPatterns.map((entry, index) => {
      const li = document.createElement("li");
      const label = button(`${entry.pattern} · ${entry.pos}`, () => {
        showChip(entry.pattern, true);
        pos.value = entry.pos;
        invalidatePreview();
      });
      const toggle = button(entry.enabled ? "停用" : "啟用", () => editSettings((next) => {
        next.numberPatterns[index].enabled = !entry.enabled;
      }));
      const remove = button("刪除樣板", () => {
        const references = config.segmentationExclusions.filter(({ pattern }) => pattern === entry.pattern).length;
        if (!window.confirm(`刪除 ${entry.pattern}？有 ${references} 個推論排除會隨樣板移除。`)) return;
        editSettings((next) => removeNumberRule(next, entry.pattern));
      });
      li.append(label, toggle, remove);
      return li;
    }));

    const exclusionRow = (text, remove) => {
      const li = document.createElement("li");
      const label = document.createElement("span");
      label.textContent = text;
      li.append(label, button("移除排除", remove));
      return li;
    };
    get("number-exclusions").replaceChildren(
      ...config.mergeExclusions.map((word) => exclusionRow(`${word} · 排除整併`, () =>
        editSettings((next) => { next.mergeExclusions = next.mergeExclusions.filter((item) => item !== word); }))),
      ...config.segmentationExclusions.map(({ word, pattern, protectWhole }, index) =>
        exclusionRow(`${word} · ${pattern ?? "全部樣板"}${protectWhole ? " · 完整詞" : ""}`,
          () => editSettings((next) => { next.segmentationExclusions.splice(index, 1); })))
    );
  }

  function clearUnitForm() {
    editingUnit = null;
    unitName.value = "";
    unitSave.textContent = "加入單位";
    get("number-unit-cancel").hidden = true;
    renderUnitInput();
  }

  function renderUnits(units) {
    get("number-unit-empty").hidden = units.length > 0;
    const rows = units.map(({ unit, category }) => {
      const li = document.createElement("li");
      const label = document.createElement("span");
      label.textContent = `${displayUnit(unit, category)} · ${measurementCategories[category]}`;
      const edit = button("編輯", () => {
        editingUnit = unit;
        unitName.value = unit;
        unitCategory.value = category;
        renderUnitInput();
        unitSave.textContent = "儲存單位";
        get("number-unit-cancel").hidden = false;
        unitName.focus();
      });
      const remove = button("移除單位", async () => {
        if (await editSettings((next) => {
          next.measurementUnits = next.measurementUnits.filter((entry) => entry.unit !== unit);
        }) && editingUnit === unit) clearUnitForm();
      });
      li.append(label, edit, remove);
      return li;
    });
    get("number-unit-list").replaceChildren(...rows);
  }

  function renderCatalogCount(units) {
    const registered = new Set(units.map(({ unit }) => measurementUnitKey(unit)));
    const count = [...(catalogSelection ?? [])].filter((key) => !registered.has(key)).length;
    get("number-unit-catalog-count").textContent = `已勾選 ${count} 筆可加入的單位。`;
    catalogAdd.disabled = count === 0 || current().saving;
  }

  function renderUnitCatalog(units) {
    if (!unitCatalog.open) return;
    const container = get("number-unit-catalog-groups");
    const expanded = new Set([...container.querySelectorAll("details[open]")].map((item) => item.dataset.category));
    const registered = new Set(units.map(({ unit }) => measurementUnitKey(unit)));
    catalogSelection ??= new Set(Object.values(measurementUnitCatalog)
      .flatMap(({ recommended }) => recommended.map(measurementUnitKey)));

    container.replaceChildren(...Object.entries(measurementUnitCatalog).map(([category, catalog]) => {
      const group = document.createElement("details");
      group.dataset.category = category;
      group.open = expanded.has(category);
      const heading = document.createElement("summary");
      heading.textContent = `${measurementCategories[category]}（${catalog.recommended.length + catalog.optional.length} 筆）`;
      group.append(heading);

      const commonLabel = document.createElement("label");
      commonLabel.className = "check-field";
      const commonCheck = document.createElement("input");
      commonCheck.type = "checkbox";
      const availableCommon = catalog.recommended.map(measurementUnitKey).filter((key) => !registered.has(key));
      const refreshCommonCheck = () => {
        const checkedCount = availableCommon.filter((key) => catalogSelection.has(key)).length;
        commonCheck.checked = checkedCount > 0 && checkedCount === availableCommon.length;
        commonCheck.indeterminate = checkedCount > 0 && checkedCount < availableCommon.length;
        commonCheck.disabled = availableCommon.length === 0;
      };
      commonLabel.append(commonCheck, `選取${measurementCategories[category]}的常用單位`);
      group.append(commonLabel);

      const checkboxes = new Map();
      const unitOptions = (names) => {
        const options = document.createElement("div");
        options.className = "number-catalog-options";
        for (const unit of names) {
          const key = measurementUnitKey(unit);
          const label = document.createElement("label");
          label.className = "check-field";
          const check = document.createElement("input");
          check.type = "checkbox";
          check.checked = registered.has(key) || catalogSelection.has(key);
          check.disabled = registered.has(key);
          const name = displayUnit(unit, category);
          label.append(check, check.disabled ? `${name} · 已登錄` : name);
          checkboxes.set(key, check);
          check.addEventListener("change", () => {
            if (check.checked) catalogSelection.add(key);
            else catalogSelection.delete(key);
            refreshCommonCheck();
            renderCatalogCount(units);
          });
          options.append(label);
        }
        return options;
      };
      group.append(unitOptions(catalog.recommended));
      const optional = document.createElement("p");
      optional.textContent = "依語境選用";
      group.append(optional, unitOptions(catalog.optional));
      commonCheck.addEventListener("change", () => {
        for (const key of availableCommon) {
          if (commonCheck.checked) catalogSelection.add(key);
          else catalogSelection.delete(key);
          checkboxes.get(key).checked = commonCheck.checked;
        }
        renderCatalogCount(units);
      });
      refreshCommonCheck();
      return group;
    }));
    renderCatalogCount(units);
  }

  function refreshPreviewReasons() {
    if (!previewIsCurrent()) return;
    preview = previewNumberMerge(preview.rows, settings(), preview.pattern, preview.pos,
      preview.candidates.map(({ index }) => index));
    selected = new Set(preview.candidates
      .filter(({ reason, index }) => reason !== "excluded" && selected.has(index))
      .map(({ index }) => index));
  }

  async function editSettings(edit) {
    if (current().saving) return;
    try {
      const snapshot = current();
      const draft = settings();
      const next = readNumberSettings(edit(draft) ?? draft);
      const pending = write(mode, snapshot.rows, next, snapshot.undo, unitsOnly);
      renderActions();
      const result = await pending;
      refreshPreviewReasons();
      renderResults();
      renderSettings();
      if (!preview) status.textContent = result?.restoredCount
        ? "單位已儲存並生效，已恢復 " + result.restoredCount + " 筆詞條。"
        : unitsOnly && snapshot.managedRules ? "單位已儲存並生效。" : "設定已儲存。";
      return result ?? true;
    } catch (error) {
      status.textContent = `設定儲存失敗。${error.message}`;
    } finally {
      renderActions();
    }
  }

  function scan() {
    if (worker) {
      invalidatePreview("已取消掃描。");
      return;
    }
    try {
      const pattern = currentPattern();
      const targetPos = pos.value;
      const config = settings();
      const snapshot = current();
      showChip(pattern);
      invalidatePreview("正在掃描詞典…");
      previewButton.textContent = "取消掃描";
      worker = new Worker(new URL("./number-worker.js", import.meta.url), { type: "module" });
      worker.onmessage = ({ data }) => {
        if (data.error) invalidatePreview(data.error);
        else if (data.matches) {
          stopScan();
          if (current().rows !== snapshot.rows) {
            invalidatePreview("詞典已變更，請重新預覽。");
            return;
          }
          preview = previewNumberMerge(snapshot.rows, settings(), pattern, targetPos, data.matches);
          previewFormat = config.numberFormat;
          selected = new Set(preview.candidates.filter(({ reason }) => reason === "eligible").map(({ index }) => index));
          page = 0;
          get("number-change-pos").checked = false;
          renderResults();
        } else {
          status.textContent = `已掃描 ${data.progress} / ${snapshot.rows.length} 筆…`;
        }
      };
      worker.onerror = () => invalidatePreview("掃描無法啟動，請重試。");
      worker.postMessage({ pattern, words: snapshot.rows.map(({ word }) => word), numberFormat: config.numberFormat });
    } catch (error) {
      invalidatePreview(error.message);
    }
  }

  document.querySelectorAll('[data-action="number-merge"], [data-action="measurement-units"]').forEach((control) => {
    control.addEventListener("click", async () => {
      if (opening || dialog.open) return;
      opening = true;
      try {
        mode = control.closest("#number-rules-workspace") ? getSource()
          : control.closest("#custom-workspace") ? "custom" : "dictionary";
        unitsOnly = control.dataset.action === "measurement-units";
        await prepare(mode, unitsOnly);
        const snapshot = read(mode, true, unitsOnly);
        get("number-merge-title").textContent = unitsOnly ? "單位表" : "逐詞比對";
        get("number-file").textContent = snapshot.name;
        get("number-template-controls").hidden = unitsOnly;
        get("number-apply-description").hidden = snapshot.managedRules;
        get("number-pattern-settings").hidden = unitsOnly;
        get("number-pattern-settings").open = !unitsOnly && Boolean(control.closest("#number-rules-workspace"));
        get("number-unit-panel").hidden = !unitsOnly;
        unitCatalog.open = false;
        catalogSelection = null;
        clearUnitForm();
        removeChip();
        renderSettings();
        opener = control;
        dialog.showModal();
        (unitsOnly ? unitName : input).focus();
      } catch (error) {
        fail(error);
      } finally {
        opening = false;
      }
    });
  });
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.isComposing || event.keyCode === 229 || !input.value.includes("@num")) return;
    event.preventDefault();
    try {
      const draft = input.value.trim();
      showChip(/^(?:@num(?:ber)?|\[@number\])$/.test(draft) ? "[@number]" : currentPattern(), true);
    } catch (error) {
      status.textContent = error.message;
    }
  });
  [input, pos].forEach((control) => control.addEventListener("input", () => invalidatePreview()));
  for (const part of [prefix, suffix]) {
    const rejectReserved = () => {
      status.textContent = "已有數字標籤。可整顆移除標籤，或繼續編輯前後文字。";
    };
    function handlePartInput() {
      if (reserved.test(part.value)) {
        part.value = partValues.get(part) ?? "";
        rejectReserved();
        return;
      }
      partValues.set(part, part.value);
      invalidatePreview();
    }
    part.addEventListener("beforeinput", (event) => {
      if (!event.isComposing && reserved.test(event.data ?? "")) {
        event.preventDefault();
        rejectReserved();
      }
    });
    part.addEventListener("input", (event) => {
      if (!event.isComposing) handlePartInput();
    });
    part.addEventListener("compositionend", handlePartInput);
  }
  chip.addEventListener("click", removeChip);
  chip.addEventListener("keydown", (event) => {
    if (event.key === "Backspace" || event.key === "Delete") {
      event.preventDefault();
      removeChip();
    }
  });
  prefix.addEventListener("keydown", (event) => {
    if (event.key === "Delete" && !event.isComposing &&
        prefix.selectionStart === prefix.value.length && prefix.selectionEnd === prefix.value.length) {
      event.preventDefault();
      removeChip();
    }
  });
  suffix.addEventListener("keydown", (event) => {
    if (event.key === "Backspace" && !event.isComposing && suffix.selectionStart === 0 && suffix.selectionEnd === 0) {
      event.preventDefault();
      removeChip();
    }
  });
  previewButton.addEventListener("click", scan);
  get("number-reset").addEventListener("click", () => { removeChip(); input.value = ""; });
  get("number-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("cancel", (event) => {
    if (current().saving) event.preventDefault();
  });
  dialog.addEventListener("close", () => {
    stopScan();
    if (opener?.getClientRects().length) opener.focus();
  });
  get("number-prev").addEventListener("click", () => { page -= 1; renderResults(); });
  get("number-next").addEventListener("click", () => { page += 1; renderResults(); });
  get("number-change-pos").addEventListener("change", renderActions);
  get("number-select-eligible").addEventListener("change", ({ target }) => {
    if (!previewIsCurrent()) return;
    for (const { reason, index } of preview.candidates) {
      if (reason !== "eligible") continue;
      if (target.checked) selected.add(index);
      else selected.delete(index);
    }
    renderResults();
  });
  format.addEventListener("change", () => editSettings((next) => { next.numberFormat = format.value; }));
  get("number-add-exclusion").addEventListener("click", () => editSettings((next) => {
    const field = get("number-exclude-word");
    const word = field.value.trim();
    const kind = get("number-exclude-mode").value;
    if (!word) throw new Error("請輸入要排除的完整詞。");
    if (kind === "merge") next.mergeExclusions.push(word);
    else {
      const pattern = kind === "active" ? currentPattern() : null;
      const protectWhole = get("number-protect").checked;
      if (protectWhole && !current().rows.some((row) => row.word === word)) {
        throw new Error("請先新增完整詞，再選擇保留為完整詞。");
      }
      next.segmentationExclusions = next.segmentationExclusions.filter((entry) => entry.word !== word || entry.pattern !== pattern);
      next.segmentationExclusions.push({ word, pattern, protectWhole });
    }
    field.value = "";
  }));
  get("number-exclude-mode").addEventListener("change", ({ target }) => {
    get("number-protect-row").hidden = target.value === "merge";
    if (target.value === "merge") get("number-protect").checked = false;
  });
  applyButton.addEventListener("click", async () => {
    if (!previewIsCurrent() || current().saving) return;
    try {
      const snapshot = current();
      if (snapshot.managedRules) {
        const config = settings();
        const existing = config.numberPatterns.find(({ pattern }) => pattern === preview.pattern);
        const next = saveNumberRule(config, {
          pattern: preview.pattern, pos: preview.pos, enabled: existing?.enabled ?? true
        }, existing?.pattern ?? null);
        const pending = write(mode, snapshot.rows, next, null, false);
        renderActions();
        await pending;
        outcome = { merged: new Set(), message: "樣板草稿已儲存。可用工作區全部語料驗證後建置。" };
        renderResults();
        renderSettings();
        return;
      }
      const result = applyNumberMerge(preview, snapshot.rows, settings(), selected, get("number-change-pos").checked);
      const unchanged = result.removed.length === 0 && JSON.stringify(result.settings) === JSON.stringify(snapshot.settings);
      const pending = unchanged ? null :
        write(mode, result.rows, result.settings, { rows: snapshot.rows, settings: snapshot.settings });
      const message = unchanged ? "樣板已存在，沒有需要儲存的變更。" :
        (result.removed.length
          ? `已套用 ${preview.pattern}，移除 ${result.removed.length} 筆。`
          : `已加入樣板 ${preview.pattern}。`);
      if (unchanged) {
        status.textContent = message;
      } else {
        outcome = { merged: new Set(selected), message };
        renderResults();
      }
      renderSettings();
      await pending;
    } catch (error) {
      status.textContent = error.message;
    } finally {
      renderActions();
    }
  });
  get("number-corpus").addEventListener("click", () => {
    dialog.close();
    scanCorpus();
  });
  undoButton.addEventListener("click", async () => {
    const { undo, saving } = current();
    if (!undo || saving) return;
    try {
      const pending = write(mode, undo.rows, undo.settings, null);
      outcome = null;
      refreshPreviewReasons();
      renderResults();
      status.textContent = `已撤銷上次套用。${preview ? status.textContent : ""}`;
      renderSettings();
      await pending;
    } catch (error) {
      status.textContent = error.message;
    } finally {
      renderActions();
    }
  });
  saveButton.addEventListener("click", async () => {
    try {
      const pending = save(mode);
      renderActions();
      await pending;
      status.textContent = "修訂已儲存。";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      renderActions();
    }
  });
  get("number-export").addEventListener("click", () => exportRevision(mode));
  unitCategory.addEventListener("change", renderUnitInput);
  unitSave.addEventListener("click", async () => {
    const category = unitCategory.value;
    const name = unitName.value.trim().replace(/[ \t\u00a0\u202f]+/gu, " ");
    const unit = category === "count" ? name.replace(/^(?:\[@number\]|@number|@num)\s*/u, "") : name;
    if (!unit) {
      status.textContent = category === "count" ? "請輸入數字後面的詞，例如匹馬。" : "請輸入單位名稱或縮寫。";
      unitName.focus();
      return;
    }
    const entry = { unit, category };
    if (await editSettings((next) => {
      const units = next.measurementUnits ??= [];
      const index = editingUnit ? units.findIndex((item) => item.unit === editingUnit) : -1;
      if (index === -1) units.push(entry);
      else units[index] = entry;
    })) {
      clearUnitForm();
      unitName.focus();
    }
  });
  get("number-unit-cancel").addEventListener("click", clearUnitForm);
  unitCatalog.addEventListener("toggle", () => {
    if (unitCatalog.open && unitsOnly) renderUnitCatalog(settings().measurementUnits ?? []);
  });
  catalogAdd.addEventListener("click", async () => {
    let added = 0;
    const result = await editSettings((next) => {
      const units = next.measurementUnits ??= [];
      const registered = new Set(units.map(({ unit }) => measurementUnitKey(unit)));
      for (const [category, { recommended, optional }] of Object.entries(measurementUnitCatalog)) {
        for (const unit of [...recommended, ...optional]) {
          const key = measurementUnitKey(unit);
          if (!catalogSelection.has(key) || registered.has(key)) continue;
          units.push({ unit, category });
          registered.add(key);
          added += 1;
        }
      }
    });
    if (result && !result.restoredCount) {
      status.textContent = `已加入 ${added} 筆單位並儲存。`;
    }
  });
}
