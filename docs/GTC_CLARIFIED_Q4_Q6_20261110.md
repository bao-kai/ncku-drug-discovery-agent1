# 澄清後 Q4／Q6 工程驗證與 Q3／Q5 契約核對（2026-11-10）

離線實作與回放完成，**441 passed / 8.13s**。Q4 fresh 執行在 process 啟動前被自動審核拒絕；Q6 因完整 expression 整理輸入超過模型最高 context，依指示停在離線預查。兩題均未新呼叫模型／研究來源 API，沒有新增完整原題成功。

## 原題與獨立澄清

**Q4 原題：** 列出與胰臟癌關聯分數 > 0.7、且具有已知小分子結合口袋(tractability)的標的。

澄清問：第4題的已知小分子結合口袋，希望採用哪個範圍？
使用者答：納入來源明示的預測口袋，與實驗結構證據分開標示

**Q6 原題：** 抑制 SHP2 或 FAK 這類 KRAS pathway 上游/旁路標的，有什麼已知的安全風險?它們在哪些正常組織高表現?

澄清問：高表現是否以同一來源、測量方法及單位內的組織表現量排序呈現，明稱相對較高、不宣稱絕對門檻？
使用者答：採相對排序，分開呈現不同測量方法

澄清由統籌聊天室轉達，保存原問答與記錄時間；原使用者回答時間未提供，不以本地記錄時間冒充。Q4 沿用該題既有 PDAC 人確認；Q6 沒有疾病確認，也不套用 PDAC。原題不改寫，歷史 frozen criteria／分數不覆寫。

## Q3／Q5：逐 operation 核對

原題 Q3：CLDN18.2 與胰臟癌的關聯，主要來自哪類證據?體細胞突變、表現量資料還是文獻?

原題 Q5：比較 KRAS 和 CLDN18.2 在胰臟癌上的證據概況——一個是驅動突變、一個是表面抗原，證據類型分布有何不同?

使用保存的 initial／final Plan，逐步的 refs、depends_on、outputs、requires_all／any、provides、executable sources 與實際 human context preflight 均存於 `q3_q5_operation_audit.json`。以下合併同 operation 的重複列：

| Operation（出現題目） | 必要輸入與標準 ID | 能支援的要求／限制 |
| --- | --- | --- |
| `resolve_target`（Q3） | literal 名稱或已確認 ID；無上游必要輸入 | 來源 target 身分；不是突變／表現證據，不能替換成 parent gene |
| `retrieve_exact_pair`（Q3 initial） | resolved_disease + resolved_target；兩者原生 ID 均必要 | 精確配對的 association／datasource scores；不是 isoform 機轉或內容比例 |
| `retrieve_datasource_scores`（Q3） | 同上，runtime／catalog／executor 一致 | 來源分數，不是突變／表現證據筆數、分布或主導機轉 |
| `retrieve_publications`（Q3／Q5） | literal 主題可查，無 canonical target-ID 要求；本題已確認疾病仍須核 native scope | 提供內容標記材料；mutation／expression 可重疊，不等於 literature／database 來源分類；20 relevance hits 非完整分布 |
| `resolve_disease`（Q5；Q3 修復缺口） | 已人確認研究 scope 的 ID，再核來源原生 ID／名稱 | 疾病身分，不是中文同義詞證明 |
| `resolve_targets`（Q5） | 逐 target literal／ID；無必要上游 | 來源身分；CLDN18.2 解析失敗會阻擋整個 combined packet |
| `retrieve_exact_pairs`（Q5） | 每一 target 的原生 ID + 原生疾病 ID | 各配對 native association；不能以 CLDN18 取代 CLDN18.2 |
| `retrieve_target_drugs`（Q5） | resolved_target 或 target_candidates；native target ID | 已取回藥物關係與原適應症，是背景，非突變／表現證據分布或療效 |
| `retrieve_tractability`（Q5） | 同上，native target ID | 原生 label／modality／value；不是比較題要求的生物內容分布 |
| `retrieve_clinical_trials`（Q5） | literal query；target canonical ID 非必要，確認疾病仍核 scope | 試驗材料／stage／status；不是 isoform 身分或療效 |
| `stratify_target_evidence_layers`（Q5） | association + target_drug + tractability 三種 upstream 能力；native ID join | 描述性來源 inventory，不是主證據結論或完整突變／表現比較 |

結論：沒有發現需再改的確證 ID 契約矛盾。必要 DB 操作保留其 ID 驗證；literal 檢索不強加 target ID。保存 Plan 自己安排了 resolver／DB join，與系統強制所有文獻都需 ID 是兩回事。現有能力未證明 CLDN18.2 native mapping，也未證明主要內容分布的全面比較；不刪步驟、換 parent gene 或只交付文獻就宣稱整題成功。本輪 Q3／Q5 不改 prompt、不跑 API。

## Q4 的可執行範圍

`filter_targets` 沿用 `all` AND：`overall_association_score gt 0.7`，再加 `predicted_small_molecule_pocket is_true true`。後者只取 native **SM** 的 High-Quality Pocket OR Med-Quality Pocket true；兩者 false 才是 false，沒有 true 且有缺漏／null 則 unknown。Approved Drug、High-Quality Ligand、其他 modality 不當口袋。

`experimental_structure_with_ligand` 另欄保存原生 SM Structure with Ligand；來源指標逐值可核，不與預測旗標合併為同一證據。官方 High／Med 是 DrugEBIlity 計算評估，獨立於原題 association >0.7。來源定義：[Open Targets tractability](https://platform-docs.opentargets.org/target/tractability)。

只篩已取回首輪 top10，保存 total／returned／truncated；不能宣稱全清單。保存 native response 回放：10 筆候選、0 合格、0 unknown；來源分數均未過 >0.7，沒有為出答案放寬。此為舊來源的 component 回放，不是 fresh Q4 答案。不同 target／disease、錯 modality、false/null、閾值等反例均有回歸。

## Q6 排序、缺失與完整流程阻擋

`retrieve_normal_tissue_expression` 可選既有 ranking schema 的 `expression_median`。使用來源原生 median（該 annotation 的 donor median），不新算平均／合成指標。按 target／datasource／datatype／unit／targetFromSourceId／annotation type／celltype／原生 QC scope 分開，以 tissue 為排序軸；RNA／protein、TPM／CPM／PPB 不混排。來源值、celltype、QC 與 native pointer 保留。

同分使用穩定的原生 tissue／來源指標順序，position 只表示顯示順序；缺失、非有限／非數值 median 或不可解釋的比較 metadata 保留 unknown，排在可排序值之後。0 是可排序原值，不當缺失。沒有自定 high cutoff、specificity 替代 abundance，或從正常表現推論臨床危害。[官方 baseline expression 定義與 median 說明](https://platform-docs.opentargets.org/target/baseline-expression)。

保存 PTPN11 原生回放共 1,460 筆、357 個保守比較 scope；4 個既有 organizer 來源／方法群組。raw response 完全不變，排序與 native pointers／preparation integrity 通過。模型輸入只附該 group 的排序來源指標，不複製其他 group 的排名。

容量預查：用官方 tokenizer 對實際已準備 messages 的 content 計數，最大群組（1,343 筆）為 **2,128,292 tokens**；其他群組 226,913／223,065／177,585。這還未包含 chat template 與 output budget。官方 NIM 文件原生 262,144、延伸上限 1,048,576；hosted 實際設定未獨立確認，但本輸入已超過文件最高值。[NVIDIA context 文件](https://docs.nvidia.com/nim/large-language-models/2.0.5/day-0/get-started-nemotron-3-ultra.html)。

因此 Q6 停在預查：完整材料不能經現有 organizer 傳輸得到驗證。本輪不新增 batching 框架、不截斷／抽樣資料，也不只交 expression 冒充整題完成。安全風險材料仍是原題必要部分，沒有 fresh safety 搜尋或臨床安全結論。tokenizer／暫用 wheel 僅下載作本機容量檢查，未新增 production dependency，未呼叫 inference。

## 分階段狀態與呼叫數

| 題目 | Plan | 研究來源 | 整理／補查 | 原題結果、耗時、呼叫 |
| --- | --- | --- | --- | --- |
| Q3／Q5 | 保存 Plan 逐 operation 離線核對 | 無新來源 | 無新整理／補查 | 未解 isoform／比較範圍；fresh 0、模型 0、來源 0；不重新計原題耗時 |
| Q4 | fresh 尚未生成；runner／上下文已備妥 | 尚未開始 | 尚未開始／未評估 | auto-review 在 process 前拒絕；workflow 耗時 N/A、模型 0、來源 0 |
| Q6 | 未 fresh 生成；來源元件 manifest 僅離線加排名 | 1,460 筆舊 native 回放，非本輪 fresh | 容量預查阻擋；未補查 | workflow 耗時 N/A、模型 0、來源 0；不宣稱安全風險回答完成 |

自動審核拒絕 Q4 的原因：使用現有憑證將原題／澄清送至外部模型／來源 API，涉及資料外送與可能費用；審核未把聊天室轉達的授權視為直接 trusted user 對 fresh network execution 的明確同意。沒有改道重試。須使用者直接核准已備妥的 Q4 一次 fresh workflow，才能繼續。

## 版本、測試與交付

凍結 production SHA256：`0bec1370f0fb82f7c1142869fdb324ad94dae795287f113b9aea985a0f09fc82`；結案再核 hash 全相同。9 個 production 檔案：口袋／排序演算法、metric/runtime、executor、最小 run-scoped 澄清傳遞與 organizer 排名來源範圍。既有 repair scope 修正保留；未改 planner prompt 寫死題號／疾病／答案，未加模型階段、外部研究資料庫、Qwen 或海報操作。

12 個新增案例，全套 **441 passed / 8.13s**。保存的舊來源回放與 FakeAgent 測試不冒充真正模型能力。freeze 後未改 production 檔案，沒有 fresh 原題結果可評分。

主要稽核資料：`q3_q5_operation_audit.json`、各題 `q4_clarification.json`／`q6_clarification.json`、`clarification_provenance.json`、`pocket_native_replay.json`、`expression_component_execution.json`、`expression_native_replay.json`、`expression_token_precheck.json`、`tokenizer_provenance.json`、`frozen_configuration.json`、`fresh_execution_status.json`、`production_changes.diff`。位於 `outputs/gtc_clarified_q4_q6_20261110/`。
