import { readNumberSettings, removeNumberRule, saveNumberRule } from "./number-merge.js";

const displayPattern = (pattern) => pattern.replace("[@number]", "@num");
const posLabels = { Neu: "數量詞（Neu）", Nd: "時間詞（Nd）" };

export function connectNumberRules({ read, write, setSource, open, confirm }) {
  const get = (id) => document.getElementById(id);
  const panel = get("number-rules-workspace");
  const source = get("number-rules-source");
  const loaded = get("number-rules-loaded");
  const empty = get("number-rules-unloaded");
  const file = get("number-rules-file");
  const openButton = get("number-rules-open");
  const query = get("number-rules-query");
  const format = get("number-rules-format");
  const add = get("number-rules-add");
  const merge = panel.querySelector('[data-action="number-merge"]');
  const status = get("number-rules-status");
  const list = get("number-rules-list");
  const noMatches = get("number-rules-no-matches");
  const form = get("number-rules-form");
  const title = get("number-rules-form-title");
  const fieldset = form.querySelector("fieldset");
  const pattern = get("number-rule-pattern");
  const pos = get("number-rule-pos");
  const enabled = get("number-rule-enabled");
  let original = null;
  let mode;
  let session;
  let openLabel;
  let busy = false;
  let snapshot;
  let renderedSettings;
  let renderedDisabled;

  function closeForm() {
    original = null;
    form.hidden = true;
    form.reset();
    pattern.removeAttribute("aria-invalid");
  }

  function showForm(rule = null) {
    original = rule?.pattern ?? null;
    title.textContent = rule ? "編輯規則" : "新增規則";
    pattern.value = rule ? displayPattern(rule.pattern) : "";
    pattern.removeAttribute("aria-invalid");
    pos.value = rule?.pos ?? "Neu";
    enabled.checked = rule?.enabled ?? true;
    form.hidden = false;
    status.textContent = "";
    pattern.focus();
  }

  function renderList() {
    const config = readNumberSettings(snapshot?.settings ?? undefined);
    const search = displayPattern(query.value.trim().toLowerCase()).replace("@number", "@num");
    const visible = config.numberPatterns.filter((entry) =>
      displayPattern(entry.pattern).toLowerCase().includes(search)
    );
    noMatches.hidden = visible.length > 0;
    noMatches.textContent = search ? "找不到符合的數字規則。" : "這份詞典尚未儲存數字規則。";
    const focused = list.contains(document.activeElement) ? document.activeElement : null;
    let nextFocus;
    list.replaceChildren(...visible.map((entry) => {
      const row = document.createElement("li");
      const token = document.createElement("code");
      const label = displayPattern(entry.pattern);
      token.textContent = label;
      const tag = document.createElement("span");
      tag.className = "number-rules__pos";
      tag.textContent = posLabels[entry.pos];
      const state = document.createElement("span");
      state.className = "number-rules__badge";
      state.textContent = entry.enabled ? "已啟用" : "已停用";
      state.classList.toggle("is-enabled", entry.enabled);
      const actions = document.createElement("div");
      actions.className = "number-rules__actions";
      for (const [action, text] of [
        ["edit", "編輯"], ["toggle", entry.enabled ? "停用" : "啟用"], ["remove", "刪除"]
      ]) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = action === "remove" ? "button button--danger-quiet" : "button button--text";
        button.textContent = text;
        button.setAttribute("aria-label", text + " " + label);
        button.dataset.action = action;
        button.dataset.pattern = entry.pattern;
        button.disabled = renderedDisabled;
        if (focused?.dataset.action === action && focused.dataset.pattern === entry.pattern) nextFocus = button;
        actions.append(button);
      }
      row.append(token, tag, state, actions);
      return row;
    }));
    if (!renderedDisabled) nextFocus?.focus();
  }

  function render(nextMode, nextBusy, nextLabel) {
    const current = read(nextMode);
    const changed = mode !== nextMode || session !== current?.session;
    mode = nextMode;
    session = current?.session;
    snapshot = current;
    busy = nextBusy;
    openLabel = nextLabel;
    source.value = mode;
    source.disabled = busy;
    openButton.textContent = openLabel;
    openButton.disabled = busy;
    empty.hidden = Boolean(snapshot);
    loaded.hidden = !snapshot;
    file.textContent = snapshot?.name ?? "";
    if (changed) {
      closeForm();
      query.value = "";
      status.textContent = "";
    }
    if (!snapshot) return;

    format.value = snapshot.settings?.numberFormat ?? "dotDecimal";
    const disabled = Boolean(busy || snapshot.saving || snapshot.blocked);
    format.disabled = add.disabled = merge.disabled = fieldset.disabled = disabled;
    if (snapshot.blocked && (changed || !status.textContent)) status.textContent = snapshot.blocked;
    if (changed || renderedSettings !== snapshot.settings || renderedDisabled !== disabled) {
      renderedSettings = snapshot.settings;
      renderedDisabled = disabled;
      renderList();
    }
  }

  const refresh = () => render(mode, busy, openLabel);

  async function commit(edit, message, afterApply) {
    if (!snapshot || renderedDisabled) return;
    const editedMode = mode;
    const editedSession = session;
    const isCurrent = () => mode === editedMode && session === editedSession;
    let pending;
    try {
      const config = readNumberSettings(snapshot.settings ?? undefined);
      pending = write(mode, snapshot.rows, edit(config), snapshot.undo);
    } catch (error) {
      status.textContent = error.message;
      refresh();
      return;
    }
    afterApply?.();
    refresh();
    status.textContent = "正在儲存詞典修訂…";
    try {
      await pending;
      if (isCurrent()) status.textContent = message;
    } catch (error) {
      if (isCurrent()) status.textContent = "儲存失敗，可用「儲存變更」重試。" + error.message;
    } finally {
      if (isCurrent()) {
        refresh();
        if (!panel.hidden && document.activeElement === document.body) query.focus();
      }
    }
  }

  source.addEventListener("change", () => setSource(source.value));
  openButton.addEventListener("click", open);
  query.addEventListener("input", renderList);
  format.addEventListener("change", () => {
    const value = format.value;
    commit((config) => readNumberSettings({ ...config, numberFormat: value }), "數字範圍已儲存。");
  });
  add.addEventListener("click", () => showForm());
  get("number-rule-cancel").addEventListener("click", () => {
    closeForm();
    add.focus();
  });
  pattern.addEventListener("input", () => pattern.removeAttribute("aria-invalid"));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const input = { pattern: pattern.value, pos: pos.value, enabled: enabled.checked };
    commit((config) => {
      try {
        return saveNumberRule(config, input, original);
      } catch (error) {
        pattern.setAttribute("aria-invalid", "true");
        pattern.focus();
        throw error;
      }
    }, original === null ? "已新增數字規則。" : "已更新數字規則。", closeForm);
  });
  list.addEventListener("click", async (event) => {
    const control = event.target.closest("button[data-action]");
    if (!control || renderedDisabled) return;
    const config = readNumberSettings(snapshot.settings ?? undefined);
    const rule = config.numberPatterns.find((entry) => entry.pattern === control.dataset.pattern);
    if (!rule) return;
    if (control.dataset.action === "edit") {
      showForm(rule);
    } else if (control.dataset.action === "toggle") {
      await commit((next) => saveNumberRule(next, { ...rule, enabled: !rule.enabled }, rule.pattern),
        rule.enabled ? "已停用數字規則。" : "已啟用數字規則。", () => {
          if (original === rule.pattern) enabled.checked = !rule.enabled;
        });
    } else {
      const currentSession = session;
      const references = config.segmentationExclusions.filter((entry) => entry.pattern === rule.pattern).length;
      const approved = await confirm({
        title: "刪除 " + displayPattern(rule.pattern) + "？",
        message: references ? "此規則對應的 " + references + " 筆推論排除也會移除。" : "刪除後，詞典將移除此樣板。",
        confirmLabel: "刪除規則"
      });
      if (approved && currentSession === session && !panel.hidden) {
        await commit((next) => removeNumberRule(next, rule.pattern), "已刪除數字規則。", () => {
          if (original === rule.pattern) closeForm();
        });
      }
    }
  });

  return { render };
}
