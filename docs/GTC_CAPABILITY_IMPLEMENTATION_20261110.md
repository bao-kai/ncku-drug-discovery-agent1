# Agent1 最小來源／operation 實作與驗證（2026-11-10）

**已實作並驗證數值 filter、一般文獻、正常 baselineExpression 與 organizer 內容標記
契約；沒有任何新增原題完整通過。** Q3／Q5 各一次 fresh 仍 blocked_at_execution；
Q4 的 known-pocket、Q6 的 high-abundance 定義未足，不為湊數執行原題。
沒有新增模型裁判、外部資料庫、無限制 retry、Qwen、海報或 partial-delivery 路徑。
原題、各題 PDAC 人工確認、原 frozen criteria／歷史 0/6 全部保留。

## 採納的範圍修正與官方依據

撤回前一方案把「列出」解讀為必須全庫分頁的要求。Q4 沿用既有首輪前 10 筆範圍，
filter 僅作用於已取回集合；不能把結果叫全清單。未加 Q4 全庫掃描／分頁，沒有刪掉
嚴格 >0.7 或 pocket 條件；後者尚未獲得語意足夠的執行 predicate。

| 核實事項 | 依據與實作決定 |
| --- | --- |
| Pocket labels | 官方定義 High-Quality Pocket 為 DrugEBIlity ≥0.7，Med-Quality 為 0～0.7；這是計算預測評估。**不能與 association_score >0.7 混為同一門檻**，也不能直接稱已知實驗口袋。未登記 physical-pocket predicate。[Tractability](https://platform-docs.opentargets.org/target/tractability)、[Predicted pockets](https://platform-docs.opentargets.org/web-interface/target-prioritisation) |
| Structure with Ligand | 官方指 target 與小分子共結晶。保留原生標記，但未擅自把它等同原題的「已知結合口袋」，也未額外要求座標／PDB 全齊才讀取現有資料。[官方定義](https://platform-docs.opentargets.org/target/tractability) |
| Baseline expression | 官方定義為健康、未刺激的人類 RNA／protein 表現。來源保留 bulk RNA TPM、scRNA pseudobulk CPM、proteomics PPB (iBAQ)，不可混排。原生 schema／回應已取得並保存。[Baseline expression](https://platform-docs.opentargets.org/target/baseline-expression) |
| High expression | 官方的 high specificity 與 abundance 不同；distribution_score 的表現偵測定義也不是「高表現」門檻。本輪保存數值與來源尺度，不自行設定高表現規則。[來源計算說明](https://platform-docs.opentargets.org/target/baseline-expression) |

官方 URL／核實摘要在 `official_basis.json`；GraphQL 子 schema、原生回應在
`source_probe/`。未根據非官方教學猜測單位或 pocket 含義。

## 已落地契約

| 能力 | 實際行為與界限 | 主要檔案 |
| --- | --- | --- |
| filter_targets | 沿用 filters dict：`{"all":[{"field":"overall_association_score","operator":"gt","value":0.7}]}`。只支援已登記 association score／known_drug_count 數值欄位、strict gt、AND 交集。0.7 不通過；null／缺失保留 unknown；bool、非法或非有限數值拒絕。保留 native IDs／pointers，後續取證不會從祖先 discovery 把已排除者重新加回；不同疾病不串綁。未知與不通過不混為零。 | planner_acceptance、execution_capabilities、target_evidence_inventory、plan_execution |
| retrieve_publications | 新增一般文獻 operation 綁現 Europe PMC adapter。用 referenced literal topic／已原生驗證的疾病 scope 建 query，不加 safety／negative／年份條件；20 筆、相關性排序、原始書目摘要與連結照存。CLDN18.2 是搜尋主題，不需先有 gene ID，不代表 canonical isoform resolved。人確認疾病仍須新 run 的 native ID 檢查。query／literal／search_term／identity_verified 狀態另存，不改 raw response。 | planner_acceptance、execution_capabilities、plan_execution |
| 內容 vs 來源 | 現有 organizer 可輸出 source-linked content_annotations：mutation／expression 可重疊，other／unknown 保留；Python 另填 literature／database_or_registry provenance。明標 organizer_model_interpretation，**canonical isoform identity verified 永為 false**。多 target 的已知 molecular scope 需 entity_ref，避免把 KRAS mutation 移給 CLDN18.2。沒有篇數強度、互斥比例或合成分數，也沒有獨立模型裁判。 | evidence_selection、evidence_preparation、run_nim_evidence |
| retrieve_normal_tissue_expression | 接現 Open Targets baselineExpression，保存 target／tissue／celltype／datasource／datatype／unit／quartiles／缺失及所有原生回應。按原生集合 count 完成分頁；preparation 依 target、datasource、datatype、unit 分組，coverage 可回查原生 rows。完全不做 RNA／protein 混排、high-abundance 判定或安全風險推論。 | query_opentargets、plan_execution、execution_organization、execution_coverage |

內容標記只是對本次材料的模型解讀，不是已完成完整比較。gene association 僅為
gene-level 背景；文獻關鍵字命中不是 isoform-specific 實驗證明。未分類或缺分母不能
被用來宣稱普遍「主要證據」；本輪 live 沒進 organizer，尚無 live 分類能力證據。

## 回放、邊界測試與來源 smoke

最終 **411 tests passed / 8.57 秒**。新增／調整測試覆蓋 strict 0.69／0.70／0.71 邊界、
null／bool／非法值、條件交集、跨疾病同 target ID、防止候選復活、文獻 literal scope、
內容類別與來源分軸／異實體拒絕、原生 expression 單位／缺失、錯 target、分頁停滯與
row-offset。舊「不可刪未實作 operation」測試改用仍未實作的 operations，沒有移除保護。

| 驗證階段 | 實際結果／耗時／用量 |
| --- | --- |
| 子 schema／原生預查 | 5 次 GraphQL，0 模型；取得 BaselineExpression、row、Tractability、Biosample 與一份 PTPN11 原生資料 |
| 第一次來源元件 smoke | 6 source calls，0 模型，5.138 秒；文獻成功取得 20／327 筆。expression 因分頁契約錯誤而 incomplete，原回應／版本保留 |
| 有根因的技術修正 | 原生 `index=0,1,2` 各回 500 筆，相鄰頁重疊 499 筆，證明本端點 index 是列偏移。只把 expression 變數改為累計 rowOffset；不改 Q4 取回範圍，不猜所有端點使用同一分頁語意 |
| expression 元件重測 | 4 source calls、0 模型；source 2.025 秒、含 preparation 共 2.530 秒。完整取回 PTPN11 **1460 rows**，4 assay/source/unit groups；source integrity 1460/1460 通過。不是 Q6 整題／兩標的／高表現判定 |
| 最終版本真實回應離線回放 | 0 real source／0 模型；expression 1460 rows／4 組與 publication 20 records 的原生回應不變，source integrity 通過。數值 filter 另回放過去真實 top-10 association；只是開發回歸，不是 fresh Q4 結果 |

第一次 expression 失敗是本輪確切新技術根因，保留
`source_smoke/source_snapshot_before_fix/` 與失敗 execution；只重測失敗來源元件，
沒有重跑已成功的文獻請求。最後快照與 regression 見 versions_and_verification.json。

## 凍結後原題一次測試

兩題各用自己的 PDAC 確認、新 run／messages／目錄，不注入保存 PMID 或 component
smoke 材料；同一 SDK 可共用連線，證據不共用。最多四次 Planner、一輪補查的預算不變。

| 原題 | Planner | 來源執行 | Organizer／補查 | 全流程判定 |
| --- | --- | --- | --- | --- |
| Q3 原文保留 | 3 次，223.660 秒；首次缺 resolved_disease，第二次 patch 越權被拒，第三次通過當時規則 | 4 calls／1.541 秒，incomplete。CLDN18.2 gene resolver 仍 needs_review；文獻步驟未有已驗證疾病上游而拒絕，實際文獻搜尋 0 次 | 均未執行 | **未完成**；225.204 秒 |
| Q5 原文保留 | 首次通過，52.527 秒 | 4 calls／1.470 秒，incomplete。PDAC 新查 ID／name 成功；合併 target-resolution packet 因 CLDN18.2 無候選而失敗。即使原生回應含 KRAS，也沒有可供後續使用的兩標的完整 binding；文獻與其餘下游 blocked | 均未執行 | **未完成**；54.002 秒 |
| Q4 | 不跑新原題；已知／預測 pocket 語意尚不匹配 | 只有 filter 離線元件通過；不把 predicted pockets 偷換 known condition | 未執行 | **仍阻擋** |
| Q6 | 不跑新原題；high-abundance 判定尚未確定 | 只有 native expression 元件通過；不把高特異度當高表現 | 未執行 | **仍阻擋** |

兩題 workflow wall time 合計 **279.206 秒（約 4 分 39 秒）**，4 NIM、8 source calls，
8 個 adapter 回應均成功但步驟身份／上游檢查失敗。沒有 source timeout 或新 ChEMBL
請求；先前 Q5 timeout 仍獨立保留，不能聲稱已恢復或補好。

本輪來源預查／smoke／有根因重測共 15 requests，fresh 原題另 8，合計 **23 個
source requests／wrappers、4 NIM**。官方文件 web 檢索另列，不把 web tool 或 adapter
計數冒充精確底層 HTTP 次數。token usage 未捕捉，不估算費用。未記錄全工程 wall
timer，上表只報有計時的階段，不編造總開發耗時。

Q3／Q5 仍由 Plan 把資料庫解析／join 放在文獻前；這與一般文獻元件本身可用不同。
沒有手改 Plan、移除 CLDN18.2、套用 CLDN18 ID，或交付成功分支冒充原題完成。
依同根因無進展的停止條件，不再改 prompt／規則以賭另一個結果。

## 收尾契約一致性修正與版本分開

live 結束後才修兩個有直接失敗證據的前置檢查落差：

- retrieve_datasource_scores 原本少宣告 resolved_disease／resolved_target，與 Executor
  的實際需求不符，造成 Q3 改 operation 後提早通過；catalog 現已對齊。
- 人確認 scope 的 fresh native resolution 要求，現由 Planner／Executor preflight
  共用檢查。一般未確認文字文獻主題仍不必先有 gene ID，沒有放寬／免除來源核對。

同時明確化 content annotation 的 entity_ref 契約與反例驗證。最終版本 411 tests
及上述離線回放通過，另有正向整合測試證明：先查驗人確認疾病 native ID，便能以
未解析 isoform literal 搜尋文獻，不強迫 gene ID。**沒有在這個版本重跑任何原題**。

| 版本用途 | source manifest SHA-256 前綴 | 驗證 |
| --- | --- | --- |
| 原題 Q3／Q5 凍結版本 | `779b4f99fb71…` | 408 tests；兩題 frozen fresh，各一次，均未完成 |
| 收尾最終版本 | `6cd6b1a8c4fb…` | 411 tests；真實回應離線回放通過；無新 live 原題 |

不混算版本或回寫舊分數。此次修改 11 個生產檔案（完整列表／diff 在產物中）；
沒有大重構、全套 transcript／protein mapping 或新模型階段。

仍需統籌決定的具體條件只有：
1. Q4「已知口袋」是否可接受官方明示為預測的 DrugEBIlity pocket 標記？若維持已知
   實驗位點語意，不能套現有 predicted predicate；沒有自行接結構資料庫。
2. Q6「高表現」使用哪個 assay／unit／來源分類或既定規則？現有 high specificity
   不能替代 abundance，沒有自設門檻。

Q3／Q5 不需要再確認 PDAC，也不能請使用者確認 18.2＝18。它們保留原題與來源
scope／必要材料的未完成狀態；完成材料整理／引用不等於主要證據或完整比較已成立。

產物：`outputs/gtc_capability_implementation_20261110/`，含 source_probe/、source_smoke/、
expression_smoke_after_fix/、fresh_publication_workflows/、final_source_snapshot/、
official_basis.json、production_changes.diff、versions_and_verification.json、
workflow_metrics.json、final_offline_component_replays.json、closeout.json。
