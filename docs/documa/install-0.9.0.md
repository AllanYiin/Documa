# Documa 0.9.0 安裝與交付

先選 runtime 的作業系統／CPU／Python ABI，再選宿主插件。插件不內嵌 Python runtime；四份 wrapper 都使用同一個 Documa 0.9.0。

GitHub 的 0.9.0 發行檔涵蓋 Windows x64、Linux x86_64 與 Linux ARM64。Windows ARM64 列在新增的候選矩陣，待原生安裝驗證。 [GitHub 發行頁](https://github.com/AllanYiin/Documa/releases/tag/v0.9.0) · [現況架構與介面](architecture-current.md) · [實作與驗收對照](../spec/reliability-p0-p2/implementation-evidence.md)

## Runtime

| 目錄／bundle | 目標 |
| --- | --- |
| `runtime/windows-x86_64` | Windows x64，CPython 3.10 |
| `runtime/windows-arm64` | Windows ARM64，原生 CPython 3.10／3.11／3.12，候選建置 |
| `runtime/linux-x86_64` | Linux x86_64，CPython 3.10／3.11／3.12，glibc 2.28+ |
| `runtime/linux-arm64` | Linux ARM64 / aarch64，CPython 3.10／3.11／3.12，glibc 2.28+ |
| `source/documa-0.9.0.tar.gz` | 其他環境自行編譯；需要 Rust 1.88+、Python headers 與平台 linker，未等同預建驗證 |

同平台目錄若有多個 wheel，pip 依目前 Python 的 ABI 選取。既有 Linux ARM64 本機安裝證據來自 QEMU。Windows ARM64 候選的原生安裝證據由 `windows-11-arm` runner 產生。

以 Linux ARM64 為例，在 bundle 解壓縮根目錄執行：

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --find-links runtime/linux-arm64 'documa==0.9.0'
python -m pip check
python -m documa.cli --version
```

安裝後會看到 Documa 的版本與相依檢查結果。若有同版 repo checkout，可再執行 `python -m documa.cli doctor --project-root /path/to/Documa --no-benchmark`，讓 doctor 依該 checkout 核對專案文件和 fixture manifest。

Windows x64 請使用 CPython 3.10 和 `runtime/windows-x86_64`。Windows ARM64 請使用原生 ARM64 Python 和 `runtime/windows-arm64`，可執行 `python -c "import platform; print(platform.machine())"` 確認架構。三個 Rust 模組與 LingXi 模型已內建。相依套件由套件索引解析。若索引缺少適用的 `tiktoken` 或 `PyYAML` wheel，pip 會嘗試從原始碼建置，其中 `tiktoken` 需要 Rust 與 MSVC。OCR 是選用功能。

取得 Windows ARM64 候選 bundle 後，在解壓縮根目錄執行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --find-links .\runtime\windows-arm64 "documa==0.9.0"
.\.venv\Scripts\python.exe -m pip check
```

既有 Documa 的升級必須使用 guarded installer，先處理 MCP lifecycle。以下以 ARM64 CPython 3.10 為例；其他版本請指定實際交付的相符 wheel 檔名：

```bash
python -m documa.install --upgrade ./runtime/linux-arm64/documa-0.9.0-cp310-cp310-manylinux_2_28_aarch64.whl
```

宿主的 `python` 命令必須指向安裝 0.9.0 的環境；可在宿主設定選定對應 Python。

## 宿主插件

| 宿主 | 交付位置 | 格式 |
| --- | --- | --- |
| Codex | `plugins/codex/codex-documa-0.9.0.zip` | 根目錄含 `.codex-plugin/plugin.json` 與 `.mcp.json` |
| Claude Code | `plugins/claude-code/claude-code-documa-0.9.0.zip` | 根目錄含 `.claude-plugin/plugin.json` 與 `.mcp.json` |
| Hermes | `plugins/hermes/hermes-documa-0.9.0.zip` | Portable Agent Plugins v1，`plugin.json`、`mcp.json`、skills |
| OpenClaw | `plugins/openclaw/documa-openclaw-documa-0.9.0.tgz` | 原生 npm 插件，可執行的 `index.js` CLI wrapper |

依各包 README 的宿主安裝流程載入；只選用需要的宿主，不必全裝。此次已做結構、內容、安全靜態檢查和共用 runtime MCP 驗證；四宿主實際安裝／reload 另列為未執行。沒有替使用者發布或更新既有宿主設定。

## 校驗與回滾

`SHA256SUMS.txt` 記錄實際相對路徑與 SHA-256；Linux 可執行 `sha256sum -c SHA256SUMS.txt`。每個 platform bundle 都有自己的校驗清單，`release-report.json` 記錄驗證範圍與原生 binary hash。

保留舊環境／0.8.0 套件；回滾使用 `python -m documa.install` 指向已知良好的舊 wheel。原始 PDF 不受影響，Markdown／block tree／搜尋索引是可重建衍生資料，切換版本後應重新產生。既有 PDF 編碼、素材與部分版型品質限制仍存在。

Linux 建置採 PyPA 官方 manylinux 映像；CI 分開使用原生 x86_64 與 ARM64 runner。[PyPA 跨架構說明](https://cibuildwheel.pypa.io/en/stable/faq/)、[GitHub runner 規格](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)。本機實測範圍以 release report 為準。
