# Stage 12 公開驗收資料

2026-12-01 起，本輪開發以既有公開人工標註取代新做的人工標註。Stage 7.4 使用 Chunkr
挑選跨欄標題與多欄版型，既有單人試評保留供查核。Chunkr 的頁內 COCO ID 雖然連續，
發布檔缺少明確順序欄位，因此版型清單只用作回歸案例來源。
[Chunkr 資料卡](https://huggingface.co/datasets/ChunkrAI/chunkr-reading-order-bench-oss#reading-order-annotations)

Stage 7.5 採用 OmniDocBench 的表格 HTML、圖像區域和 figure-to-caption 關聯。原生
Image XObject occurrence、Form、Artifact、表格標頭與 provenance 使用現有 Rust
精確 fixtures。公開圖像區域的評分會反映原生 XObject 與視覺圖形之間的能力差距。
兩份資料集的檔案及原始 PDF 置於忽略追蹤的 `target/`。OmniDocBench 限研究用途。
[OmniDocBench 標註與授權](https://github.com/opendatalab/OmniDocBench#copyright-statement)

## 重跑

在工作區根目錄用 PowerShell 下載固定版本。評分程式會核對三個來源檔的 SHA-256。

```powershell
$goldDir = 'target/stage12-public-gold'
New-Item -ItemType Directory -Path $goldDir -Force | Out-Null
Invoke-WebRequest 'https://huggingface.co/datasets/opendatalab/OmniDocBench/resolve/aa1ee96d106dbe53d0ae59474d75c6e6d9b53fec/OmniDocBench.json' -OutFile "$goldDir/omnidocbench.json"
Invoke-WebRequest 'https://huggingface.co/datasets/ChunkrAI/chunkr-reading-order-bench-oss/resolve/d6b5ddf06a6479a42bb0b33c243801171e042fc7/_annotations.coco.json' -OutFile "$goldDir/chunkr.json"
Invoke-WebRequest 'https://raw.githubusercontent.com/opendatalab/OmniDocBench/193627ae9e97d89188468ed1ee3b7a856ff76044/src/metrics/table_metric.py' -OutFile "$goldDir/table_metric.py"
python -B tools/stage12_public_gold.py --omni "$goldDir/omnidocbench.json" --chunkr "$goldDir/chunkr.json" |
  Set-Content -Encoding utf8NoBOM "$goldDir/inventory.json"
```

已對齊的兩頁可從發行者取得原始 PDF。PLOS ONE 論文第 6 頁以縮圖逐頁比對確認，平均灰階
差為 1.436／255。EY 報告第 17 頁以圖說、圖片來源、頁尾和印刷頁碼四個文字錨點及其
座標核對。原始 PDF 頁碼從 1 起算。
[PLOS ONE 原始 PDF](https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0166577&type=printable)
· [EY 原始 PDF](https://www.ey.com/content/dam/ey-unified-site/ey-com/zh-cn/insights/china-opportunities/documents/ey-report-strategy-for-a-tech-driven-gba-zh.pdf)

```powershell
Invoke-WebRequest 'https://journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0166577&type=printable' -OutFile "$goldDir/plos-0166577.pdf"
Invoke-WebRequest 'https://www.ey.com/content/dam/ey-unified-site/ey-com/zh-cn/insights/china-opportunities/documents/ey-report-strategy-for-a-tech-driven-gba-zh.pdf' -OutFile "$goldDir/ey-zh.pdf"
```

將配對寫入 `target/stage12-public-gold/pairs.json`。PDF 和標註頁須先核對內容與座標，
並記錄 PDF 雜湊。工具會拒絕重複或有遮罩的配對。

```json
{
  "omnidocbench_sha256": "a45cd84b04ad8b793e775089640e6b681209abea33ead54c1828ddca35fae496",
  "pages": [
    {
      "image": "scihub_journal.pone.0166577.pdf_5.jpg",
      "pdf": "plos-0166577.pdf",
      "pdf_sha256": "3aaccafc3e84dc4ba5c4b053f69b270a946d5aa3f232c5c95dd5194ea5b2e1f6",
      "pdf_page": 6
    },
    {
      "image": "yanbaor2_ey-report-strategy-for-a-tech-driven-gba-zh.pdf_16.jpg",
      "pdf": "ey-zh.pdf",
      "pdf_sha256": "9b6971a26413698fa5f5bc3452c14f934f4c8de327f8b8000d5107857af13a81",
      "pdf_page": 17
    }
  ]
}
```

```powershell
cargo build --locked -p pdf-cli
python -m venv "$goldDir/scoring-venv"
$scoringPython = "$goldDir/scoring-venv/Scripts/python.exe"
& $scoringPython -m pip install 'apted==1.0.3' 'Levenshtein==0.27.3' 'lxml==5.4.0' 'tqdm==4.67.1'
& $scoringPython -B tools/stage12_public_gold.py --omni "$goldDir/omnidocbench.json" --chunkr "$goldDir/chunkr.json" --pairs "$goldDir/pairs.json" --rust-cli target/debug/rust-pdf.exe --teds-module "$goldDir/table_metric.py" |
  Set-Content -Encoding utf8NoBOM "$goldDir/native-pilot.json"
```

表格與圖像依頁面像素座標，以 IoU ≥0.50 一對一配對。圖說計分要求關聯兩端均配對成功。
表格採固定版本的 TEDS-S，表頭及表身 HTML 包裝先正規化，漏抓的表格計 0；多抓的表格
計入偵測 precision。評分範圍是 manifest 內的頁面，退出碼 0、1、2 表示範圍內的
PASS、FAIL、BLOCKED 或輸入錯誤。缺少表格、圖像或已標註的圖說關聯時，相關門檻為
BLOCKED。正式驗收另需足以代表所支援版型的配對集。
[TEDS-S 實作](https://github.com/opendatalab/OmniDocBench/blob/193627ae9e97d89188468ed1ee3b7a856ff76044/src/metrics/table_metric.py)

## 本次基準

OmniDocBench 已讀取 1,651 頁，含 665 張表格、1,385 個圖框、722 個圖說框與
599 組圖說關聯。Chunkr 已讀取 733 頁與 9,267 個框，幾何篩選得到 19 頁跨欄標題候選。
兩頁原生 PDF 試跑的 TEDS-S、圖像區域 precision／recall、圖說關聯 F1 均為 0.0，
因此試跑結果為 FAIL。報告公開標註可重用的規模與這次已配對樣本的分數，兩者採不同分母。
