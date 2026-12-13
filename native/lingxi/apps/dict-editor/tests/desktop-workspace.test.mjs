import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import {
  prepareWorkspace, readWorkspacePath, workspaceFiles, workspacePaths
} from "../desktop/workspace.mjs";
import { createNumberRevisionStore } from "../number-revisions.mjs";

test("安裝位置可指向另一個 Unicode 資料目錄，建立所有資料子目錄", async (t) => {
  const installation = await mkdtemp(join(tmpdir(), "lingxi-install-"));
  t.after(() => rm(installation, { recursive: true, force: true }));
  const root = join(installation, "繁體中文 資料", ".lingxi");
  await writeFile(join(installation, "workspace-path.txt"), "\uFEFF" + root + "\r\n");
  const paths = workspacePaths(await readWorkspacePath(installation));
  assert.equal(paths.dictionary, join(root, "dictionaries", "main", "Dict.json"));
  await prepareWorkspace(paths);
  for (const dir of [paths.main, paths.custom, paths.affect, paths.training, paths.revisions, paths.state, paths.exports]) {
    assert.equal((await stat(dir)).isDirectory(), true);
  }
});

test("首次匯入複製主詞典，儲存以固定資料路徑為準並拒絕蓋掉較新版本", async (t) => {
  const root = await mkdtemp(join(tmpdir(), "lingxi-workspace-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  const paths = workspacePaths(root);
  await prepareWorkspace(paths);
  const files = workspaceFiles(paths);
  const source = join(root, "既有詞典.json");
  await writeFile(source, "[]");
  await assert.rejects(files.importDictionary(source));
  assert.equal(await files.open(paths.dictionary), null);

  const original = '{"心導管":["Na",3]}';
  const modified = '{"心導管":["Nc",3]}';
  await writeFile(source, original);
  const main = await files.importDictionary(source);
  assert.equal(main.name, "Dict.json");
  assert.equal((await files.open(paths.dictionary)).text, original);
  await assert.rejects(files.importDictionary(source), { code: "EEXIST" });
  await files.save(main.token, modified);
  assert.equal(await readFile(paths.dictionary, "utf8"), modified);
  assert.equal(await readFile(source, "utf8"), original);
  await writeFile(paths.dictionary, original);
  await assert.rejects(files.save(main.token, modified), /已在磁碟上變更/);
  assert.equal(await readFile(paths.dictionary, "utf8"), original);
});

test("桌面數字修訂寫至指定資料目錄並保留版本衝突檢查", async (t) => {
  const root = await mkdtemp(join(tmpdir(), "lingxi-revisions-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  const paths = workspacePaths(root);
  const store = createNumberRevisionStore(paths.revisions);
  const key = "Dict.json:" + "a".repeat(64);
  assert.equal(await store.read("dictionary", key), null);
  const saved = await store.save("dictionary", key, "{}", undefined);
  assert.ok(saved.location.startsWith(paths.revisions.replaceAll("\\", "/")));
  await assert.rejects(store.save("dictionary", key, "{}", undefined), /已有較新的修訂/);
  assert.equal((await store.read("dictionary", key)).text, "{}");
});
