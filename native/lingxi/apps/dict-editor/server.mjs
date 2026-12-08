import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { serveNumberRevision } from "./number-revisions.mjs";
import { createRuleWorkspace } from "./rule-workspace.mjs";
import { createRuleWorkspaceHost, serveRuleWorkspace } from "./rule-workspace-host.mjs";

const root = fileURLToPath(new URL(".", import.meta.url));
const numberRuntime = new Map(["lingxi_wasm.js", "lingxi_wasm_bg.wasm"].map((name) => [
  `wasm/${name}`, fileURLToPath(new URL(`../../crates/lingxi-wasm/pkg/${name}`, import.meta.url))
]));
const port = Number(process.env.PORT || 4173);
const repo = fileURLToPath(new URL("../../", import.meta.url));
const data = resolve(process.env.LINGXI_STUDIO_WORKSPACE || join(repo, ".corpus-work", "studio-workspace"));
const executable = (name) => join(repo, "target", "release", name + (process.platform === "win32" ? ".exe" : ""));
const workbench = createRuleWorkspaceHost(createRuleWorkspace({
  directory: join(data, "rules"), masterPath: join(data, "dictionaries", "main", "Dict.json"),
  corpusDirectories: [join(data, "corpora"), ...(!process.env.LINGXI_STUDIO_WORKSPACE
    ? [join(repo, ".corpus-work", "model-evaluation", "ckip-segmented-sources")] : [])],
  baseline: join(repo, "assets"), executable: executable("lingxi"), converter: executable("lingxi-convert"),
  training: { corpus: join(data, "corpora"), script: join(repo, "corpus", "process_corpus.py"),
    affectDirectory: join(repo, "resources", "affect") }
}), { seedFile: process.env.LINGXI_STUDIO_SEED || join(repo, ".corpus-work", "legacy-ckip-canonical-v3", "model", "Dict.json") });
const mime = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".wasm": "application/wasm"
};

createServer((request, response) => {
  const url = new URL(request.url, `http://${request.headers.host}`);
  if (url.pathname === "/api/rule-workspace") {
    void serveRuleWorkspace(request, response, url, workbench);
    return;
  }
  if (url.pathname === "/api/number-revision") {
    if (url.searchParams.get("mode") === "dictionary") {
      response.writeHead(403);
      response.end("主詞典請使用版本工作台");
      return;
    }
    void serveNumberRevision(request, response, url);
    return;
  }
  const pathname = decodeURIComponent(url.pathname);
  const requested = pathname === "/" ? "index.html" : pathname.slice(1);
  const runtime = numberRuntime.get(requested);
  const useRuntime = runtime !== undefined && existsSync(runtime);
  const resolved = useRuntime ? runtime : normalize(join(root, requested));

  if ((!useRuntime && !resolved.startsWith(root)) || !existsSync(resolved) || statSync(resolved).isDirectory()) {
    response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
    response.end("Not found");
    return;
  }

  response.writeHead(200, {
    "Content-Type": mime[extname(resolved)] || "application/octet-stream",
    "Cache-Control": "no-store"
  });
  createReadStream(resolved).pipe(response);
}).listen(port, "127.0.0.1", () => {
  console.log(`LingXi Lexicon Studio: http://127.0.0.1:${port}`);
});
