# 原 Q3～Q6 四題獨立 fresh 測試（2026-11-09）

後續人工確認／離線盤點（整理日期 11/10）：使用者另確認 Q3、Q4、Q5 的「胰臟癌」
各指 PDAC／MONDO_0005184，確認記錄另存，沒有覆寫或追溯改算以下失敗結果。
其餘能力未補前沒有重跑三題。短表方案見 `docs/GTC_OFFLINE_CAPABILITY_PLAN_20261110.md`。

**四題指定實測已全部執行；四題完整研究流程均未完成。** Q3～Q5 在取證階段
阻擋，Q6 在 Planner 階段阻擋；四題 organizer／補查皆未執行，不能記為整理模型
失敗或四個已證實的科學品質失敗。沒有重跑同題批次、部分成功分支交付或降低題意。

四題 workflow elapsed 加總 **435.118 秒（約 7 分 15 秒）**，不含未另計時的 runner
啟動／版本快照開銷。共 **7 次 NIM、26 次 source wrappers**（25 success、1 ChEMBL
ReadTimeout），0 organizer、0 followup。token usage 未記錄，不估算 token／費用。

## 執行條件與版本

沿用 `tmp/run_gtc_six_diagnostic.py`，只選 `3,4,5,6`；每題新的 run、Planner、
messages 與輸出目錄，有進入取證者各自建立 Executor。只共用 SDK 連線及無證據的 schema cache，不共用
實體確認、研究結果、整理或補查材料。沒有傳入 Q2 人工確認 context、手寫 Plan
或題目答案。原題與原 frozen quality metadata 都保持原樣，rubric 不送進模型。

模型 `nvidia/nemotron-3-ultra-550b-a55b`：temperature 1、top_p 0.95、max_tokens
16384、thinking=true、stream=true；SDK max_retries=0、timeout=1200 秒。
每題最多四次既有 Planner 嘗試、一輪既有補查；每題實際只有一個 workflow。

四題同一來源版本 **V1 / f64d9997fb24…**，與人工確認 Q2 使用的程式完全一致。
版本 ID 是按排序 source_hashes manifest 計算的 SHA-256，不是假稱乾淨 Git commit。
全部單題 hashes 前後一致、最終 hashes 也一致；本輪未修改生產程式、未新增／重跑
單元測試，沒有需要離線修補的新程式根因。此前同版本的 395 tests 是既有證據，
不是本輪另跑的結果。完整 manifest／快照與參數見 configuration.json、protocol.json。

## 逐階段結果

| 題目 | Planner | 執行步驟與時間 | 模型／來源呼叫 | organizer／followup | 全題結果 |
| --- | --- | --- | --- | --- | --- |
| Q3 | 首次通過；54.046 秒，無修正 | incomplete；2 error、2 blocked；3.104 秒 | 1／8（全 success） | 未執行／未執行 | 未完成；57.152 秒 |
| Q4 | 首次通過；73.667 秒，無修正 | incomplete；1 error、3 blocked；1.470 秒 | 1／4（全 success） | 未執行／未執行 | 未完成；75.139 秒 |
| Q5 | 首次通過；83.777 秒，無修正 | incomplete；2 success、3 error、6 blocked；35.703 秒 | 1／14（13 success、1 timeout） | 未執行／未執行 | 未完成；119.482 秒 |
| Q6 | 首次未過；共 4 次均未形成可執行 Plan；183.344 秒 | 未執行 | 4／0 | 未執行／未執行 | 未完成；183.345 秒 |

Planner「通過」僅是 schema／現有操作規則通過，不代表原題所有必要條件已實作。
來源 wrapper 呼叫區間加總依序為 Q3 3.096、Q4 1.463、Q5 35.675 秒；它們與上述
executor wall time 分開。26 wrappers 包含 25 次 Open Targets 與 1 次失敗 ChEMBL，
不是精確的底層 HTTP retry 次數。全部 7 次 NIM 都收到 response，Q6 的錯誤是
操作／patch 驗證失敗，不是 API 連線失敗。

### Q3

原題：CLDN18.2 與胰臟癌的關聯，主要來自哪類證據?體細胞突變、表現量資料還是文獻?

- 模型保留 CLDN18.2 與中文「胰臟癌」兩個 entity，ID／canonical_name 都未自行確認。
- 來源確認候選 `ENSG00000066405 / CLDN18` 存在，但原 CLDN18.2 沒有在查得的
  native name／identity alias 命中，scope_status=needs_review。這不是異構型確認。
- 疾病英文字串候選涵蓋 pancreatic cancer／adenocarcinoma／ductal adenocarcinoma，
  選擇器返回 ambiguous，沒有綁定中文疾病 ID。沒有借 Q2 的 A 強塞 PDAC。
- 兩個 resolution steps error，exact pair 與 datasource breakdown 都 blocked。
  所需的同病種、異構型特異證據未取得，不能判定突變／表現量／文獻哪類為主。
  即使取得 datasource scores，它們也不是三類證據筆數或完整分布的替代品。

直接失敗條件是既有字面 name／alias 與候選選擇機制未建立所需身份，不是程式
自動讀懂定義並判定 isoform biology。沒有新根因，故停止該題額外規則／API 重試。
原始產物：`outputs/gtc_remaining_q3_q6_20261109/q3_initial/`。

### Q4

原題：列出與胰臟癌關聯分數 > 0.7、且具有已知小分子結合口袋(tractability)的標的。

- 候選英文身份 `MONDO_0021040 / pancreatic neoplasm` 經來源確認，中文原文
  exact name／alias 未命中，因此 needs_review；definition／parents 只保存，沒有
  參與自動 semantic scope 判定。其定義包含良惡性，是人工事後審核的額外範圍風險。
- resolution error 後，discovery／tractability／ranking 全 blocked，未產生符合
  `>0.7` 與 pocket 條件的標的清單。
- **另有必要步驟／參數缺口**：保存 Plan 的 filters 全是 `{}`；排序描述只說方便
  後續套用 >0.7，completion_criteria 聲稱 post-retrieval intersection，但沒有
  可執行的嚴格閾值篩選或交集步驟。不能以文字／rank 代替真正執行條件。
- discovery 描述「所有關聯標的」，現有 Executor 只取前 10；generic tractability
  label/modality/value 也不能自動當作已知物理 pocket 證據。身份確認本身不會補上
  這些能力，不能只讓使用者確認 PDAC 就宣稱此題已可完成。

本題沒有在 repair 中刪掉 filter；問題存在於首次接受的 Plan，既有「修正不得刪掉
未實作操作」檢查不等於初始 Plan 的完整需求覆蓋驗證。本輪如實記為工程未完成，
不為通過而加入新能力或額外 prompt 批次。原始產物：同目錄下 `q4_initial/`。

### Q5

原題：比較 KRAS 和 CLDN18.2 在胰臟癌上的證據概況——一個是驅動突變、一個是表面抗原，證據類型分布有何不同?

- 中文疾病候選選到 `MONDO_0006047 / pancreatic adenocarcinoma`，只能確認該英文
  實體存在，原中文 alias／範圍仍 needs_review，沒有換成 Q2 的 PDAC 確認。
- KRAS 原生身份 `ENSG00000133703` 成功；CLDN18 候選存在但不能確認 CLDN18.2，
  仍 needs_review。兩個疾病–標的 exact pairs 均 blocked，無同病種比較材料。
- 獨立 KRAS tractability 成功；KRAS 藥物步驟保留成功的 Open Targets 原生回應，
  但同一步驟的 ChEMBL target mapping 發生 **30 秒 ReadTimeout**，因此整步 error。
  最終只有 KRAS resolution 與 tractability 兩步 success；沒有部分分支整理。
- 缺乏 isoform identity／證據分布材料，不得用 CLDN18 gene、藥物數、tractability
  或 datasource score 代替 mutation／expression／literature 分布。原題的驅動突變／
  表面抗原描述也不是本輪已驗證的研究結論。

ChEMBL 失敗 call 是 `retrieve_target_drugs_kras:call_13`，請求 URL／參數、時間與
ReadTimeout 原文都在 execution.json。沒有收到 response body，故無可保存的
成功 raw_response；不捏造空結果。本輪不重跑該題或單獨補 API，因原身份阻塞仍在，
且沒有證據顯示新程式根因。原始產物：`q5_initial/`。

### Q6

原題：抑制 SHP2 或 FAK 這類 KRAS pathway 上游/旁路標的，有什麼已知的安全風險?它們在哪些正常組織高表現?

| Planner 嘗試 | 實際結果 | 時間 |
| --- | --- | --- |
| 1，full Plan | 保留正常組織表現量需求，以 proposed_new_operation／retrieve_target_expression_in_normal_tissues 表示；runtime 未實作而拒絕 | 55.670 秒 |
| 2，local patch | 嘗試移除必要表現量操作；防降級檢查拒絕 | 28.856 秒 |
| 3，local patch | 空 edits，不符合 patch schema，拒絕 | 77.813 秒 |
| 4，local patch | 再嘗試移除未實作表現量操作；拒絕 | 21.001 秒 |

沒有 final_plan、沒有來源步驟或 organizer。SHP2／FAK 身份、安全風險與正常組織
資料在這次 fresh 都未查，不能引用過去 alias probes 冒充本次已驗證。
正常組織表現量的來源取得、單位／條件與「高表現」依據尚未實作；只有人工確認
名稱也不能新增此能力。四次既定預算用完即停止，不刪題目或補跑 API。
原始產物：`q6_initial/`，raw model responses、修正輸入與 rejected patches 都保留。

## 工程判斷、凍結品質與待人工事項

工程層面四題都未完成：Q3/Q5 的 isoform 與疾病 scope、Q4 的疾病 scope 和必要
參數執行缺口、Q6 未實作的必要 expression step 都不能省略；Q5 另有來源逾時。
沒有發生將未確認中文／CLDN18.2 升為已驗證身份、刪掉正常組織要求後宣稱通過，
或把部分分支整理冒充完整成功的交付。

完整品質標準另存原樣 `frozen_criteria.json`，每題在 isolation_and_stages.json 與
current_six_progress.json 的 `frozen_full_quality_criteria` 亦獨立留存。歷史 metadata
中的 PDAC-linked 用語不構成本次 Q3～Q5 的人工範圍授權，未據此注入 PDAC ID。
四題主要研究材料／整理未完成，不能評為四次 organizer 品質失敗，也不改寫首次
六題的歷史 0/6 或把它解釋成六個已證實的品質失敗。

需統籌一次彙整處理的事項：

1. 若要繼續 Q3～Q5，須獨立確認疾病研究範圍；Q2 的 A 不適用。
2. Q3/Q5 仍需可驗證的 CLDN18.2 isoform identity 與相應證據；改用 gene-level
   CLDN18 會改變原題，不能以人工確認疾病名稱掩蓋。
3. Q4 需要真正執行 strict threshold／intersection，以及來源可支持的 pocket 條件；
   Q6 需要正常組織 expression 取得能力。這些是能力工作，不是再換 prompt 即可解決。

本輪到此停止額外修正／API 重試。沒有啟動 Qwen、海報或其他新題。

## 當前六題進度（跨版本選定的 fresh 結果，非單一受控比較）

V0=`6e67e7fd8290…`，原 11/09 六題批次 source manifest；
V1=`f64d9997fb24…`，目前 human-context 版本。完整 hashes 見 protocol.json。

| 題目／選定結果 | 版本／另行人工確認 | 工程流程狀態 | 原凍結完整品質／研究整理品質 |
| --- | --- | --- | --- |
| Q1：原六題批次 fresh | V0；無另行確認，原題自帶英文 disease／PDAC | 有界流程 completed／references_validated | 保留原標準；bounded 材料可追溯，gap 範圍／必要性仍 needs_review |
| Q2：人工確認後 fresh | V1；使用者 A，僅限 Q2 | 完整有界流程 references_validated，含整理／一輪補查 | 保留原標準；11 組 needs_review，旗標消失不等於科學缺口解決 |
| Q3：本輪 fresh | V1；無 | blocked_at_execution；未完成 | 原標準獨立保留；主要配對材料／整理未執行 |
| Q4：本輪 fresh | V1；無 | blocked_at_execution；另有必要閾值／pocket 步驟缺口 | 原標準獨立保留；條件結果與整理未執行 |
| Q5：本輪 fresh | V1；無 | blocked_at_execution；另有 ChEMBL timeout | 原標準獨立保留；比較材料不全，整理未執行 |
| Q6：本輪 fresh | V1；無 | blocked_at_planner；expression 未實作 | 原標準獨立保留；來源與整理未執行 |

Q1 選定路徑為 `outputs/gtc_six_diagnostic_20261109_network/q1_initial/`；其後的 saved
material 重整不是新 fresh Q1，沒有混入本表。Q2 為
`outputs/gtc_human_confirmed_q2_20261109/q2_initial/`。本表不能換算成同版、同人工
條件的六題通過率，也不替換歷史科學驗收分數。

## 產物與隔離證據

根目錄：`outputs/gtc_remaining_q3_q6_20261109/`。

- configuration.json、source_snapshot/、final_source_hashes.json：同版與參數凍結。
- q3_initial/～q6_initial/：原題、原始 model input／response／reasoning、Planner
  reports、Plan（若有）、execution（若有）、來源回應與錯誤、summary。
- batch_results.json、metrics.json：逐階段時間、wrapper 與模型數、實際步驟狀態。
- protocol.json、isolation_and_stages.json：四個不同 run IDs，沒有 Q2 context 檔或
  report context、Planner 輸入沒有其他五題全文、原題與 frozen criteria 保持一致。
- closeout.json、current_six_progress.json：本輪結論及跨版本六題狀態，原凍結品質
  標準獨立欄保留。25 個成功 wrappers 保存 raw_response；唯一 timeout 保存錯誤。

本輪沒有 organization snapshots／cache 重用，因四題均未進整理。所有資料只做
唯讀收尾分析；不以 source ID 相同或 SDK 連線相同認定跨題共用證據。
