import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { serveNumberRevision } from "./number-revisions.mjs";

const root = fileURLToPath(new URL(".", import.meta.url));
const numberRuntime = new Map(["lingxi_wasm.js", "lingxi_wasm_bg.wasm"].map((name) => [
  `wasm/${name}`, fileURLToPath(new URL(`../../crates/lingxi-wasm/pkg/${name}`, import.meta.url))
]));
const port = Number(process.env.PORT || 4173);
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
  if (url.pathname === "/api/number-revision") {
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
