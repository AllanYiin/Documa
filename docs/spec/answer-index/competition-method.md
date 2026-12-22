# 第七版　固定候選集合的排序與證據查核

本版新增 [CompetitionIndex](../../../src/documa/collections/competition_index.py)，沿用第六版的原文位置、文件範圍、世代檢查與精確事實優先路徑。它是選用的 Python 介面，需重新編譯本版的 Rust `_intervals`。預設搜尋不會自動切換。建置和查詢不呼叫 LLM，不使用語意向量。

## 排序與成本

同一份原文、同一題的兩個版本共用相同端點參數、倒排、候選預算與區間生成方法。評測器逐題核對所有候選的來源位置是否相同，包含重複數量。第一名命中與最終有引文的正確回答分開統計。

1. 第六版用 85 棵二元分類樹逐一評分。第七版的[初篩與重排](../../../native/intervals/src/competition.rs)以題目為群組訓練 LambdaRank，初篩每個候選用 12 棵樹。同題內的競爭片段互為負例。
2. 有候選時，取候選量的四分之一向下取整，最少一個、最多 16 個。只對這批片段計算第六版的絕對分數和 80 棵重排樹。其餘片段仍可在候選診斷中查到。被初篩排到後面的正解不會有第二次進入第一名的機會。
3. 同句候選共用問題詞和原文詞的對齊結果。重排另看答案外部的實體和動作、焦點距離、同子句的順序、名稱邊界、問題文字重複及其他位置的相同答案。模型輸入不含題號、文件 ID 或題目到答案的查表資料。
4. 成本分開報告。若候選數為 N、重排數為 K，排序樹評估次數由 85N 變為 12N + 165K。這不包含端點、特徵或支持度的計算。另計整個原生 infer 的時間，及包含版本核對與 UTF-8 JSON 的獨立 ask 時間。小候選集合可能更慢。

## 證據支持度

重排只回答哪個片段相對較好。另一組樹估計第一名是否足以作答，分別比較重疊片段、不相交的異答、不同句子的異答及其他位置的同答。分數差是決策依據，沒有校準成答對機率。

已配對動作的否定方向相反、把假設當成已實現的事件、缺少數字或非動詞線索時，採保守拒答。同一文件若存在其他候選，填入的值不同且兩側詞序完全相同，也拒絕選邊。多文件高分答案互斥時沿用原衝突處理。這些都是局部詞彙與子句檢查，無法涵蓋所有指代、跨句推論或語意矛盾。

[離線擬合](../../../benchmarks/answer_index/train_competition.py)沿用先前的 SQuAD 2.0 train 文章分割。前 210 篇 fit 曾用於第六版端點，後 53 篇訓練初篩，這 53 篇加上 gate 的前 30 篇訓練重排。剩下 39 篇 gate 只用於支持度，另用 42 篇 calibrate 對有候選的不可答題取第 90 百分位門檻。這是開發資料上的校準目標，不保證跨領域拒答率。詞頻與詞彙關聯統計沿用先前版本。LightGBM 只在擬合時使用。

## 盲測與重現

先保存[凍結清單](../../../benchmarks/answer_index/competition-freeze.json)，再開啟六份測試封存。模型、程式與評分規則在盲測後保持不變。舊版凍結清單不修改，重現當時的第六版可使用 Git 提交 `3b95b1e`，本版調整了共用的 Rust 註冊和 Python 類別載入。

- [MRQA 2019](https://github.com/mrqa/MRQA-Shared-Task-2019#out-of-domain) 的 [DROP](https://s3.us-east-2.amazonaws.com/mrqa/release/v2/dev/DROP.jsonl.gz)、[DuoRC](https://s3.us-east-2.amazonaws.com/mrqa/release/v2/dev/DuoRC.ParaphraseRC.jsonl.gz)、[RACE](https://s3.us-east-2.amazonaws.com/mrqa/release/v2/dev/RACE.jsonl.gz)、[RelationExtraction](https://s3.us-east-2.amazonaws.com/mrqa/release/v2/dev/RelationExtraction.jsonl.gz)、[TextbookQA](https://s3.us-east-2.amazonaws.com/mrqa/release/v2/dev/TextbookQA.jsonl.gz) 均為抽取式可答題。這些資料上的拒答代表漏答。
- [QASPER test v0.3](https://qasper-dataset.s3.us-west-2.amazonaws.com/qasper-test-and-evaluator-v0.3.tgz) 用標題、摘要和全文段落，不讀圖像。全部預測固定後才按人工標註選入一致不可答題及每名標註者都給單一抽取片段且能對到原文的題目。不拿混合標註、自由作答、多片段或無法定位的題目冒充不可答題。
- [SQuAD 2.0 dev](https://rajpurkar.github.io/SQuAD-explorer/) 已揭露，只作重播。文字 EM 與詞級 F1 採固定拒答門檻，與另加引文核對的本機分數分列。開發集重播無法取得官方隱藏測試集排名。

新資料排除與既有開發及評測資料正規化後完全相同的段落和問句，未排除所有同義改寫。評測輸入僅有問題和對應的文件 ID。拒答須明確回覆不知道，技術錯誤保留在分母中。每題隨機交換兩版執行順序，計時含本機獨立呼叫與序列化，不含打包、一次性建置、離線驗證、MCP 或宿主。兩版同題答對且原文引文相符才列入正確回答速度。倍率取兩版相同分位數之比，另計逐題達百倍的數量。

從原始碼工作區執行，將新封存按下載檔名放在 `build/answer-index/v7`。排重須具備[第六版](interval-method.md)所列的既有資料。執行前先結束載入舊擴充的程序。重播不需擬合。若另行擬合，請使用獨立目錄並重新核對參數雜湊。

```powershell
$env:PYTHONPATH = 'src'
$env:PYTHONUTF8 = '1'
$folder = 'build/answer-index/v7'
$seal = 'benchmarks/answer_index/competition-freeze.json'
cargo build --release --locked --manifest-path native/intervals/Cargo.toml --target-dir "$folder/target"
Copy-Item -LiteralPath "$folder/target/release/_intervals.dll" -Destination src/documa/collections/_intervals.pyd
python -m pytest -q tests/test_competition_index.py tests/test_interval_index.py
python -m benchmarks.answer_index.evaluate_competition squad $folder $seal --output "$folder/squad-replay.json"
python -m benchmarks.answer_index.evaluate_competition blind $folder $seal --output "$folder/cross-domain-replay.json"
python -m benchmarks.answer_index.competition_audit $folder "$folder/matched-coverage.json"
```

若要從原始開發資料擬合決策樹，使用 NumPy、LightGBM 4.6.0 與本機 Rust `_reading_native` 評分器。執行 `python -m benchmarks.answer_index.train_competition build/answer-index/v4 build/answer-index/v7`。輸出留在建置目錄，未覆寫套件內凍結參數。原始碼套件需保留 [reading_profile.NOTICE](../../../src/documa/collections/reading_profile.NOTICE)。
