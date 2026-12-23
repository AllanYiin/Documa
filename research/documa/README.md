# Documa 的九篇論文索引與整合評估

**第一個值得做的實驗是把問題拆成可查證的要件，記錄每個要件找過哪些段落、還缺什麼，以及最終引文在哪裡。** 文件端以 LineageRAG、DocNavRAG、GraphRAGProv 為主。程式端先採 FastCode 的成本資訊和 RepoAtlas 的更新時機。兩端都能沿用 Documa 的原文回讀與版本檢查。

此評估以本機九份 PDF 和目前工作樹為準。文中實驗數字來自作者，只有「本機查詢」和「驗收」列出本次執行結果。整合方式均為建議，尚未改動產品。

## 文件索引

[單檔 Collection](papers.documa.sqlite3) · [來源雜湊與 70 個引文位置](index.json) · [九題原始排名](probes.json) · [回放程式](replay.py)

| 論文原件 | PDF 頁數 | Collection 文件 ID | 可取用的設計 |
|---|---:|---|---|
| [CAGE](../papers/CAGE_Cognitive%20Attribution%20Graphs%20for%20Faithful%20Inline%20Citation%20Generation%20in%20Long-Form%20Question%20Answering.pdf) | 17 | `doc-ae4636a018e99d7c` | 每項主張可用的引文與拒答 |
| [DocNavRAG](../papers/DocNavRAGDocument-Structured%20Graph%20RAG%20with%20Stateful%20Evidence%20Construction%20for%20Complex%20Document%20Question%20Answering.pdf) | 18 | `doc-a9ae75e633baa3b8` | 記錄查證進度，限定可用證據 |
| [FastCode](../papers/FastCode_Fast%20and%20Cost-Efficient%20Code%20Understanding%20and%20Reasoning.pdf) | 14 | `doc-4a84902c9ba98056` | 先查符號與讀取成本 |
| [FeatLens](../papers/FeatLens_Feature-Guided%20Dependency%20Retrieval%20for%20Repository-Level%20Code%20Generation.pdf) | 22 | `doc-4da8c85435139a85` | 局部依賴重排與關鍵介面保留 |
| [GraphRAGProv](../papers/GraphRAGProv_GraphRAG%20Meets%20How-Provenance.pdf) | 4 | `doc-4a353a6739a0d8e2` | 區分共同證據、替代來源 |
| [LineageRAG](../papers/LineageRAG_Harnessing%20GraphRAG%20by%20Constructing%20Evidence%20Lineages%20with%20Source%20Grounding.pdf) | 8 | `doc-198c88a9783913ef` | 按問題要件保留檢索與原文的對應 |
| [PILAR](../papers/PILAR.pdf) | 25 | `doc-23e417c419e1adb7` | 頁面、表頭及條件一起回讀 |
| [RepoAtlas](../papers/RepoAtlas_Guiding%20Coding%20Agents%20via%20Evolving%20Multimodal%20Repository%20Views.pdf) | 9 | `doc-df175e5aabdadb6d` | 依編輯與測試狀態更新局部圖 |
| [TRACE](../papers/TRACE_Traversal%20Retrieval-Augmented%20Chain%20of%20Evidence%20for%20Document%20Understanding.pdf) | 20 | `doc-82b75d829d180af0` | 有條件地跨頁補查 |

9 份 PDF 共 137 頁，3,608 個索引區塊。主題索引記錄 26,414 次詞項出現，辨識到的顯式引用連結為 0，不能用它推論論文互引關係。單檔內含原件、Documa IR 和詞彙索引，分享時等同分享論文。建庫未呼叫 LLM 或使用語意向量。區塊 ID 使用這一版的短 ID，頁碼從 PDF 第 1 頁起算。重建後請重新核對 ID 和世代。

## 本機查詢揭露的三個問題

每篇選一個已讀的關鍵段落，在該文件用短詞檢索，要求全詞命中，僅納入正文和附錄的段落、表格，依 `locate_passages` 每次取 3 筆直至查完。問的是「指定段落排第幾」，其他段落也可能有用。4/9 在前三名，3/9 排在更後面，2/9 缺席。下面的補查用到了閱讀所得的線索，屬於定點回放，不能當作未知問題的命中率。

| 論文 | 指定段落 | 初查 | 名次 | 已驗證的補查與名次 |
|---|---|---|---:|---|
| CAGE | `p6_b33` | support graph | 3 | — |
| DocNavRAG | `p18_b4` | state control | 2 | — |
| FastCode | `p4_b48` | cost metric | 1 | — |
| FeatLens | `p13_b10` | expansion | 8 | expansion DevEval → 1 |
| GraphRAGProv | `p3_b8` | complete trace | 1 | — |
| LineageRAG | `p7_b10` | source grounding | 75 | grounding spans order → 1 |
| PILAR | `p7_b11` | gold page | 12 | oracle reranking → 1 |
| RepoAtlas | `p6_para1` | refresh | 未命中 | 限第 6 頁並啟用正規化 → 1 |
| TRACE | `p16_b20` | latency | 未命中 | 同一文件涵蓋全部區域 → 2 |

1. **查詢缺少比較條件。** 例如要核對 LineageRAG 有沒有固定段落順序，`source grounding` 命中 111 個區塊。把「片段、排序」納入查詢後，直接找到作者控制的變因。適合先保留問題中的資料集、方法、指標及條件，再按缺項補查。
2. **表格文字黏連。** RepoAtlas 第 6 頁出現 `refresh58.4`。字面正規化可當線索，但仍須核對欄位與變體。若只找到數字，不應自動指派欄名。
3. **章節分類會擋住正確證據。** TRACE 附錄 F 的成本分析在 `References > Page 16` 下。[區域分類](../../src/documa/core/doc_regions.py)會檢查整條標題路徑，[段落查詢](../../src/documa/collections/passages.py)則限制區域。建議測試能否依最近的可信附錄標題重設範圍，保留真正書目作為負例。在此之前，若一般查詢為空，顯式放寬區域後逐塊查證，保留原文件範圍。

## 優先整合到文件問答

### 1　LineageRAG 從問題要件追到原文

同一段可能對應多個要件。作者用語言模型分解問題，保留各要件的候選名次，優先補足未覆蓋的事實。MuSiQue 1,000 題消融中，保持段落和順序相同，附上對應原文後，R@5 維持 76.53，完全匹配率 EM 從 36.50 升到 42.70。另抽查 500 個片段，只有 420 個被判為完整支持。原系統用模型及向量，查詢 token 是 HippoRAG 2 的 2.40 倍。見第 3–7 頁 `p3_b2`、`p3_b13`、`p4_b1`、`p4_b12`、`p4_b18`、`p5_para3`、`p6_b2`、`p7_b9`、`p7_b10`、`p7_b18`。

**建議**　從使用者明列的子題、既有比較規則或批次 `question_id` 開始。保留每個要件的候選名次、文件、世代、區塊和原文字元範圍。同一段只回傳一次，各要件引用它。未知的問題結構保持未解析。先固定候選做對照，確認證據對應本身的價值。

### 2　DocNavRAG 讓補查能接續前一步

它把定位、沿階層移動、橫向擴展和取回原文分成四種操作。狀態包括已取證段落、候選、缺項及目前焦點。附錄把允許導航紀錄直接進答案和取消狀態控制分開測試，四組任務的正確性都下降。作者也指出這套方法依賴可復原的文件結構，並有額外模型成本。見第 4–6、8–9、15、18 頁 `p4_b31`、`p5_b30`、`p6_b9`、`p8_b63`、`p9_b3`、`p15_b2`、`p18_b2`、`p18_b4`、`p18_para1`。

**建議**　沿用[批次搜尋與回讀](../../src/documa/interfaces/tools.py)，在同一世代只記 ID、上次範圍、未完成要件與剩餘預算。標題、主題鄰居及搜尋摘要只用來定位。取回原文才可進入引文集合。世代變動、預算用完或無新證據時分別回報原因。優先解決本次 TRACE 暴露的章節誤判。

### 3　GraphRAGProv 把推導過程留給查核者

同一事實在兩處出現，應保留兩個來源。推導某個答案時，有些條件缺一不可，有些來源可互相替代。作者的 400 例中有 311 例可完整回溯，但建圖和查詢時可見指定支持段落、標準答案與推理證據。有一例正確定位了描述電影國籍的字詞，卻錯套到導演身上。見第 2–4 頁 `p2_b2`、`p2_b3`、`p2_b12`、`p3_b8`、`p4_b5`。

**建議**　[FactIndex](../../src/documa/collections/answer_index.py) 已有別名、第二引文和計算推導，但相同值用 `setdefault` 留一筆。先在選用的查核輸出保存同值不同來源，區分「全部必要」與「任一足夠」。不引進 RDF、SPARQL 或自動抽取三元組。位置、算式和語意支持分別判定，衝突保留未知。

**一個能直接拿來驗收的例子**　詢問「LineageRAG 提高 EM 是否因為找回更多段落？」時，先限定 MuSiQue 的移除原文標註實驗。`p5_para3` 說明控制條件，`p6_b2` 給出相同的 R@5，`p7_b10` 給出 EM 變化與段落順序。這三處共同支持「在這個消融中，段落沒換，讀者得到額外的原文對應」。若只讀到摘要，無法排除檢索改善的影響。也不能把這個結論套到所有基線。

## 程式圖譜的優先順序

### 4　FastCode 先估讀取成本，再選擇原始碼

候選先提供來源、簽名、關係和行數，再決定讀取內容。原方法含向量和模型自評信心。作者在 SWE-QA 三個 repo 的子集上報告，單獨移除成本控制下降 0.92%，連同探索及查詢擴展一起移除下降 5.06%。無法把整體效益歸給單一機制。見第 3–5、7–8 頁 `p3_b12`、`p4_b48`、`p5_b3`、`p5_b10`、`p7_b24`、`p8_b71`、`p8_b72`。

**建議**　[compact_code_context](../../src/documa/codegraph/compact.py) 已有 `map`、`proof`、範圍及 token 上限。先量測補上命中原因、尚未讀取的行數和已讀區間後，能否少讀重複正文。用新覆蓋的必要符號或測試代替模型信心，連續沒有新資訊就停止。簡單精確符號查詢保留現行路徑。

### 5　RepoAtlas 依工作狀態更新局部圖

在同一份全庫圖上，用節點與邊的預算選出連通區域。定位時看跨檔關係，修改後聚焦變動區。SWE-bench Verified 的預設消融中，完整方案解題率 63.1%，不刷新 58.4%，每次呼叫都刷新 51.0%。作者的失敗案例也顯示，靜態圖漏掉執行時註冊的依賴時，反覆縮小範圍會持續走錯方向。見第 3–7 頁 `p3_b8`、`p4_b95`、`p5_b2`、`p5_b7`、`p6_para1`、`p6_b14`、`p7_b97`。

在另一組 LocBench 測試中，固定節點預算後，RepoAtlas 的檔案定位 FA@3 為 0.336，固定跳數擴展為 0.256（第 6 頁 `p6_b21`）。可將局部選點和刷新策略分開驗證。

**建議**　以 [CodeGraphSnapshot](../../src/documa/codegraph/service.py) 做同版導航。焦點、變更檔或失敗測試改變時重新選取局部範圍，回傳新增及移除的 ID。真的改了原始碼就走既有失效檢查與同步。不能用重選局部範圍掩蓋舊版本。保留全庫詞彙搜尋出口。只試文字輸出，圖形介面與多模態渲染不在本階段範圍。

### 6　FeatLens 適合做有條件的排序實驗

原設計已知目標函式，從特徵、同檔及相似簽名找種子，沿呼叫等關係擴展，再用 Personalized PageRank 等方法排序。DevEval 的依賴召回率從種子 0.491 上升至展開後 0.655，取前 15 筆後回落至 0.527。Boto 案例中必要的 `put_item` 介面被刪掉。線上檢索零 LLM 呼叫仍依賴預先產生的描述與向量。見第 6–7、9、12–16 頁 `p6_b11`、`p6_b15`、`p7_b12`、`p9_b15`、`p12_b7`、`p13_b10`、`p14_b14`、`p15_b74`、`p16_b2`、`p16_b10`。

**建議**　保留[現有詞彙排序](../../src/documa/codegraph/search.py)，只在已知目標符號或 diff 時增加小範圍結構重排。以簽名、匯入、直接呼叫和實測失敗點為種子，為必要的介面保留名額。分別測量擴展前、擴展後和截斷後的召回率。不要把不確定邊提升為已確認的呼叫。

## 另外三篇的適用邊界

### 7　PILAR 先採頁面證據與流失診斷

遇到表格或圖說，最小可解讀單位可能包含儲存格、表頭、單位和例外條件。M3DocVQA 的對照中，換成標準答案所在頁的文字，EM 從 33.6 增至 42.4，再加鄰頁沒有增加。中間消融差異未各自達統計顯著，視覺斷言的效用取決於過濾條件。見第 5、7–8、16、22、25 頁 `p5_b13`、`p7_b7`、`p7_b8`、`p7_b11`、`p8_b18`、`p16_b8`、`p22_b9`、`p25_b6`。

**建議**　先把「初篩沒找到、重排被擠掉、回傳時被截斷、最後選錯」分開記錄。再沿用[表格與原文字元查核](../../src/documa/interfaces/citation_fragments.py)，只補必要表頭或註解。欄位污染時標為不確定，保留原頁。暫緩預設視覺模型、跨文件自動實體合併和無條件補鄰頁。

### 8　CAGE 用於逐項主張的引用檢查

作者先建立答案要點及其支持文件，再由第二個模型生成答案。ASQA、Qwen-2.5-1.5B 的消融保留相同文件但移除支持圖，TRUST 從 69.91 降到 52.60。作者也指出第一階段平均有 15.42% 案例未保留支持證據。見第 2–3、6、8 頁 `p2_b3`、`sec_0162`、`p3_b97`、`p6_b33`、`p8_para1`。

**建議**　先做宿主端選用檢查。每項主張列出實際引用的片段，沒有對應來源就標示缺口，保留重新檢索途徑。現有 [verify_citations](../../src/documa/interfaces/citation.py) 只檢查區塊和頁碼。規則可驗證引用存在、字面一致和數值條件，不能單靠這些資訊證明自然語言推論正確。暫緩訓練兩個模型。

### 9　TRACE 只採有條件的跨頁補查

TRACE 同時走相鄰頁和視覺向量相似頁，分別記錄全局已採納頁和各子題排除頁。M5BookVQA 章節範圍的消融中，移除實體鄰接後正確率從 84.57 降至 74.50。作者另以 30 題對照 MoLoRAG，延遲約 4 倍，VLM 呼叫約 10 倍。見第 5、8、16 頁 `p5_b42`、`p5_b44`、`p5_b51`、`p5_b53`、`p5_b55`、`p8_table2`、`p16_b3`、`p16_b20`。

**建議**　只在續表、句段中斷、明示圖表編號或缺少限定條件時擴展，從一頁或一條明示參照開始。保留已讀位置，單一子題的排除決定不影響其他子題。與 PILAR 對照可見，值得提供翻頁能力，但每次固定加鄰頁可能擠掉必要證據。

## 如何決定是否採用

[Documa 第七版回放](../../docs/spec/answer-index/competition-results.md)中，8,330 道可答題有 5,369 題的正解進入候選，只有 1,672 題排第一。有作答時的精確率從 56.35% 降至 53.76%。因此優先測試相同候選及相同作答量下的正確性。以下都是待驗證的改動。

| 順序 | 對照與資料 | 必須同時觀察 |
|---|---|---|
| 先處理檢索漏失 | 以本頁 9 題重現，另留未讀文件。加入附錄、真書目、表格黏字、相鄰頁無關等負例 | 正確區塊前 3 名命中、錯引書目、跨文件誤接、p95 延遲 |
| 再做要件與引文 | 固定候選、順序和回覆長度，分別增加要件紀錄、原文標記、缺項補查。測同值多來源、異版衝突和不可答 | 全部必要條件覆蓋、固定作答量精確率、錯答與拒答、回傳 tokens |
| 程式圖另行配對 | 同一 commit 和任務，對照現行 map/proof、加入成本、按需更新，再加局部重排。包含動態依賴與改檔失效 | 必要介面召回、首個正確檔案名次、重讀量、過期原文、整輪 tokens 與 p95 |

上述本機改寫均以建索引及查詢零 LLM 呼叫、零語意向量為前提。回傳給宿主的文字仍會占用上下文。論文中的模型結果無法直接換算成本機加速或 token 節省幅度。[既有 CodeGraph 量測](../../docs/spec/codegraph-latency.md)也需分開比較固定快照導航與即時驗證。

## 使用與驗收

單檔索引由 Git LFS 管理。若簽出後只看到指標檔，請在已安裝 Git LFS 且可取得遠端物件的環境執行 `git lfs pull --include="research/documa/papers.documa.sqlite3"`。

在專案根目錄使用目前原始碼。已安裝的舊版 CLI 或 MCP 若只有 `store_dir`，請用以下 `--store-path` 入口。

```powershell
$env:PYTHONPATH = 'src'
$s = 'research/documa/papers.documa.sqlite3'
python -m documa.cli inspect-store --store-path $s
python -m documa.cli search-collection --store-path $s --query 'LineageRAG' --group-by-document
python -m documa.cli read-blocks doc-198c88a9783913ef --store-path $s --id p7_b10
python -m documa.cli search-collection --store-path $s --document-id doc-82b75d829d180af0 --query latency --limit 3
python research/documa/replay.py
```

本次比較 Documa 的 Rust PDF 與 PyMuPDF 輸出後，採 PyMuPDF adapter 搭配 ngram。以 CAGE 為例，整理空白後超過 300 字元的頁面區塊從 31 個增至 66 個，方便閱讀長段。這個觀察只代表本批文件。部分換行仍會黏字，表格也可能被判為段落。閱讀涵蓋各篇的研究問題、主要方法、實驗、限制及相關附錄，沒有逐字校對每個圖表和參考條目。

建庫已檢查 SQLite 完整性、外鍵、每頁非空、九份原件 SHA-256、完整 IR 往返，以及每篇以簡稱搜尋後回讀。70 個定位點均核對區塊、頁碼和原文字元位置。`index.json` 內 `block_id` 用於回讀，`source_block_id` 和左閉右開的字元範圍用於查核。回放程式檢查此版單檔、內嵌原件、定位點和九題排名，資料更新後需重新產生對應清單。更新及搬移方式見[單檔 Collection 指南](../../docs/documa/collection-store.md)。
