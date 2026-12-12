import { createHash, randomUUID } from "node:crypto";
import { mkdir, readdir, readFile, rename, unlink, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const revisionName = /^\d{13}-[\da-f-]{36}\.json$/;
const maxBytes = 128 * 1024 * 1024;

class RevisionError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

async function latestRevision(folder) {
  try {
    return (await readdir(folder)).filter((name) => revisionName.test(name)).sort().at(-1);
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    return undefined;
  }
}

export function createNumberRevisionStore(root, displayRoot = root) {
  const saving = new Set();

  function locate(mode, key) {
    if (!["dictionary", "custom"].includes(mode) || typeof key !== "string" ||
        key.length > 512 || !/:[\da-f]{64}$/.test(key)) {
      throw new RevisionError(400, "找不到這份詞典的修訂識別。");
    }
    const sourceHash = createHash("sha256").update(key).digest("hex");
    return [join(root, mode, sourceHash), join(displayRoot, mode, sourceHash)];
  }

  return {
    async read(mode, key) {
      const [folder, location] = locate(mode, key);
      const revision = await latestRevision(folder);
      if (!revision) return null;
      const text = await readFile(join(folder, revision), "utf8");
      return { text, revision, location: join(location, revision).replaceAll("\\", "/"), storage: "file" };
    },

    async save(mode, key, text, baseRevision) {
      const [folder, location] = locate(mode, key);
      if (typeof text !== "string" || Buffer.byteLength(text) > maxBytes) {
        throw new RevisionError(413, "詞典修訂超過 128 MB。");
      }
      if (saving.has(folder)) throw new RevisionError(409, "另一個頁面正在儲存這份詞典。");
      saving.add(folder);
      try {
        const latest = await latestRevision(folder);
        if (baseRevision !== latest) {
          throw new RevisionError(409, "這份詞典已有較新的修訂，請重新開啟後檢查。");
        }
        try {
          const data = JSON.parse(text);
          if (!data || typeof data !== "object" || Array.isArray(data)) throw new TypeError();
        } catch {
          throw new RevisionError(400, "詞典修訂須為有效的 JSON 物件。");
        }

        const timestamp = Math.max(Date.now(), Number(latest?.slice(0, 13) ?? 0) + 1);
        const revision = `${timestamp}-${randomUUID()}.json`;
        const temporary = join(folder, `.${revision}.tmp`);
        await mkdir(folder, { recursive: true });
        try {
          await writeFile(temporary, text, { flag: "wx" });
          await rename(temporary, join(folder, revision));
        } finally {
          await unlink(temporary).catch(() => {});
        }
        return { revision, location: join(location, revision).replaceAll("\\", "/"), storage: "file" };
      } finally {
        saving.delete(folder);
      }
    }
  };
}

const revisions = createNumberRevisionStore(
  fileURLToPath(new URL("../../.corpus-work/dict-editor-revisions/", import.meta.url)),
  ".corpus-work/dict-editor-revisions"
);

function respond(response, status, message = "", headers = {}) {
  response.writeHead(status, {
    "Content-Type": "text/plain; charset=utf-8",
    "Cache-Control": "no-store",
    ...headers
  });
  response.end(message);
}

export async function serveNumberRevision(request, response, url) {
  const mode = url.searchParams.get("mode");
  const key = url.searchParams.get("source");
  try {
    if (request.method === "GET") {
      const saved = await revisions.read(mode, key);
      if (!saved) return respond(response, 204);
      return respond(response, 200, saved.text, {
        "Content-Type": "application/json; charset=utf-8",
        "X-LingXi-Revision": saved.revision,
        "X-LingXi-Location": saved.location
      });
    }
    if (request.method !== "PUT") {
      return respond(response, 405, "不支援此修訂操作。", { Allow: "GET, PUT" });
    }
    if (!["localhost", "127.0.0.1"].includes(url.hostname) || request.headers.origin !== url.origin ||
        !request.headers["content-type"]?.startsWith("application/json")) {
      return respond(response, 403, "只接受本機工作台的詞典修訂。");
    }
    if (Number(request.headers["content-length"]) > maxBytes) {
      return respond(response, 413, "詞典修訂超過 128 MB。");
    }
    let size = 0;
    const chunks = [];
    for await (const chunk of request) {
      size += chunk.length;
      if (size > maxBytes) return respond(response, 413, "詞典修訂超過 128 MB。");
      chunks.push(chunk);
    }
    const base = request.headers["x-lingxi-base-revision"];
    const saved = await revisions.save(mode, key, Buffer.concat(chunks).toString("utf8"), base === "none" ? undefined : base);
    respond(response, 201, saved.location, { "X-LingXi-Revision": saved.revision });
  } catch (error) {
    if (error instanceof RevisionError) respond(response, error.status, error.message);
    else respond(response, 500, "本機工作台無法讀寫詞典修訂。");
  }
}
