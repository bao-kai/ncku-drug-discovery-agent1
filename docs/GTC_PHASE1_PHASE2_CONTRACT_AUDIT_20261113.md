# GTC 歷史結果盤點與契約對照

2026-11-13。範圍為已保存前段六題與後續診斷、現行 Agent 1 的 64 個 canonical operation、24 個執行綁定，以及 Planner 修補和 Organizer 契約。以下以當次保存紀錄判定歷史結果，以此次凍結快照判定程式現況。

## 第一階段：問題和目前狀態

| 分類與問題 | 原始證據 | 根因與已修正內容 | 待驗證或剩餘問題 |
|---|---|---|---|
| 連線：首次六題皆未進模型 | [六題診斷](GTC_SIX_DIAGNOSTIC_20261109.md)，`outputs/gtc_six_diagnostic_20261109/` | 24 次 SDK 連線失敗、0 有效回覆、0 來源呼叫。其後另以可連線環境取得有效回覆，原失敗保留。 | 該批次無模型品質可判。 |
| Q1：引用通過，生醫未完整驗收 | [Q1 審查](GTC_ISOLATION_PDAC_AUDIT_20261109.md)，`outputs/gtc_six_diagnostic_20261109_network/q1_initial/` | 11 組引用通過。TOP1／POLE 把組內不可見誤當全輪缺口，另有真實截斷。後續 typed coverage 與同 run cache 能定位部分旗標。 | 自由文字旗標與來源充分性未全面驗證。只重整理的 coverage run 保持獨立。 |
| Q2：Planner mention 與疾病身份 | [Q2 確認與實跑](GTC_HUMAN_CONFIRMED_Q2_20261109.md)，`outputs/gtc_human_confirmed_q2_20261109/q2_initial/` | 初期 mention 不忠於原題、來源 exact alias 未過，候選英文身份也不足以確認中文範圍。後續採逐題人工 PDAC scope 加 native ID 驗證。獨立 run 引用通過。 | 11 組內容仍待審。候選藥物、適應症和 PDAC 療效須各按來源驗證。 |
| Q3：能力缺口與 Planner／修補 | [後續實測](GTC_CAPABILITY_IMPLEMENTATION_20261110.md)，[受限修補](GTC_PREREQUISITE_SCOPE_FIX_20261110.md) | 中文疾病歧義、CLDN18 候選無法證實 CLDN18.2。後續已允許未解析 isoform 作一般文獻 literal，並補 datasource-score prerequisites 與 scoped provider repair。保存原題 run 的缺疾病依賴及 patch 拒絕可重現。 | 未作新完整實跑。異構型原生證據、可比證據分布及「主要類型」仍不足。 |
| Q4：Planner／篩選能力 | [原始失敗](GTC_REMAINING_FOUR_20261109.md)，[有界空集修正](GTC_Q4_EMPTY_RESULT_FIX_20261110.md) | 初期 repair 刪除未支援的必要篩選；另有首次 Plan 把條件只寫在文字。已防未支援能力被修補移除、實作 strict gt 及原生口袋旗標，使用者確認納入預測、分開標實驗結構；原生已評估零筆可合法輸出空選材。 | 首次 Plan 是否完整覆蓋原題尚無通用語意驗收。查詢範圍為前 10。 |
| Q4：最新完整實跑 Organizer／補查 | [原始實跑](GTC_Q4_FINAL_FRESH_20261110.md)，[離線修正](GTC_Q4_POSTRUN_PARITY_20261110.md) | **1087.856 秒，未完成**。10/7656 取回範圍內判定 0 符合、0 未知。CDKN2A 將集合 metadata 引用為分子內容，舊 schema 可選但驗證器拒絕。POLD1 截斷旗標引發一次無新來源快取重組。實跑後對齊 compact schema，避免該類重組，480 tests 與保存結果回放已過。 | 離線版本未 live。保存錯誤回覆仍拒絕，原實跑未完成。 |
| Q5：身份、Planner 格式、來源逾時分開 | [原始取得](GTC_REMAINING_FOUR_20261109.md)，[後續 run](GTC_CAPABILITY_IMPLEMENTATION_20261110.md) | 初輪 JSON 失敗後曾修到結構通過，仍卡疾病及 CLDN18.2。另一輪 ChEMBL call 13 ReadTimeout，獨立於 KRAS native 身份／tractability 可取。後續逐題 PDAC 可查驗，但合併 target resolver 仍因 isoform 無完整 binding，下游阻擋。 | 未重測 ChEMBL timeout，未完成原題證據比較或 Organizer。 |
| Q6：Planner／表現量能力與封包 | [原始失敗](GTC_REMAINING_FOUR_20261109.md)，[表現量修正](GTC_CAPABILITY_IMPLEMENTATION_20261110.md)，[來源準備及量測](GTC_PHASE1_Q4_Q6_20261110.md) | 初期未實作 expression，修補刪除或空 patch，另有別名歧義。後續接 native expression，修正列偏移後 PTPN11 元件取得 1460 筆。PTPN11 與 PTK2 已個別核實，安全性只取首批候選。12 封包最大單次 724185 input，另有 16384 輸出預留及未知 framing。使用者已同意在同來源、同測量方法與單位內做相對排序，不同方法分開呈現。 | 尚未驗證完整同 run Q6、模型帳號可接輸入與生醫風險解讀。未建立或驗證絕對高表現門檻，這不在目前要求內。 |

`CURRENT_PROBLEMS_AND_SOLUTIONS.md`、`IMPROVEMENT_BACKLOG.md` 已標明 executor／來源現況及歷史提案。現行 `PlanExecutor`、四來源、既有補查和引用驗證已落地，跨來源通用政策、科學裁判及持久化改造仍屬獨立議題。

## 第二階段：operation 對照

「已一致」指該有界執行契約與規則一致。「已對齊」表示此次修正了文件、可選項或實作落差。「定義缺漏」表示行為存在但仍缺可用於其他 operation 的輸出定義，或產品界線未確認。

| 已接綁定的 operation | 來源、必要輸入與實際輸出 | 判定 |
|---|---|---|
| `resolve_disease`, `resolve_diseases`, `resolve_target`, `resolve_targets`, `resolve_disease_target`, `resolve_disease_targets` | Open Targets。明示相應類型的 entity refs，以 native identity 資料建立 binding。英文候選存在不等於原 mention 範圍已確認。相同型別的單複數共用解析，依 refs 迭代。 | 已一致於類型與身份契約。命名的單複數是否要強制數量屬既有相容性決策，保留。 |
| `discover_targets`, `discover_targets_per_disease` | Open Targets。已驗證疾病 refs，逐疾病取至多 10 筆，含 association、候選與截斷。 | 實作相同。已將 canonical 優先規則明文化於 alias map，Planner 演示只列真正 alias。歷史驗收等價仍保留。 |
| `retrieve_exact_pair`, `retrieve_exact_pairs`, `retrieve_datasource_scores` | Open Targets。指定一個已解析疾病與明示的已解析標的，單數版只允許一個標的。回傳總分、datasource 分數與來源。後兩者共用輸入及 adapter 輸出。 | 已對齊每個 ref 的上游檢查。移除 exact-pair 由 discovery 候選暗中派生標的的路徑。 |
| `retrieve_target_drugs`, `retrieve_tractability` | Drugs 可用 Open Targets 或 ChEMBL，後者先查 Open Targets protein accessions 再查 bounded ChEMBL mapping／mechanisms。Tractability 用 Open Targets。以已解析標的或上游候選取原始材料，來源分開。 | 已明示 ChEMBL 的額外 Open Targets 請求。既有 ChEMBL component mapping 與療效界線保留。 |
| `retrieve_normal_tissue_expression` | Open Targets，已解析標的或候選。取得 native 表現量及完整可得頁面，可在 native 同範圍按 median 排序。 | 已一致。Q6 依已確認的同來源、同測量方法與單位做相對排序，不同方法分開呈現。絕對高表現門檻不在目前要求內。 |
| `retrieve_clinical_trials`, `retrieve_clinical_stage`, `retrieve_trial_status_and_stop_reasons`, `retrieve_trial_terminations` | ClinicalTrials.gov，明示 refs 轉搜尋條件，首頁最多 20。保留 native 試驗與 stage／status／reason 欄位，缺值不推斷。只有 terminations 加 `TERMINATED`。 | 已對齊空 refs 與 phase 說明。後兩項無另立的 provides，且 stage 無 drug-program 彙整。 |
| `retrieve_publications`, `retrieve_negative_publications`, `retrieve_safety_evidence` | Europe PMC 文獻首 20。Safety 也允許 ClinicalTrials.gov 原生候選。須明示 refs；文字主題可用 literal、無 gene ID。 | 已對齊空 refs 與候選語意。Negative publications 未提供獨立已驗證的負面結論或下游 capability。 |
| `filter_targets`, `rank_targets`, `stratify_target_evidence_layers` | 本地執行。Filter 用上游 association、strict gt／原生 pocket is_true；rank 用現有候選或 exact-pair 等 association rows；stratify 用 association、drug、tractability 原資料。 | 已對齊 filter/rank 的 known_drug_count 來源與 exact-pair ranking 前提。保留 unknown 與已篩範圍。 |

下列 40 項是 catalog 規劃詞彙，沒有現行 runtime binding。Planner execution mode 以 `execution_capabilities.SOURCES` 顯示可執行部分。規劃 schema 保留 operation ID 和提案能力，runtime 拒絕其執行。

| 未支援範圍 | Operations |
|---|---|
| 解析 (3) | `resolve_disease_and_drugs`, `resolve_drug`, `resolve_target_variants` |
| 取證 (12) | `retrieve_approved_indications`, `retrieve_associated_diseases`, `retrieve_datasource_evidence`, `retrieve_disease_drugs`, `retrieve_drug_targets`, `retrieve_evidence_by_type`, `retrieve_genetic_and_somatic_evidence`, `retrieve_genetic_evidence`, `retrieve_interventions`, `retrieve_mechanisms`, `retrieve_mechanisms_and_modalities`, `retrieve_target_cancers` |
| 比較與串接 (10) | `compare_association_evidence`, `compare_disease_rates`, `compare_evidence_types`, `compare_pdac_rank`, `compare_targets`, `integrate_safety_and_expression`, `intersect_targets`, `join_cross_indication_paths`, `join_disease_target_drug`, `normalize_comparison_dimensions` |
| 專項篩選與排名 (8) | `filter_first_in_class_candidates`, `filter_phase2_not_pdac_approved`, `filter_supported_without_clinical_drug`, `rank_candidates`, `rank_datasource_contributions`, `rank_diseases`, `rank_mechanism_categories`, `rank_opportunities` |
| 分類與彙整 (7) | `aggregate_category_distribution`, `aggregate_failed_programs`, `calculate_coverage_rates`, `classify_kinase_targets`, `classify_mechanism_categories`, `classify_termination_reasons`, `define_coverage_denominators` |

### Planner、repair 和 Organizer

- Planner 執行目錄、來源與方法分別引用 `OPERATION_TABLE` 和 `SOURCES`。rules 的 capability 檢查處理 DAG，新增的 exact-pair runtime 診斷補足 entity-ref 綁定和基數，透過既有 `missing`／`input_entity_refs` 限定 provider repair。未註冊等價不可替換，已存在但屬其他實體的 resolver 不可借用。無明示 refs 不自行猜補。Catalog 保留通用資源邊界，原題覆蓋的判定需另行定義。
- Organizer 輸入保留 raw record／metadata、source subject 與 typed coverage refs。此次把舊 expanded schema 也限定 content annotation 只能選原生資料。Compact schema 共用 evidence enum 並排除 metadata。一般 claims／review flags 仍可引用 metadata。組裝持續核對來源、標的範圍，且不把 gene-level 背景標為 verified isoform。
- `source_material_v4` 的空回應許可由同 run Python 原生重算提供。未知、錯誤、偽造結果與不符合條件的非空集合維持原驗證。此次對已評估篩選輸入加上既有 explicit followup request 的優先權，保留已註冊的補料請求。原有一輪補查、原旗標與快取稽核軌跡維持。
- 未定案事項包括獨立/重疊 operation 的未來命名、來源優先順序、是否需要 program-level phase、異構型驗證與「證據主要類型」分母，以及自由文字缺口的科學審查。Q6 的相對排序口徑已確認，待驗證的是完整流程與生醫風險解讀。絕對高表現門檻未驗證且不在目前要求內。

## 驗證與主檔

生產修正集中在 `planner_acceptance.py`、`execution_capabilities.py`、`natural_language_planner.py`、`plan_execution.py`、`evidence_preparation.py`、`filter_assessment.py`。回歸涵蓋 exact pair 的外實體及缺 ref 反例、來源限定 drug count、exact-pair 結果可排名、expanded schema metadata 反例、明確補料請求，以及已保存的 Q3 prerequisite patch、Q4 原生回應與原始失敗。

完整離線回歸 `pytest tests` 為 **482 passed / 13.41 s**。獨立回放原次 Q4 10 組保存回應，原本的 1 組錯誤仍被拒絕，截斷旗標保留，沒有額外快取重組，整體維持 incomplete。已保存 `tests.xml` 與 `replay.organization.json`。

驗收收尾新增非空 `retrieve_exact_pairs` mock 正例，驗證兩個標的依 0.82、0.31 降冪排序，保留各自的疾病 ID、標的 ID、來源呼叫與欄位位置。全程只有三次身份解析與兩次 exact-pair 呼叫。針對 `tests/test_plan_execution.py` 重跑 **18 passed / 0.58 s**，結果另存 `tests.exact_pair_closeout.xml`。生產程式沿用上述 after 快照。

快照以 SHA-256 逐檔凍結在 `outputs/gtc_contract_audit_20261113/before/` 及 `after/`，版本分別為 `d19ddf5779761ca2ac2a22fa6dd12135a485f8cddf52f24e2a37b01088cb3271` 與 `7d8ac9bfe907ed7749d4709e0d2610fe7f77bb38077512b9f655c6a534fec60f`。原始 run 與歷史快照沿用各自版本。此次無模型／來源 API、無海報改動。沒有新模型表現或生醫充分性結論。
