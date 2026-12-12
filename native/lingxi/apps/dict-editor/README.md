# LingXi Lexicon Studio

在本機維護 LingXi 主詞典、多領域自訂辭典、情感詞典與分詞訓練資料。可使用 Windows 桌面版或瀏覽器版。

## Windows 桌面版

1. 執行 `LingXi-Lexicon-Studio-0.2.2-windows-x64-setup.exe`，選擇程式安裝位置。
2. 選擇獨立的 `.lingxi` 資料目錄。預設是 `%USERPROFILE%\.lingxi`，可指定其他磁碟和路徑。
3. 安裝程式會在資料目錄自動放入隨附的主詞典。若該位置已有 `Dict.json`，會保留既有檔案。
4. 安裝完成時保留「啟動 LingXi Lexicon Studio」勾選即可開啟，也可從開始功能表啟動。按「匯入 Dict」直接開啟 `.lingxi/dictionaries/main/Dict.json`。

```text
.lingxi/
├── dictionaries/
│   ├── main/Dict.json             # 主詞典的固定來源檔
│   ├── custom/                    # 領域自訂辭典 JSON
│   └── affect/emotion-lexicon.json # 情感詞典
├── corpora/                       # 分詞訓練資料與詞頻語料 TXT
├── revisions/                     # 自訂辭典修訂
├── rules/                         # 主詞典規則草稿、審核與生效版本
├── state/frequency.json           # 執行詞頻初始化後建立
└── exports/                       # 匯出檔案的預設資料夾
```

自訂辭典、情感詞典和訓練資料的開啟及另存對話框會從對應的資料夾開始。用「檔案 → 開啟 .lingxi 資料目錄」可查看檔案。「詞典」頁可切換主詞典和自訂辭典，也會保存各自的搜尋與草稿。開啟外部檔案時先核對預覽，再進入編輯。安裝或解除安裝會保留 `.lingxi` 內既有的詞典、語料和修訂。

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

接著開啟 [本機 Studio](http://127.0.0.1:4173/)。本機服務將工作區保存在專案的 `.corpus-work/studio-workspace/`。可用 `LINGXI_STUDIO_WORKSPACE` 指定另一個本機工作區。開啟主詞典時可從專案核准的種子初始化，或先預覽並匯入選擇的檔案。

## 支援功能

- 開啟、驗證、搜尋與分頁顯示大型 `Dict.json`
- 內建詞典的詞頻唯讀並由批次作業維護；情感資料不再寫回 `Dict.json`
- 以可搜尋、分頁的表格維護自訂辭典，支援匯入專業詞文字檔
- 以家族樹狀多選器維護情感詞，並依家族、細標籤、極性、未標註或待確認篩選
- 複選刪除、批次標記為 `unknown`、清除篩選
- 全域詞語字串代換，執行前顯示影響筆數與衝突
- 用逐詞比對找出符合數字樣板的詞、詞性和詞頻，並用工作區語料核對主詞典的整句分詞
- 用單位表登錄重量、長度、體積、貨幣、科學與計數，自動辨識數字接單位或固定詞組
- Chromium 瀏覽器可直接寫回已授權檔案；其他瀏覽器下載新檔
- 訓練資料 TXT 的隨機瀏覽、查詢、代換、刪除與潛在新詞匯出

## 數字規則與建置

從「詞典」開啟主詞典，直接點「逐詞比對」。輸入 `@num樓`，選「地方詞（Nc）」並點「掃描詞典」。工作台會逐筆比對目前可見的詞條，列出符合的詞、詞性與詞頻。主詞典可從此儲存樣板草稿。自訂辭典沿用逐詞勾選、儲存修訂和撤銷整併的操作。

### 用工作區語料驗證

從逐詞比對點「用工作區全部語料驗證草稿」，或在「數字規則 → 試跑並掃描」點「用工作區全部語料驗證」。Studio 逐行讀取 `.lingxi/corpora/`（瀏覽器版為本機工作區的 `corpora/`）頂層所有 TXT 檔。名字以 `-ckip.txt` 結尾的檔案會移除 CKIP 的 `|` 分隔符再分詞。預設瀏覽器工作區沒有語料時，若原始碼工作樹有既有的 CKIP 評估語料，Studio 會讀取該資料夾。

工作台用可勝出的數字規則找出候選詞，針對語料中可能受影響的句子比較移除詞條前後的詞界與詞性，並顯示來源與證據。遇到結果變動時，可展開該句查看移除前後的實際分詞。使用「只用這些例句掃描」，可以做小範圍檢查。核准排除仍需同詞性、整句結果相符，以及至少三個不同句子和兩份來源。

確認核准後到「建置與啟用」。母字典保留完整原詞。啟用後，核准由規則接手的詞才從有效詞典、Studio 清單、搜尋及匯出移除。詞條失去同等覆蓋時會恢復。「建置與版本」可切回曾啟用的版本。

### 設定例外

- **整併時留下這個詞**。例如讓「一公里」繼續留在詞典裡，數字規則仍可以用。
- **這個詞不用任何數字樣板**。例如讓「百年好合」避開數字規則。詞典已有這個詞時，可以再勾「分詞時把它切成一個詞」。
- **這個詞不用下面選的樣板**。例如不讓「五月」使用 `@num月`，其他樣板仍可以用。

### 單位表

從「詞典」或「數字規則」點「單位表」。可新增、修改、移除單位，也可用「加入常用單位」批次加入。主詞典儲存時會在背景編譯並啟用新版，工作台會保留仍有證據的既有排除詞，並提示因單位變更而恢復的詞。自訂辭典會直接儲存修訂。

單位表可選重量、長度、體積、貨幣、科學和計數。貨幣可登錄「美元」「新臺幣」，科學可登錄「焦耳」「莫爾」。計數可直接輸入「匹馬」或 `@num匹馬`，Studio 會統一顯示 `@num匹馬`。登錄後，像 `12.5美元`、`3焦耳`、`2莫爾`、`三匹馬` 都可整段輸出為 `Neu`。設定「樣板與計數僅整數」時，其他單位類別仍可用小數。

若數字規則草稿已有待啟用的單位，透過單位表儲存個別變更時會保留其他待審的單位。含新類別的詞典資產須由支援這些類別的 Studio、CLI 或 WASM 載入。

### 有效詞典與本機重訓

「建置與版本」可下載有效詞典。桌面版的管理版資產保存在工作區的 `rules/bundles/<版本>/effective`；同版的 `compatible` 包含未排除詞條的相容資產，供不同自訂規則或草稿試跑。有效版的模型與規則指紋須相符。

勾選本機語料重訓前，在工作區的 `corpora/annotations/` 放入已標註的資料，並備妥可啟動的 Python。重訓使用固定基線和本版規則，分開計算勝出規則與具體詞頻，訓練完成後再驗證核准列。一般建置沿用現有的已核准模型。 [建模說明](../../corpus/README.md)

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

桌面版預設命令採用生效版本的規則、相容資產和有效詞條，會略過已排除的詞。統計更新可見詞條的母字典草稿。要讓詞頻更新用於部署中的推論，請重新掃描、建置並啟用。從原始碼執行時可用 `--workbench <工作區的 rules 資料夾>` 指定同一版配置。

詞頻採兩階段取樣，並使用與 LingXi 一致的正規化口徑（目前包含 `臺 → 台` 與 ASCII 小寫化）：先暫時移除 CKIP 語料的 `|` 分隔符號，找出包含待計算詞語的候選句；再以「相同詞性、既有正詞頻的中位數」作為 provisional user dictionary 詞頻，使用同一份 LingXi assets 重新分詞。主詞典 v2 的數字樣板、單位、格式與推論例外會覆蓋分詞器資產中的主詞典數字設定，舊版平面詞典沿用資產設定。只有以具體詞條保留的完整 canonical token 才納入詞頻，最後將各語料來源加總。同形 token 若由樣板、單位或內建數字和時間規則產生，批次按來源列入 `generatedOccurrences`，各勝出規則的彙總列入 `generatedByRule`。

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
