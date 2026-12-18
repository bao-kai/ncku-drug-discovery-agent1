# 剩餘題目：人工確認與離線最小能力方案（2026-11-10）

**後續已實作／修正：** 統籌指出「列出」不等於要求全庫，故撤回下表把分頁當作
原 Q4 必要條件的提案；保持既有 first-10 範圍並明示限制。新實作、官方定義、
元件驗證與仍未通過的原題結果見 `docs/GTC_CAPABILITY_IMPLEMENTATION_20261110.md`。
以下保留原離線提案作歷史，不是尚待執行的全部授權範圍。

Q3、Q4、Q5 各自的「胰臟癌」現已獲使用者確認為 **PDAC／MONDO_0005184**，
`approval_basis=explicit_user_scope_confirmation`。只確認疾病研究範圍，不確認
CLDN18.2＝CLDN18，也不刪除閾值、口袋或正常組織條件。

各題可用的既有 HumanConfirmedEntityContext JSON 已另存，run_id=null，尚未綁定或
啟動新 run；未覆寫原失敗產物。確認紀錄含統籌轉述原文、原題、日期依據與記錄時間。
原始逐字問答／使用者精確時間未提供，因此 context 明標轉述，不捏造問答。
轉述收到時 session 日期為 11/09，記錄時間為 **11/10 00:00:55 +08:00**。

本輪 **0 模型／0 來源 API、0 生產修改、0 新測試或重跑**；只讀保存 schema／原生
回應及程式。以下是待決定的方案，沒有宣稱功能已補齊。

| 項目 | 已有能力／保存證據 | 真正缺少的實作 | 原題不改的最小方案 | 需決策事項 | 沿用架構／仍不可承諾 |
| --- | --- | --- | --- | --- | --- |
| Q3／Q5：CLDN18.2 與證據類型 | schema 能保存 literal mention 和字串 ID，**不是 Pydantic 拒收 18.2**。現 resolver 卻只查 gene-level Target 名稱／alias；已有通用 Europe PMC 搜尋、PMID 摘要、可用 OA 全文 adapter。保存摘要 PMID **42946432** 明示 PDAC 的 CLDN18.2 蛋白 IHC 表現研究。 | 沒有 isoform-aware resolution／gene 背景分流；runtime 只綁定 safety／negative 文獻並強加關鍵字，沒有一般文獻 acquisition。沒有可比較的 mutation／expression／literature 分布與分母契約。 | 給既有一般文獻 adapter 一個正常 operation binding，按原 CLDN18.2 名稱取證，不必先拿 CLDN18 gene ID 才能讀文獻；以來源明示的 assay／isoform 名稱標 scope。gene association 只當 gene-level 背景，不能升格成 isoform 證據。若要跨庫 ID join，再補有來源的 transcript／protein-isoform mapping 與 scope 記錄。 | 比較的單位／分母及類別重疊規則須明定；若需全文核對 assay／抗體特異性，該保存紀錄標示需訂閱，須使用既有授權或另行決定取得方式。不能請使用者確認「18.2 等於 18」。 | 可沿用 source call、原生 pointers 與 organizer。保存 Target schema 有 transcripts／transcriptIds／proteinIds 入口，但無 CLDN18.2 映射證據。**不能承諾**已有 canonical isoform ID、完整主證據判定或兩標的可比數據。 |
| Q4：嚴格數值條件 | 已有 native overall_association_score、filters dict、filter_targets catalog 名稱與排序；runtime 尚禁止所有非空 filters。 | filter_targets 無 executor binding；文字中的 >0.7／intersection 不執行。 | 只登記已存在 association-score metric 的 gt 數值 predicate，從宣告祖先的 target rows 確定性篩選，保留 source pointers；缺失值仍 unknown。最小檔案與輸入輸出見 A。 | `>0.7` 已明確，無需再問門檻；本輪尚未授權實作。 | 可直接沿用現架構，不需新模型／schema 框架。數值 filter 完成也**不能代替 pocket 條件或完整清單**。 |
| Q4：physical pocket 與取證範圍 | 保存 SM labels 確有 **High-Quality Pocket、Med-Quality Pocket、Structure with Ligand**，也有 High-Quality Ligand、Approved Drug 等不同標籤；value 是原生 true／false。 | 未綁定 pocket predicate；保存資料沒有標籤定義、PDB／ligand／位點 ID、座標或 pocket 與 ligand 的對應。discovery 固定 index=0、top10，尚無完整分頁。 | 原樣保留 pocket-specific flags，可做來源旗標材料；**本輪不把任何旗標登記為 physical-pocket 通過條件**。先取得標籤定義／必要結構來源，使語意足夠後才綁定；generic tractability、ligand 或 clinical flags 不可代替。完整 Q4 另需可核對 count／ID 的分頁與條件交集，不能 top10 冒充全清單。 | 「已知口袋」是否指來源定義的 pocket-quality 標記，或必須有結構／實測位點？不能無聲改成較弱 proxy。若後者，需另決定尚未接入的結構來源／授權；本輪未接入。 | 分頁／filter 可沿用 Executor。schema 保存 page、orderByScore 參數名稱，但無其輸入型別／排序契約，不能先假定可按分數安全提早停止。**不能承諾**現有布林旗標已證明原題的實體結合口袋。 |
| Q6：正常組織表現量 | 保存的官方 Target schema 有 **baselineExpression(page): BaselineExpression**；已有 Open Targets GraphQL transport。catalog 已有 retrieve_normal_tissue_expression。 | runtime SOURCES／Executor 未綁此 operation；沒有保存 BaselineExpression 子欄位 schema、原生數值／單位／正常組織條件，preparation／coverage 也不識別此 packet。 | 優先沿現 OT endpoint：之後先查子型別與一份原生回應，再綁既有 operation；契約保留 target、native tissue／sample 條件、measurement/value/unit（來源未給就 unknown）、分頁、call／pointer。補 preparation／coverage 路徑；安全風險文獻與 expression 材料分開。 | 來源若無 native「high」分類，需按實際 assay／單位決定高表現定義，不混合 RNA／protein。若 OT 不足再另選來源；新外部來源、費用或授權須另決定。 | 可沿用架構；目前只證明 schema 入口存在，**未證明實際資料／單位足以回答**。不能編造 TPM，或用 literature keyword hits 當表現查詢完成。 |
| Q5：ChEMBL timeout | 原 request、30 秒 ReadTimeout 與時間已保存；現有 adapter／operation mapping 已存在。 | 這次是外部讀取失敗，尚無證據指向程式根因。 | 與身份／功能缺口分開；能力補齊並另獲測試授權後再按既有流程 fresh 查驗。不因 timeout 重跑整題或加無上限 retry。 | 不需要使用者判斷 timeout；不是研究範圍選項。 | 可沿用。不能承諾未重試的服務已恢復；本輪無 response body 可補存。 |

**A：最小數值 filter 的預定改動與驗證（未實作）**

- `planner_acceptance.py`：filter_targets 的上游資料／supported_filters 契約；
  `execution_capabilities.py`：僅開放此 operation 的已登記 predicate，更新 runtime prompt。
- `plan_execution.py`：執行 binding；`target_evidence_inventory.py`：鄰接既有 rank 的純
  數值篩選。既有 filters dict 足夠，不必為此重做 schemas.py 或新增判斷模型。
- 驗證輸入：同病種 target scores `0.69、0.70、0.71、null`，predicate `gt 0.7`；
  通過者只有 `0.71`，null 保持 unknown，bool／非數值不得當成 score。不同疾病／
  target IDs 不串綁，source pointers 不變；以既有 executor／inventory 測試補邊界案例。
- 完整 Q4 另改 `query_opentargets.py`／`plan_execution.py` 的分頁，及
  `execution_coverage.py` 的同集合分頁完成狀態；單頁 raw/count 與全體 union 完整性
  分開保存。只做數值 filter 不能宣稱已解決原 Q4。

文獻例僅用於本輪能力盤點：保存來源
`outputs/plan_execution_20261108/execution.json`，`literature:call_37` 的 `/records/4`
（PMID 42946432），摘要描述 74 位 PDAC 患者的化療前後 CLDN18.2 IHC 表現。
它不是正常組織 atlas、canonical isoform accession 證明或完整突變／表現／文獻比例。
只讀保存摘要，未取得全文；舊 run 材料未放進 Q3～Q5 的新 workflow。

確認與離線證據目錄：`outputs/gtc_remaining_offline_capability_review_20261109/`。
`human_confirmations/q3_context.json`、`q4_context.json`、`q5_context.json` 可由現有
human-context parser 讀取；`confirmation_records.json` 保存轉述／日期，
`local_inventory.json` 保存 schema、native pocket flags 與文獻 provenance。
所有新 workflow 仍暫停，原四題失敗紀錄與 frozen criteria 不改；海報／Qwen 不啟動。
