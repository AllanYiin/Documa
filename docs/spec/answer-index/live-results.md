# 獨立即時查詢和跨領域盲測

**100 倍有條件達成。** 在同一服務連續呼叫 66 道 PCB 問題時，獨立請求的中位延遲比現場檢索和抽取快 186.12 倍。每題與基準交錯執行時為 68.90 倍。SQuAD 中真正答對的 116 題為 6.86 倍。這三種測量都包含逐題版本核對及 UTF-8 JSON 輸出，未包含宿主或網路時間。

**目前適合有明確欄位和關係的文件。** 自然文章盲測漏答比例很高，也有 21 題在資料不足時給出答案。不能依據 PCB 開發集的正確率宣稱能處理通用文章。

## 四項改動

1. [常駐索引](../../../src/documa/collections/answer_index.py) 在建置時準備唯一事實及別名對應。每題呼叫 `ask` 都重新解析，不保存問句答案，也不共用長交易。
2. 用作者明示的雙語對照、又稱、縮寫與變數定義擴充該文件的詞彙。跨語查詢可循「譯名 → 英文字段 → 符號 → 數值」取證。相鄰出現的詞不能直接視為同義。
3. 以同一文件的多個區塊核對定義、數值和單位。問上游原因時只串接方向一致且中間詞一致的兩段明示因果。跨文件、歧義、循環或缺少必要欄位時拒答。英文敘述另用[句子倒排索引](../../../src/documa/collections/_answer_prose.py)，以必要詞交集、語序和答案種類限制候選。此方法仍會誤判語意。
4. 先[凍結程式及評分器](../../../benchmarks/answer_index/live-freeze.json)，再跑外部自然問題與結構化補充測試。未依盲測內容調整規則。

### 即時性與限制

[版本檢查](../../../src/documa/collections/_answer_revision.py) 只在符合條件的 Windows 單檔資料庫啟用。在已驗證的 SQLite 讀取交易裡保存前兩頁的基準位元組，確認 DELETE journal、檔頭格式和第二頁的容器識別。後續使用保留的檔案控制代碼，每題重新讀取並比對這兩頁，包含 [SQLite 檔案變更計數器](https://www.sqlite.org/fileformat2.html#file_change_counter) 與容器世代。從未直接解讀新頁面來發布答案。位元組不同或短讀就改走 SQLite 交易核對，世代不合回 `stale_index`。這個策略依賴正常 SQLite 提交和本機檔案語義。

檔案控制代碼允許其他程序寫入，開啟期間在 Windows 上可能阻止更名、刪檔或替換整個檔案。請在搬移前結束 FactIndex 及 store 的 context。非 Windows、WAL、未符合預期的頁面配置或 `live_probe=False` 都使用原交易核對。網路磁碟、特殊檔案系統、手動覆寫檔案與破壞性復原未驗證，請選用 `live_probe=False`。測試涵蓋其他程序刪除文件、更新、回滾、僅變更搜尋世代、WAL 回退及多執行緒讀取。索引目前仍需在更新後重建。

## PCB 速度測試

Windows x64、Python 3.10.10、SQLite 3.39.4。40 份既有文件、22,273 個來源區塊、390 個鍵、503 筆事實及額外句子索引。標準 JSON 回放建置約 2.00 秒，查詢時間不含這筆一次性成本。

| 場景 | p50 基準 → 新版，ms | p50 倍率 | p95 基準 → 新版，ms | p95 倍率 | 成對 ≥100× |
| --- | ---: | ---: | ---: | ---: | ---: |
| 逐題交錯，全部 | 3.0249 → 0.0439 | 68.90 | 54.0547 → 0.1083 | 499.12 | 549/1,320 |
| 逐題交錯，僅有答案 | 4.4219 → 0.0459 | 96.44 | 59.2074 → 0.1167 | 507.35 | 488/960 |
| 連續獨立請求，逐輪交換順序 | 3.0152 → 0.0162 | 186.12 | 53.0089 → 0.0436 | 1,215.80 | 904/1,320 |
| 停用快速版本檢查，逐題交錯，5 輪 | 3.2494 → 0.2412 | 13.47 | 52.3632 → 0.4315 | 121.35 | 40/330 |

前 3 列各 20 輪，兩路皆答對 48 題並正確拒答 18 題。基準沿用原有 FTS5 取齊詞組命中，按文件回讀並現場套用規則。倍率用兩路相同分位數相除，與第二版的版本間加速倍率不同。逐題交錯會在每次請求後驗證引文，逐輪交換在每串請求結束後驗證。驗證均在計時之外。連續請求仍逐一呼叫 `ask`，每題有獨立的版本讀取、計時與序列化。兩者的差異說明結果對工作負載及執行順序敏感。

[標準 JSON 數據](../../../benchmarks/answer_index/pcb-live-results.json) · [強制完整交易核對](../../../benchmarks/answer_index/pcb-live-sqlite-check.json) · [選用 orjson 對照](../../../benchmarks/answer_index/pcb-live-orjson.json)。兩路都改用 orjson 3.11.3 時，全部題目的交錯中位倍率 79.25，僅有答案為 122.46，逐輪方式為 218.07。產品不要求安裝 orjson。

## 盲測一　外部自然問答

採用 Stanford [SQuAD 2.0](https://rajpurkar.github.io/SQuAD-explorer/) 公開 dev 全集（[原始檔](https://rajpurkar.github.io/SQuAD-explorer/dataset/dev-v2.0.json)，[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)）。35 個主題、1,204 個指定段落、11,873 道既有英文問題，含歷史、地理、政治制度和物理等。使用完整公開驗證集，未取得官方隱藏測試集。索引只看到段落和流水號，每題只能看指定段落。使用既有標註，不把未回答的題目刪掉。答案必須正規化後相符，且引文位置涵蓋標答原文。此為附引文的嚴格評分，未使用官方排行榜分數。

| 真實狀態 | 總數 | 正確 | 錯答 | 漏答 | 正確率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 有答案 | 5,928 | 116 | 24 | 5,788 | 1.96% |
| 無答案 | 5,945 | 5,924 | 21 | — | 99.65% |

實際回答 161 題，答對 116 題，精確率 72.05%。整體 50.87%，全部回答不知道就有 50.07%。5,079 題漏答落在未支援的問法，681 題找不到對應事實，28 題遇到衝突。拒答率無法單獨代表可靠性。

[盲測回條](../../../benchmarks/answer_index/squad-blind-results.json) · [相同預測的配對回放](../../../benchmarks/answer_index/squad-paired.json)。盲測後再以指定單段直接讀取 IR、現場抽取為對照，避免把整庫 FTS 耗時算到已指定段落的查詢。兩路輸出逐題一致，排除隨重建改變的集合世代後，預測雜湊與第一次完全相同。全題 p50 為 0.4394 → 0.0449 ms，9.79 倍。答對的 116 題 p50 為 0.4767 → 0.0695 ms，6.86 倍，p95 為 7.01 倍。沒有一對達 100 倍。

## 盲測二　結構化補充試驗

[資料轉換和題型](../../../benchmarks/answer_index/structured.py) 與 [評分回條](../../../benchmarks/answer_index/structured-blind-results.json)。固定種子從本機 scikit-learn 的 iris、wine、linnerud exercise 各抽 20 筆未用於開發的數據，轉為雙語欄位文件。每筆 4 題可答、2 題無法支持。問句由測試程式產生，屬受控補充測試，不能當作獨立作者出的自然問題。

| 領域 | 有答案答對 | 正確拒答 |
| --- | ---: | ---: |
| 鳶尾花量測 | 80/80 | 40/40 |
| 葡萄酒成分 | 60/80 | 40/40 |
| 運動紀錄 | 60/80 | 40/40 |
| 合計 | 200/240 | 120/120 |

漏答 40 題，實際回答的 200 題未出現錯答。由於同一問法重複 20 次，這組結果無法推估未見問法的錯答率。

## 重現與稽核

[評分器](../../../benchmarks/answer_index/blind.py) 在所有預測完成後才比較標答，另有 [配對重播器](../../../benchmarks/answer_index/paired_holdout.py)。測試程序阻擋網路連線、外部程序、常用模型套件和 Documa 向量入口。各回條中受監測呼叫嘗試為零。範圍包含原文 IR 建索引與問答，不含外部 PDF 解析或宿主。原始資料及模型均未加入專案。重現需要既有 PCB 快照、Stanford 檔案和對應 scikit-learn 版本中的 CSV。以下命令從工作區根目錄執行，請使用新的輸出檔名。

```powershell
$env:PYTHONPATH = 'src'
$env:PYTHONIOENCODING = 'utf-8'
$manifest = 'benchmarks/answer_index/live-freeze.json'
$squad = 'build/answer-index/blind/dev-v2.0.json'
$csv = 'D:/Python310/lib/site-packages/sklearn/datasets/data'
python -m benchmarks.answer_index.replay build/collection-store/final-pcb-snapshot.documa.sqlite3 --rounds 20 --single-only --output build/answer-index/recheck-live.json
python -m benchmarks.answer_index.blind squad $manifest --input $squad --output build/answer-index/recheck-natural.json
python -m benchmarks.answer_index.blind structured $manifest --input $csv --output build/answer-index/recheck-structured.json
python -m benchmarks.answer_index.paired_holdout $squad build/answer-index/recheck-pairs.json
```

後續若針對這批錯題改動規則，應以另一批未見文章與題目重新盲測。保留目前的回條和程式雜湊供比較。
