import { app, BrowserWindow, dialog, ipcMain, Menu, protocol, session, shell } from "electron";
import { readFile } from "node:fs/promises";
import { basename, dirname, extname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { createNumberRevisionStore } from "../number-revisions.mjs";
import { createRuleWorkspace } from "../rule-workspace.mjs";
import { createRuleWorkspaceHost } from "../rule-workspace-host.mjs";
import { prepareWorkspace, readWorkspacePath, workspaceFiles, workspacePaths } from "./workspace.mjs";

const studioUrl = "lingxi://studio/";
const title = "LingXi Lexicon Studio";
const editorRoot = fileURLToPath(new URL("../", import.meta.url));
const staticFiles = new Set([
  "index.html", "styles.css", "app.js", "core.js", "emotion-taxonomy.json",
  "number-dialog.js", "number-drafts.js", "number-merge.js", "number-rules.js", "number-worker.js",
  "measurement-unit-catalog.js", "rule-workbench-ui.js", "wasm/lingxi_wasm.js", "wasm/lingxi_wasm_bg.wasm"
]);
const mime = {
  ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
  ".wasm": "application/wasm"
};
const policy = "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'";

protocol.registerSchemesAsPrivileged([
  { scheme: "lingxi", privileges: { standard: true, secure: true, supportFetchAPI: true, corsEnabled: true, codeCache: true } }
]);

function configureFiles(window, paths) {
  const files = workspaceFiles(paths);
  const revisions = createNumberRevisionStore(paths.revisions);
  const installRoot = dirname(process.execPath);
  const workbench = createRuleWorkspaceHost(createRuleWorkspace({
    directory: join(paths.root, "rules"), masterPath: paths.dictionary, corpusDirectories: [paths.training],
    baseline: join(installRoot, "models"),
    executable: join(installRoot, "tools", "lingxi.exe"),
    converter: join(installRoot, "tools", "lingxi-convert.exe"),
    training: { corpus: paths.training, script: join(editorRoot, "python", "corpus", "process_corpus.py"),
      affectDirectory: join(editorRoot, "python", "resources", "affect") }
  }));
  const folders = {
    dictionary: paths.main, custom: paths.custom, affect: paths.affect, training: paths.training
  };
  const filters = (kind) => kind === "training"
    ? [{ name: "UTF-8 文字檔", extensions: ["txt"] }]
    : [{ name: "LingXi JSON", extensions: ["json"] }];
  const handle = (channel, callback) => ipcMain.handle(channel, (event, ...args) => {
    const frame = event.senderFrame;
    if (event.sender !== window.webContents || !frame?.url.startsWith(studioUrl) || frame.parent !== null) {
      throw new Error("無法確認檔案操作來自工作台。");
    }
    return callback(...args);
  });

  handle("studio:open", async (kind) => {
    if (!Object.hasOwn(folders, kind)) throw new Error("不支援的資料類型。");
    if (kind === "dictionary") {
      const main = await workbench("open");
      if (main) return { name: "Dict.json", managed: true, ...main };
    }
    const result = await dialog.showOpenDialog(window, {
      title: kind === "dictionary" ? "選取要匯入 .lingxi 的主詞典" : "開啟檔案",
      defaultPath: folders[kind],
      filters: filters(kind),
      properties: ["openFile"]
    });
    if (result.canceled) return null;
    const [path] = result.filePaths;
    if (kind !== "dictionary") return files.open(path);
    await files.importDictionary(path);
    return { name: "Dict.json", managed: true, ...(await workbench("open")) };
  });

  handle("studio:choose-save", async (kind, name) => {
    if (!Object.hasOwn(folders, kind) || typeof name !== "string") throw new Error("不支援的資料類型。");
    const result = await dialog.showSaveDialog(window, {
      title: "儲存 LingXi 檔案",
      defaultPath: join(folders[kind], basename(name)),
      filters: filters(kind)
    });
    return result.canceled ? null : files.chooseTarget(result.filePath);
  });
  handle("studio:write", files.save);
  handle("studio:rule-workspace", workbench);
  handle("studio:read-revision", (mode, ...args) => mode === "custom" ? revisions.read(mode, ...args) : null);
  handle("studio:save-revision", (mode, ...args) => {
    if (mode !== "custom") throw new Error("主詞典請使用版本工作台");
    return revisions.save(mode, ...args);
  });
}

async function start() {
  const paths = workspacePaths(await readWorkspacePath(dirname(process.execPath)));
  await prepareWorkspace(paths);
  protocol.handle("lingxi", async (request) => {
    const url = new URL(request.url);
    const name = url.pathname === "/" ? "index.html" : url.pathname.slice(1);
    if (url.host !== "studio" || request.method !== "GET" || !staticFiles.has(name)) {
      return new Response(null, { status: 404 });
    }
    const bytes = await readFile(join(editorRoot, name));
    return new Response(bytes, {
      headers: { "Content-Type": mime[extname(name)], "Content-Security-Policy": policy }
    });
  });

  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: "檔案", submenu: [
      { label: "開啟 .lingxi 資料目錄", click: () => void shell.openPath(paths.root) },
      { label: "結束", role: "quit" }
    ] },
    { label: "編輯", submenu: [{ role: "cut" }, { role: "copy" }, { role: "paste" }, { role: "selectAll" }] }
  ]));

  session.defaultSession.on("will-download", (_event, item) => {
    item.setSaveDialogOptions({ defaultPath: join(paths.exports, basename(item.getFilename())) });
  });
  session.defaultSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  session.defaultSession.setPermissionCheckHandler(() => false);

  const window = new BrowserWindow({
    title, width: 1280, height: 900, minWidth: 500, minHeight: 450,
    icon: fileURLToPath(new URL("./lingxi.ico", import.meta.url)),
    webPreferences: {
      preload: fileURLToPath(new URL("./preload.cjs", import.meta.url)),
      sandbox: true, contextIsolation: true, nodeIntegration: false
    }
  });
  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-navigate", (event) => event.preventDefault());
  app.on("second-instance", () => {
    if (window.isMinimized()) window.restore();
    window.focus();
  });
  configureFiles(window, paths);
  await window.loadURL(studioUrl);
}

app.setName(title);
if (!app.requestSingleInstanceLock()) app.quit();
else app.whenReady().then(start).catch((error) => {
  dialog.showErrorBox(title, error.message);
  app.exit(1);
});
app.on("window-all-closed", () => app.quit());
