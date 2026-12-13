import { copyFile, mkdir, readFile } from "node:fs/promises";

const source = new URL("../../crates/lingxi-wasm/pkg/", import.meta.url);
const destination = new URL("./wasm/", import.meta.url);
const glue = new URL("lingxi_wasm.js", source);
const binary = new URL("lingxi_wasm_bg.wasm", source);

try {
  const bindings = await readFile(glue, "utf8");
  if (!["matchingNumberWords", "matchingIntegerWords"].every((name) => bindings.includes(`export function ${name}(`))) {
    throw new Error("目前的 WASM 套件缺少數字樣板匹配器，請重新建置。");
  }
  await mkdir(destination, { recursive: true });
  await copyFile(binary, new URL("lingxi_wasm_bg.wasm", destination));
  await copyFile(glue, new URL("lingxi_wasm.js", destination));
  console.log("數字樣板匹配器已同步到詞典工具的靜態目錄。");
} catch (error) {
  console.error(error.code === "ENOENT" ? "找不到 WASM 產物，請先執行 npm run build:wasm。" : error.message);
  process.exitCode = 1;
}
