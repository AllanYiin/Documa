# LingXi Lexicon Studio

在本機維護 LingXi 主詞典、多領域自訂辭典、情感詞典與分詞訓練資料。可使用 Windows 桌面版或瀏覽器版。

## Windows 桌面版

1. 執行 `LingXi-Lexicon-Studio-0.1.3-windows-x64-setup.exe`，選擇程式安裝位置。
2. 選擇獨立的 `.lingxi` 資料目錄。預設是 `%USERPROFILE%\.lingxi`，可指定其他磁碟和路徑。
3. 安裝程式會在資料目錄自動放入隨附的主詞典。若該位置已有 `Dict.json`，會保留既有檔案。
4. 從開始功能表開啟 **LingXi Lexicon Studio**，按「匯入 Dict」直接開啟 `.lingxi/dictionaries/main/Dict.json`。

```text
.lingxi/
├── dictionaries/
│   ├── main/Dict.json             # 主詞典的固定來源檔
│   ├── custom/                    # 領域自訂辭典 JSON
│   └── affect/emotion-lexicon.json # 情感詞典
├── corpora/                       # 分詞訓練資料與詞頻語料 TXT
├── revisions/                     # 數字樣板及單位表修訂
├── state/frequency.json           # 執行詞頻初始化後建立
└── exports/                       # 匯出檔案的預設資料夾
```

自訂辭典、情感詞典和訓練資料的開啟及另存對話框會從對應的資料夾開始。用「檔案 → 開啟 .lingxi 資料目錄」可查看檔案。一般編輯會儲存到開啟的詞典。數字樣板及單位表的變更和後續編輯沿用另存修訂流程，保存在 `revisions/`，也可從介面匯出 JSON。安裝或解除安裝會保留 `.lingxi` 內既有的詞典、語料和修訂。要改用另一份資料目錄，可重新執行安裝程式並指向該目錄。

桌面版包含執行環境、WASM、分詞 CLI、轉換器、主詞典與核准模型。主詞典的 JSON 編輯來源位於 `.lingxi`，分詞器的內建編譯模型位於安裝目錄的 `models/`。可將自己的訓練語料放入 `corpora/`。

### 桌面版批次作業

在程式安裝目錄執行。首次建立詞頻狀態可用：

```powershell
.\LingXi-Frequency.cmd --bootstrap-existing
```

詞頻批次預設讀取主詞典、`state/frequency.json` 與 `corpora/` 下的 `trident-traindata-ckip.txt`、`news-ckip.txt`、`ptt-ckip.txt`。也可用 `--corpus <path>` 指定其他 CKIP 切分檔案。情感遷移可用 `LingXi-MigrateEmotions.cmd --output <新檔路徑>`。

### 重新建置安裝包

在 Windows x64 安裝 Inno Setup 6.3 以上版本，並於 `apps/dict-editor` 執行下列命令。另有預先建置的 CLI 和 WASM 時，可執行 `npm run package:windows` 直接打包。

```powershell
.\desktop\build-windows.ps1 -RebuildRuntime
```

建置從專案根目錄的 `.corpus-work/legacy-ckip-canonical-v3/model/Dict.json` 取得安裝包的預設主詞典，並檢查 Electron 發行檔和三份核准模型的雜湊。安裝程式與 SHA-256 位於 `dist/lexicon-studio/`。

## 啟動瀏覽器版

```powershell
cd apps\dict-editor
npm run dev
```

接著開啟 `http://127.0.0.1:4173`。

## 支援功能

- 開啟、驗證、搜尋與分頁顯示大型 `Dict.json`
- 內建詞典的詞頻唯讀並由批次作業維護；情感資料不再寫回 `Dict.json`
- 以可搜尋、分頁的表格維護自訂辭典，支援匯入專業詞文字檔
- 以家族樹狀多選器維護情感詞，並依家族、細標籤、極性、未標註或待確認篩選
- 複選刪除、批次標記為 `unknown`、清除篩選
- 全域詞語字串代換，執行前顯示影響筆數與衝突
- 以數字樣板預覽及整併主詞典或自訂辭典，提供排除整併、推論排除、撤銷與另存修訂
- 用單位表登錄重量、長度與體積單位，自動辨識數字接單位
- Chromium 瀏覽器可直接寫回已授權檔案；其他瀏覽器下載新檔
- 訓練資料 TXT 的隨機瀏覽、查詢、代換、刪除與潛在新詞匯出

## 數字規則分頁

樣板 `@num樓` 可選地方詞（Nc），例如將 `10樓`、`一樓` 辨識為地方詞。

在上方選擇「數字規則」，再切換主詞典或自訂辭典。可直接搜尋已儲存的 @num 樣板，新增或修改樣板文字與詞性，切換啟用狀態，或確認後刪除。修改樣板文字時，這條規則的推論排除會跟著改名。編輯完成會自動儲存詞典修訂。

「整併與排除設定」會開啟所選詞典的整併工具。要用樣板取代現存詞條，請先在該工具預覽並確認整併範圍。

## 數字樣板整併

桌面版已包含 WASM。若從原始碼啟動瀏覽器版，首次使用前從本目錄執行 `npm run build:wasm`。它使用 Rust 的 `wasm32-unknown-unknown` 目標與 `wasm-pack` 建置共用匹配器，並同步到工作台的靜態目錄。若已建置，但開著的工作台回報無法載入 `/wasm/lingxi_wasm.js`，在本目錄執行 `npm run stage:wasm`，再回到畫面重試預覽。

若 `wasm-pack` 無法寫入工具快取，可從專案根目錄使用與 `Cargo.lock` 中 `wasm-bindgen` 同版本的 CLI：

```powershell
cargo build --release --locked -p lingxi-wasm --target wasm32-unknown-unknown
wasm-bindgen --target web --out-dir crates/lingxi-wasm/pkg target/wasm32-unknown-unknown/release/lingxi_wasm.wasm
npm --prefix apps/dict-editor run stage:wasm
```

1. 開啟主詞典或自訂辭典，點「數字樣板整併」。
2. 輸入 `@num` 按 Enter 插入整顆標籤，再輸入 `個`。也可直接輸入 `@num個` 後按 Enter。選擇詞性並點「預覽符合詞」。
3. 核對選取的詞。預覽逐詞比對，所以 `一個人` 和 `三個月` 不會出現在 `@num個` 的結果。詞性不同，或帶有專名、情感、附加欄位的詞，預設保留。
4. 勾選的詞條會在本次整併時改由樣板代表。取消勾選只影響本次。「排除整併」會保留原詞條，後續預覽也會將它列為排除。若要保護 `百年好合` 的詞界，在「樣板與排除設定」新增推論排除，再勾選「保留為完整詞」。要保留成一個詞時，請先讓詞典有該完整詞條。
5. 有勾選詞條時，點「整併後儲存」。只新增樣板時，點「存入詞典」。例如已經有 `[@number]名`，仍可用 `第@num名` 將 `第[@number]名` 一併存入詞典。兩個按鈕都會自動儲存修訂，套用後可在同一面板撤銷。

修改排除設定或套用整併後，畫面會保留符合詞清單。已整併的詞會標示「已整併」。若在「樣板與排除設定」切換目前詞典的「數字範圍」，舊清單會保留，重跑預覽後再套用新的範圍。選「僅整數」可接受 `1,234`，選「整數與小數」也可接受 `1,234.5`。

修訂 JSON 由工作台存到專案的 `.corpus-work/dict-editor-revisions/`，重新開啟同一份來源詞典即可接續編輯。原始詞典可供回復。若頁面顯示「修訂已儲存於此瀏覽器」，工作台會在瀏覽器保存修訂，啟動支援修訂的新版本服務後可重新開啟來源詞典同步。需要獨立檔案時，可用「樣板與排除設定」中的「匯出修訂 JSON」。

`@num名` 和 `第@num名` 接受整數及逗號千分位，例如 `1,234名` 和 `第1,234名`。含小數的寫法不會列入預覽。推論時，`@num名` 也能保留「第一名」的完整詞界。若要整併既有的名次詞條，請用 `第@num名` 搜尋。

緊接數字的負號可隨數字成詞，例如 `−3名`。左側已有數值、數量詞或右括號時，`-` 或 `−` 會作為減號分開處理，例如 `10-3名` 切為 `10 / - / 3名`。

主詞典修訂會在同一個版本 2 JSON 保存具體詞條與樣板設定。詞頻批次會用該版設定重切語料，將數字規則命中與具體詞條的詞頻分開記錄。自訂辭典可直接透過 `--lexicon` 載入，例如 [數字樣板範例](../../resources/examples/number-patterns.json)。

### 單位表

開啟主詞典或自訂辭典後，點「單位表」，輸入單位名稱或符號並選擇類別，再點「加入單位」。例如把「斤」「克拉」登錄為重量、「公分」登錄為長度、「品脫」登錄為體積。加入、編輯或移除單位都會自動儲存詞典修訂。

展開「加入常用單位」可批次勾選重量、長度及體積清單。常用且較好辨識的名稱預設勾選。像 `in`、`oz`、`gal` 這類容易混淆的縮寫，在「依語境選用」下手動勾選。按「加入選取單位」後會自動儲存目前的詞典修訂，已登錄的名稱沿用原分類。參考來源為 [BIPM 國際單位制](https://www.bipm.org/en/measurement-units)、[NIST 單位附錄](https://www.nist.gov/pml/special-publication-811/nist-guide-si-appendix-b-conversion-factors/nist-guide-si-appendix-b9) 與 [臺灣標檢局常用度量衡表](https://www.bsmi.gov.tw/wSite/public/Data/f1719287928428.pdf)。

單位也可用英文縮寫，例如重量的 `kg`、`lb`，長度的 `cm`、`ft`，以及體積的 `mL`、`fl oz`。有句點的寫法也可登錄，例如 `fl. oz.`。數字和縮寫之間可以留空格，輸出會保留原文。

推論會將 `一斤`、`0.5克拉`、`3 品脫` 依已登錄的單位合併為一個 `Neu` 詞段。測量單位支援整數及小數，手動樣板的「僅整數」設定只作用於手動樣板。單位表適用於使用者登錄的單位，例外仍可透過「推論排除」管理。

### 轉換主詞典修訂

在專案根目錄執行。第一個路徑是原本可通過指紋驗證的模型來源，第二個路徑是新資產目錄，最後一個路徑是工作台匯出的修訂。

```powershell
cargo run --release -p lingxi-convert -- `
  .corpus-work/legacy-ckip-canonical-v3/model `
  .corpus-work/number-pattern-assets `
  resources/affect `
  --dictionary D:\path\to\Dict.number-patterns.json

'1.2e3個' | .\target\release\lingxi.exe --assets .corpus-work/number-pattern-assets --format tsv
```

回復時重新指向原資產目錄，或停止載入新版自訂辭典。若仍需編輯被整併的具體詞條，可在工作台開啟原始詞典修訂。含單位表的編譯字典使用 `LXD4`，由新版 LingXi 載入。新版也支援 `LXA2` 與 `LXD3`。

## 詞典格式

與舊版 `LingXi.Models.DictBase` 相容：

```json
{
  "台積電": ["nt", 100000],
  "開心": ["a", 1200, "Happy"],
  "王小明": ["nr", 30, "ChName"],
  "流行語": ["n", 50, "Catchword", "Happy"]
}
```

第三欄會依舊版 enum 自動判斷是 Entity 或 Emotion；同時具有兩者時使用四欄格式。

## 新格式與情感遷移

自訂辭典是一檔一領域的 JSON，`frequency` 會被拒絕；同時使用多份檔案是在建立 Segmenter 時由 CLI、Python 或其他 binding 指定。情感工作模式載入同目錄的 `emotion-taxonomy.json`，詞條可複選細標籤，極性依 taxonomy 推導。

### 匯入專業詞文字檔

在「自訂辭典」點選「匯入專業詞文字檔」，選取 UTF-8 的 `.txt` 或 `.tsv`。每行一筆，第一欄是詞語，第二欄是選填的詞性代碼，兩欄以 Tab 分隔。第一個非空白行可使用 `word` 與 `pos` 或「詞語」與「詞性」作為欄名。

```text
詞語	詞性
冠狀動脈	Na
心導管
```

詞性留白時採用 `Na`。匯入時同詞只保留第一筆，既有同名詞條優先保留。若有格式錯誤，畫面會顯示行號供修正。從空白工作區匯入會建立新辭典，完成後可在表格搜尋、新增、編輯或刪除詞條，再按「儲存變更」將辭典存成 JSON。

### 情感詞典遷移

載入舊 `Dict.json` 後可按「預覽情感遷移」。Studio 只下載 `emotion-lexicon.migration-preview.json` 與必要時的 `emotion-migration.pending.json`，不會覆寫原檔。命令列也可明確指定輸出：

```powershell
npm run migrate:emotions -- `
  --dictionary D:\path\to\Dict.json `
  --output D:\path\to\emotion-lexicon.preview.json `
  --pending D:\path\to\emotion-migration.pending.json
```

`--output` 必填，且不得與輸入路徑相同；無法映射的舊代碼會進入人工確認清單。

## 驗證

```powershell
npm test
```

## 詞頻批次

詞頻採兩階段取樣，並使用與 LingXi 一致的正規化口徑（目前包含 `臺 → 台` 與 ASCII 小寫化）：先暫時移除 CKIP 語料的 `|` 分隔符號，找出包含待計算詞語的候選句；再以「相同詞性、既有正詞頻的中位數」作為 provisional user dictionary 詞頻，使用同一份 LingXi assets 重新分詞。主詞典 v2 的數字樣板、單位、格式與推論例外會覆蓋分詞器資產中的主詞典數字設定，舊版平面詞典沿用資產設定。只有以具體詞條保留的完整 canonical token 才納入詞頻，最後將各語料來源加總。同形 token 若由樣板、單位或內建數字和時間規則產生，批次按來源列入 `generatedOccurrences`。

`台積電`、`臺積電` 這類異體表面詞會歸到同一 canonical 詞形，共用候選句、取樣狀態與最終詞頻；若詞典同時保留兩個寫法，批次會將相同結果回寫到所有 alias。中位數只用來協助重新分詞，不會直接當成最終詞頻。新增詞條固定先寫入預設詞頻 `1`；批次計算完成後會記錄在獨立狀態檔，之後只在明確指定 `--resample <word>` 時重算該詞條。

執行批次前，先在專案根目錄建置 release CLI：

```powershell
cargo build --release -p lingxi-cli
```

首次啟用時，先將既有詞條登記為已計算，避免全量覆寫：

```powershell
npm run frequency -- --dictionary D:\path\to\Dict.json --bootstrap-existing
```

之後可由排程定期執行；預設待計算詞條達 20 筆才掃描三份語料：

```powershell
npm run frequency -- --dictionary D:\path\to\Dict.json
```

常用選項：

- `--threshold 50`：自訂累積門檻。
- `--resample <word>`：只重算指定的具體詞條，可重複指定。搭配 `--dry-run` 可先檢查新設定對既有詞頻的影響。
- `--force`：尚未達門檻也執行。
- `--dry-run`：完成掃描與計算，但不回寫。
- `--corpus <path>`：自訂語料位置；每個來源各傳一次。
- `--state <path>`：自訂狀態檔位置。未指定時使用 `Dict.json.frequency-state.json`。
- `--segmenter <path>`：自訂 LingXi release CLI 位置。
- `--assets <path>`：自訂模型 assets 目錄，確保與正式模型使用相同資料。

每個來源都會輸出候選句數、原始命中數、原 CKIP 完整 token 數、重新分詞接受數與拒絕數，方便稽核切詞差異。批次使用鎖檔避免重複執行，且以暫存檔取代方式回寫。狀態檔以 canonical 詞形記錄，是「只計算一次」的依據，必須和詞典一起備份與部署。
設計與元件規範見 [DESIGN.md](./DESIGN.md)。
