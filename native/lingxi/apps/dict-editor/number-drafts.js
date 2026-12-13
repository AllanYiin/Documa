const databaseName = "lingxi-number-drafts";
const storeName = "drafts";
let database;

function openDatabase() {
  database ??= new Promise((resolve, reject) => {
    const request = indexedDB.open(databaseName, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(storeName);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  return database;
}

export async function numberSourceKey(file, text) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  const hash = [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${file.name}:${hash}`;
}

async function useDraft(mode, operation, action) {
  const db = await openDatabase();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction(storeName, operation);
    const request = action(transaction.objectStore(storeName), mode);
    transaction.oncomplete = () => resolve(request.result);
    transaction.onabort = () => reject(transaction.error);
    transaction.onerror = () => reject(transaction.error);
  });
}

export async function readNumberDraft(mode, key) {
  const draft = await useDraft(mode, "readonly", (store) => store.get(mode));
  return draft?.key === key ? draft : null;
}

export function saveNumberDraft(mode, draft) {
  return useDraft(mode, "readwrite", (store) => store.put(draft, mode));
}

export async function clearNumberDraft(mode, key) {
  if (await readNumberDraft(mode, key)) {
    await useDraft(mode, "readwrite", (store) => store.delete(mode));
  }
}

const revisionKey = (mode, key) => `revision:${mode}:${key}`;
const revisionUrl = (mode, source) =>
  `/api/number-revision?${new URLSearchParams({ mode, source })}`;

export async function readNumberRevision(mode, key) {
  if (window.lingxiStudio) return window.lingxiStudio.readRevision(mode, key);
  const cacheKey = revisionKey(mode, key);
  const local = await useDraft(cacheKey, "readonly", (store) => store.get(cacheKey)).catch(() => null);
  const response = await fetch(revisionUrl(mode, key)).catch(() => null);
  if (!response || response.status === 404) return local;
  if (!response.ok) throw new Error(await response.text());
  const revision = response.headers.get("X-LingXi-Revision");
  if (local && (local.revision === revision || response.status === 204)) {
    return { ...local, revision, promote: true };
  }
  if (response.status === 204) return null;
  return {
    text: await response.text(), revision,
    location: response.headers.get("X-LingXi-Location"), storage: "file"
  };
}

export async function saveNumberRevision(mode, key, text, revision) {
  if (window.lingxiStudio) return window.lingxiStudio.saveRevision(mode, key, text, revision);
  const cacheKey = revisionKey(mode, key);
  const response = await fetch(revisionUrl(mode, key), {
    method: "PUT",
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "X-LingXi-Base-Revision": revision ?? "none"
    },
    body: text
  }).catch(() => null);
  if (!response || response.status === 404) {
    const local = { text, revision, storage: "browser" };
    await useDraft(cacheKey, "readwrite", (store) => store.put(local, cacheKey));
    return local;
  }
  if (!response.ok) throw new Error(await response.text());
  await useDraft(cacheKey, "readwrite", (store) => store.delete(cacheKey)).catch(() => {});
  return {
    revision: response.headers.get("X-LingXi-Revision"),
    location: await response.text(), storage: "file"
  };
}
