import { createHash, randomUUID } from "node:crypto";
import { constants } from "node:fs";
import { copyFile, mkdir, readFile, rename, unlink, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { basename, dirname, isAbsolute, join } from "node:path";
import { parseDictionaryText } from "../core.js";

export async function readWorkspacePath(installRoot) {
  try {
    const path = (await readFile(join(installRoot, "workspace-path.txt"), "utf8")).replace(/^\uFEFF/, "").trim();
    if (!isAbsolute(path)) throw new Error("安裝設定中的 .lingxi 路徑無效。");
    return path;
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    return join(homedir(), ".lingxi");
  }
}

export function workspacePaths(root) {
  const main = join(root, "dictionaries", "main");
  const state = join(root, "state");
  return {
    root,
    main,
    dictionary: join(main, "Dict.json"),
    custom: join(root, "dictionaries", "custom"),
    affect: join(root, "dictionaries", "affect"),
    training: join(root, "corpora"),
    revisions: join(root, "revisions"),
    state,
    frequency: join(state, "frequency.json"),
    exports: join(root, "exports")
  };
}

export async function prepareWorkspace(paths) {
  const dirs = [paths.main, paths.custom, paths.affect, paths.training, paths.revisions, paths.state, paths.exports];
  await Promise.all(dirs.map((dir) => mkdir(dir, { recursive: true })));
}

async function readIfPresent(path) {
  try {
    return await readFile(path);
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    return null;
  }
}

const fingerprint = (content) => content === null ? null : createHash("sha256").update(content).digest("hex");

async function writeFileSafely(path, text, replace) {
  const temporary = join(dirname(path), `.${randomUUID()}.tmp`);
  try {
    await writeFile(temporary, text, { flag: "wx", flush: true });
    if (replace) await rename(temporary, path);
    else await copyFile(temporary, path, constants.COPYFILE_EXCL);
  } finally {
    await unlink(temporary).catch(() => {});
  }
}

export function workspaceFiles(paths) {
  const handles = new Map();
  const writes = new Set();

  function grant(path, content, includeText) {
    const token = randomUUID();
    const name = basename(path);
    handles.set(token, { path, version: fingerprint(content) });
    return includeText ? { token, name, text: content.toString("utf8") } : { token, name };
  }

  return {
    async open(path) {
      const content = await readIfPresent(path);
      return content && grant(path, content, true);
    },

    async importDictionary(source) {
      const bytes = await readFile(source);
      const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      parseDictionaryText(text);
      await writeFileSafely(paths.dictionary, bytes, false);
      return grant(paths.dictionary, bytes, true);
    },

    async chooseTarget(path) {
      return grant(path, await readIfPresent(path), false);
    },

    async save(token, text) {
      const handle = handles.get(token);
      if (!handle || typeof text !== "string") throw new Error("找不到可儲存的檔案。");
      const { path, version } = handle;
      if (writes.has(path)) throw new Error("這份檔案正在儲存，請稍後再試。");
      writes.add(path);
      try {
        if (fingerprint(await readIfPresent(path)) !== version) {
          throw new Error(`「${basename(path)}」已在磁碟上變更，請重新開啟檔案後再儲存。`);
        }
        await writeFileSafely(path, text, version !== null);
        handle.version = fingerprint(text);
      } finally {
        writes.delete(path);
      }
    }
  };
}
