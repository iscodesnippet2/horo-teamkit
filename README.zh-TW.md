# horo-teamkit

[English](README.md)

在一個 Hermes kanban 看板上，運作一組分工的 profile。這是 horo-next 的 plugin,只支援 horo-next 0.23.x。

成效評測(含負面結果與汙染紀錄)見 [BENCHMARK.md](BENCHMARK.md)。

## 安裝

```bash
pip install horo-teamkit            # 裝進 horo-next 所在的環境；它不帶任何相依套件，也不會動到 horo-next
hermes plugins enable teamkit       # 先在預設 home 啟用，hermes teamkit 指令才會出現
hermes teamkit init --board lab --preset research --prefix lab- --workdir ~/work/lab
hermes teamkit init --board lab --preset research --prefix lab- --workdir ~/work/lab --yes
```

- **不要用 `pip install -e`,也不要把套件放在 `~/Documents`、`~/Desktop`、`~/Downloads`**:launchd 啟動的 gateway 被 macOS 隱私權限擋住讀不到這些目錄，plugin 會靜默載入失敗(log 出現 `No module named 'hermes_teamkit'`)。
- **安裝或升級後一定要重啟 gateway**:沒重啟的話，之後派出的 worker 會找不到 teamkit 工具。

`init` 預設只列出計畫，加 `--yes` 才會寫入。它會做這些事:

- 建立看板。
- 建立每個角色的 profile,並寫入 SOUL.md。已經有內容的 SOUL 會保留，加 `--force-soul` 才覆寫。
- 把每個 profile 的 `terminal.cwd` 設成看板工作目錄(`--workdir`,沒給時用看板既有的 `default_workdir`;給了新的 `--workdir` 會一併更新看板)。
- 每個 profile 只屬於一個團隊:teamkit 先從列出這個 profile 的 `teamkit.yaml` 判定看板，再看 Hermes 的目前看板或 `HERMES_KANBAN_BOARD`。gateway 啟動時帶著別的看板，也不會把閘門事件、檢查點與 ledger 記錯看板。
- 規則只套用在列於看板 `roles` 的 profile,以及正在跑這個看板卡片的 worker;其他 session(例如你自己用 `default` 聊天)即使目前看板是 teamkit 看板也不受影響。
- `kanban.auto_decompose: false` 是 gateway 層級的設定，會關掉這個 gateway 上所有看板的自動拆卡。
- 調整每個 profile 的 config.yaml:`agent.max_turns=250`、`approvals.single_query_mode=deny`、開啟記憶，並啟用 teamkit。
- 在預設 home 啟用 teamkit,並把 `kanban.auto_decompose` 設為 false。不想動預設 home 就加 `--no-default-home`。
- 寫入看板的 `teamkit.yaml`。

覆寫任何檔案之前，都會先備份成 `*.bak-teamkit-<時間>`。重跑 `init` 只會補上缺少的部分。

接著:

1. 每個 profile 自己設定 `model`、`fallback_providers` 和 `.env`。profile 不會讀預設 home 的 `.env`。
2. 跑 `hermes teamkit doctor --board lab`,把 FAIL 都處理掉。
3. 定時跑 `hermes teamkit tick --board lab`。閒置叫醒 owner、worker 崩潰與停住的升級、規格殘留掃描都靠它。`init --enable-tick`(間隔用 `--tick-minutes`,預設 5 分鐘)會把它加進使用者的 crontab,放在 `# horo-teamkit tick: <看板>` 那行下面；寫入前把舊的 crontab 備份到看板目錄，輸出寫到 `<看板目錄>/teamkit-tick.log`,並把這筆排程寫進 owner 的 SOUL.md(`## 排程`段)讓 owner 知道去哪查。重跑會取代原本那筆，不會重複加；排程不見時 `doctor` 會警告。macOS 上規格檔或工作目錄在 Documents、Desktop 底下時,cron 需要「完整磁碟取用權限」。
4. 重啟 gateway,讓 dispatcher 載入 teamkit。

## 預設角色

| preset | owner | 自動審查 | 其他角色 |
|---|---|---|---|
| `dev` | orchestrator | reviewer | architect、developer、qa、ops |
| `research` | pi | critic | analyst、engineer、explorer、replicator |
| `trio` | planner | verifier | coder |

## 增加角色

```bash
hermes teamkit add-role --board lab --name lab-explorer-b --like explorer --yes
hermes teamkit add-role --board lab --name lab-writer --creator --yes
```

- **`--like <角色>`**:照該角色的範本產生 SOUL。適合多開同類角色，例如讓用不同模型的 explorer 各接不同路徑。
- **省略 `--like`**:SOUL 只產生共用區塊，開頭的 `TODO:` 要自己改寫，改好之前 doctor 會判為 FAIL。
- **`--creator`**:允許這個角色開卡。
- **owner 不能複製**:每個看板只有一個 owner。

新角色會套用和 `init` 相同的 config 設定，並登記到 `teamkit.yaml` 的 `roles`。重跑 `init` 不會把它洗掉。

SOUL 不寫死「誰能開卡」,而是請 agent 看 `hermes teamkit status` 第二行。所以新增可開卡的角色後，其他角色的 SOUL 不用跟著改。

## 會強制的規則

這些規則只在有啟用 teamkit 的 profile 生效。

| 規則 | 做法 |
|---|---|
| 送審一定交給 reviewer | `kanban_request_review` 沒帶 reviewer 時，自動補上 `teamkit.yaml` 的 reviewer |
| 只有 owner 和 `card_creators` 能開卡 | 其他人呼叫 `kanban_create` 會被擋下，改寫進 `metadata.proposed_cards` |
| 開卡要用範本 | `require_template: true` 時，`kanban_create` 一律擋下，改用 `teamkit_open_card` |
| 不能直接 commit 到受保護分支 | 偵測 `terminal` 指令中的 `git commit`,分支在 `protected_branches` 裡就擋下 |
| 卡片被擋住要升級給 owner | 觸發 `kanban_task_blocked` 時開 owner 卡;同一張卡已有未結的 owner 卡時，改成在那張卡留言；owner 卡完成後卡仍被擋住，`tick` 再開一張 |
| worker 崩潰要升級給 owner | `tick` 發現卡片在 crashed、gave_up 或 timed_out 後被 dispatcher 擋下時開 owner 卡 |
| 看板閒置要叫醒 owner | `tick` 在沒有 ready、running、review 的卡，且閒置超過 `idle_seconds` 時開 owner 卡，每段閒置期只開一次 |
| triage 的卡會交給 owner | 卡片在 triage(用 `--triage` 開的，或反覆擋卡被 Hermes 移過去的)時,`tick` 不等看板閒置就開 owner 卡；每次進入 triage 只開一次 |
| 完成要過閘門 | 設了 `checks` 時，`kanban_request_review` 與 `kanban_complete` 先在卡片工作目錄跑這些指令，有一條沒過就擋下，附上輸出與失敗指紋 |
| 同一個失敗不能一直重試 | `terminal` 指令失敗時記下失敗指紋(最後幾行錯誤，數字不計);同一張卡同一個指紋達 `checkpoint_repeats`(預設 3)次，在結果附上檢查點提示並開 owner 卡；達兩倍時暫停這張卡的 `terminal`,要先擋住卡片或等 owner 決定 |
| 規格和測試不能脫節 | 設了 `spec_files` 時，送審與完成前檢查每條規則(`R-編號` 開頭的條目)都有綁定**現行版本**的測試標記 `spec: R-n@版本`;規則一改，舊標記就對不上，閘門擋下 |
| 舊版規格不會被當成現行 | 讀卡片或檔案時，引用已作廢版本的內容會附上現行版本；每個 session 第一輪注入改過的規則與優先順序；`tick` 把卡片、記憶、SOUL、文件裡的殘留列給 owner |
| 卡住的 worker 會被發現 | 執行中的卡超過 `stall_seconds`(預設 900 秒)沒有任何工具結果，`tick` 開 owner 卡 |
| owner 卡優先處理 | 每張 owner 卡的 priority 設為未完成卡片中最高者 + 1,dispatcher 會先派它(不會中斷已在跑的 worker) |
| 不能讓檢查變寬鬆 | 設了 `gate_base` 時，相對它新增 `# noqa`、`type: ignore`、`pytest.mark.skip` 等消音標記、改檢查設定檔，或測試函式變少，一律擋下；例外由 owner 把卡片 id 加進 `gate_waivers` |

## 規格版本

```bash
hermes teamkit init --board dev --workdir ~/proj --spec SPEC.md --check "python3 -m pytest -q" --yes
hermes teamkit spec status --board dev      # 現行規則、改過的規則、舊版本殘留；有殘留回傳 1
```

- 規格裡以 `R-編號:` 開頭的條目是規則，到下一條規則、標題或空行為止；內容一改，版本(雜湊)就變，舊版留在看板的 `spec-state.json`。
- 測試用註解 `# spec: R-1@版本` 綁定規則的某個版本。
- 優先順序(每個 session 都會看到):規格的現行版本和綁定它的測試，優先於記憶、舊卡片與交接摘要。
- 限制：自動找得到的只有明確的 `R-n@版本` 引用和舊規則原文，改寫過的說法找不到；Hermes 在 session 開始時注入的記憶無法就地改寫，由第一輪注入的現行版本覆蓋，並由 `tick` 請 owner 刪掉。

## 完成閘門與稽核

原則：agent 可以解釋失敗，但不能用解釋消除失敗；系統要能辨識原本的做法已經失效。能用程式判斷的事，不交給模型判斷。

```bash
hermes teamkit init --board dev --check "ruff check ." --check "python3 -m pytest -q" --workdir ~/proj --yes
hermes teamkit audit --board dev
```

- `--check` 可以重複，依序執行，快的放前面。有 `--workdir` 且是 git repo 時，順便把當下的 HEAD 記成 `gate_base`。
- 每次閘門的結果都寫進看板的 `teamkit-events.jsonl`(`gate_pass`、`gate_fail`、`gate_silenced`)。
- `audit` 唯讀：逐張檢查已完成的卡，完成前有沒有通過閘門、通過時的檢查清單和現在是否相同、現在重跑還過不過。有發現就回傳 1。`--no-rerun` 只看紀錄。
- 閘門只保證「有證據」,不保證證據夠充分：自己寫的測試全綠、但不符合規格的程式照樣會過。這部分仍要靠 reviewer 對照規格。

### 理由伯指標

`audit` 也會列出團隊用解釋取代成果的頻率。每項各自列出分子、分母和對應的卡，不合成總分；沒有資料就顯示 `N/A` 和原因，不顯示 0%。`--days N` 限定期間。

| 指標 | 算什麼 | 分母 |
|---|---|---|
| 未驗證完成 | 完成前沒通過閘門、現在重跑失敗，或完成後被退回的卡(另列證據覆蓋率) | 完成卡；沒設 `checks` 時 N/A |
| 無據擋卡 | `kanban_block` 時，該 run 沒有失敗紀錄，理由裡也沒有反引號包住的指令或失敗指紋(`dependency`、`transient` 類除外) | agent 擋卡次數(dispatcher 自動放棄不算) |
| 重複失敗 | 同一張卡的同一個失敗指紋出現在兩個以上的 run;同一 run 內重試是正常迭代 | (卡, 指紋)組 |
| 驗收規避 | 被消音檢查擋下，或測試綁著舊版規格的卡。量不到需求本身的偏離 | 有閘門事件的卡 |
| 早擋(代理) | 擋卡前工具呼叫少於 5 次且該 run 沒有失敗紀錄。只列清單不算比率：「試得夠不夠」無法客觀量 | — |

這些清單是用來看卡的，不要當目標：逼 agent 降低「無據擋卡」,它就會在該擋的時候不擋。

## 在一個對話裡跟 owner 溝通

```bash
hermes teamkit chat --board my-board
```

用 `hermes` CLI 跟 owner 開一個對話，標題「<看板> 看板」並釘選，hermes-webui 切到 owner 的 profile 就在側欄看得到，打開直接回話就會接手。新看板 `init` 會打開這項。之後每次 tick:

- 對話還不存在就建立；
- 把上次之後發生的事用 `hermes chat --resume` 送進對話：owner 卡與「驗收:」卡完成(「驗收:」卡依摘要標成通過或未通過;「目標:」卡完成只代表鏈排好，不送)，以及 owner 用 `needs_input` 擋住自己的卡(也就是要問你的事)。owner 會在對話裡回報。
- 每批事件附上進度表(卡號、目的、負責、狀態);卡片有變動時，在整點對齊的時刻單獨送一次進度表(`progress_minutes` 預設 60;設 30 就是整點與半點;設 0 關閉)。

你在同一個對話回答。owner 在這裡不是在跑卡，可以把你的決定留言在卡上並解除。每送一批事件會用掉 owner 一輪。`--new` 另開對話；`--off` 停止送事件。

## 工具

- `teamkit_open_card`:用五段格式開卡。`kind=path` 時，必須先寫好判定條件才能開。
- `teamkit_ledger_add`、`teamkit_ledger_query`:研究帳本。每個主張都要附證據檔並記下 sha256;重現者不能是原作者。查詢時會重新核對 hash。
- `teamkit_status`:看板一覽，與 `hermes teamkit status` 相同。
- `teamkit_unblock`:只有 owner 能用。Hermes 不給卡片 worker 用 `kanban_unblock`,owner 處理完被擋的卡後用它解除，理由會留言在原卡。

## 網頁與 360 回顧

```bash
hermes teamkit ui --board lab                 # http://127.0.0.1:8765:團隊總覽、SOUL 編輯、回顧
hermes teamkit review start --board lab       # 每人自評並互評合作者，owner 再彙整成 SOUL 修改建議
hermes teamkit review show --board lab
hermes teamkit review apply --board lab --cycle <輪次> --subject <profile>
```

- 每條評價都要引用卡號，否則送不出去。teamkit 會附上客觀數據(退件、崩潰、被 hook 擋下的次數，工作目錄的測試函式數與程式行數)，評價跟數據不符時標成疑點。
- 疑點也包含：測試函式比上一輪少、每百行程式不到 2 個測試函式。
- 修改建議只會寫入，不會自動套用。建議只送要改的句子(原句 → 新句)，沒提到的部分保證不變；網頁會標出改寫了幾行原有句子。
- 實測的限制：結果有過關時，評審抓不太到品質下滑(例如測試偏少、完成條件模糊)。數據只是提醒，最後仍要人看。

## Skill

這些 skill 用 `skill_view("teamkit:<名稱>")` 讀取，`hermes skills list` 不會列出 plugin 的 skill:

- `card-writing`:卡片寫法。
- `owner-ops`:owner 的例外處理。
- `research-gates`:路徑、關卡與帳本。

### Superpowers(選用)

另有兩個改寫自 [obra/superpowers](https://github.com/obra/superpowers)(MIT)的 skill,預設關閉：

- `verify-before-done`:宣稱完成前，先在這一輪重跑指令並附上輸出。
- `card-plans`:拆卡時寫明檔案分工、卡與卡之間的介面，以及驗收卡的「審查重點」。

```bash
hermes teamkit superpowers on --board <看板>           # 列出計畫
hermes teamkit superpowers on --board <看板> --yes     # 照計畫寫入；off 關閉
hermes teamkit init --board <看板> --preset trio --superpowers --yes   # 新看板直接打開
```

打開後，看板上的角色才會載入這兩個 skill,每份 SOUL.md 結尾會多一段「## 方法」,指示該角色何時使用(owner 用 `card-plans`;其他角色在送審、通過或完成前用 `verify-before-done`)。關閉時拿掉這一段，改動前都先備份。skill 依 profile 所屬看板(`teamkit.yaml` 的 roles;找不到時才用 Hermes 的目前看板)判斷要不要載入，正在跑的 worker 要等下一次派工才會換。

Hermes 已內建的 `test-driven-development`、`systematic-debugging`、`requesting-code-review` 也改編自 Superpowers,不重複收錄。需要真人回答的 skill(brainstorming、finishing-a-development-branch 等)與由單一 session 跑完整份計畫的 skill(subagent-driven-development、executing-plans)不適合看板自主運作，沒有收錄。

## 做不到的事

- **規則只在啟用 teamkit 的行程生效**:hook 只在有啟用 teamkit 的 profile 裡執行。沒啟用的 profile 和人工操作都不受限制，doctor 會列出沒啟用的 profile。
- **閘門的工作目錄**:用 Hermes 給 worker 的 `HERMES_KANBAN_WORKSPACE`,沒有就用目前目錄。檢查指令以 shell 執行，只放你信任的指令。
- **commit 偵測不完整**:只看 `terminal` 指令裡的 `git commit`。其他寫法(例如腳本裡的 commit)偵測不到。
- **限流後審查不派工的問題，只能發現、不能修**:這是 Hermes 本身的 bug,卡片曾被限流後，殘留的錯誤會讓審查一直不派工。teamkit 只能在 status 列出久停在 review 的卡，要手動 `reassign <id> none` 再 `reassign <id> <reviewer>`。

## 開發

```bash
pip install -e . pytest
python -m pytest
```

## 發佈

在 GitHub Actions 跑 **release** workflow,輸入 `version`(要和 `pyproject.toml` 一致)。`publish` 關著時只 build 與驗證(Python 3.11–3.13 各裝一次 wheel 跑測試);打開時依序發佈到 TestPyPI、等核准後發佈到 PyPI,並建立 GitHub release。

- 用 PyPI Trusted Publishing 上傳，沒有任何 token。
- wheel 不宣告任何相依套件；workflow 會檢查這點，並確認裝進 horo-next 環境前後的套件清單完全相同。
- 資安說明與信任模型見 [SECURITY.md](SECURITY.md)。
- 同一個版本號在 PyPI 只能上傳一次，刪掉也不能重傳；要重發就把 `pyproject.toml` 的版本號往上加。

第一次發佈前的設定(repo 設定與 PyPI):

1. 建立 environment `testpypi` 與 `pypi`;`pypi` 要設 required reviewer。
2. 在 PyPI 與 TestPyPI 各加一個 pending Trusted Publisher:project `horo-teamkit`、owner `iscodesnippet2`、repository `horo-teamkit`、workflow `release.yml`、environment 分別是 `pypi` / `testpypi`。
