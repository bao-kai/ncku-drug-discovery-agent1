# Agent2 初版保存材料分析

更新：本文件保留初版單 slice 介面說明；全部相關證據的分批／階層分析請使用
[新版 Agent2EvidenceWorkflow](AGENT2_COMPLETE_EVIDENCE.md)。新版未注入模型時預設既有
NIM Nemotron550B；舊 `TargetEvidenceInterpreterAgent`／CLI 的 factory 沒有變更。

本版新增 Python 讀取與分析方法，供目前保存的 `run-query` 資料使用。已完成離線 model mock 契約驗證；沒有執行真模型或來源 API，也沒有驗收生醫判讀能力。原 `agent2 --evidence` CLI 仍接受舊 `Agent1RunOutput`，本版沒有新增 CLI 旗標或改變舊 loader。

## 本機讀取

```python
from agent2_material import Agent2MaterialReader

reader = Agent2MaterialReader("path/to/workflow/summary.json")
view = reader.select(
    source="open_targets",
    target_id="ENSG00000115170",
)
```

reader 核對同一 run 的 summary、execution、preparation、原始紀錄與基本索引。缺 basic_records 的舊 preparation 沿用既有 Python inventory；沒有有效 preparation 的 partial 只回傳來源入口及未分析狀態。

可按已保存、可確認的 disease/target/drug/source/study 或 snapshot_ids 切片；識別碼不明或原生無法綁定就回傳 unknown scope，不猜名稱/別名或複合體成員關係。`snapshot_ids=[]` 是明確空切片，不會變成讀取全包。disease_id 是該 run 的疾病研究背景，不能把藥物列的其他適應症變成該疾病的專屬階段。

完整 ledger 留在本機，模型只接收切片與相關狀態。未在切片中不代表全 run 未取得。模型選取不決定 Agent1 已回傳基本紀錄是否保留。來源 0/false/null、查無/未查/未提供/失敗、截斷、父基因背景、已排除結果與原生單位均保留。

表現量使用原已保存的 Python 比較群組，保留原位置、來源/方法/單位與 comparator scope，不重新計算排名，也不把整個 expression step 的原始收集內容再複製進 prompt。已存的篩選結果另以 Python reference 提供，不能稱全資料庫陰性。

## 模型分析入口

`TargetDrugEvidenceAnalysisAgent(model=...).run(reader, **scope)` 或 `run_saved(summary_path, **scope)` 會對局部材料作一次結構化分析呼叫。注入模型的介面是 `with_structured_output(schema).invoke(messages)`；離線範例見 `tests/test_agent2_analysis.py`。未注入模型時已改為 NIM550B adapter 的普通 messages JSON 路徑，不是託管 schema 功能；本次交付沒有執行 live 路徑。

此單 slice 入口仍標容量／品質未驗證，不會自動拆成多階段；大型問題應使用新版 workflow 的完整容量與覆蓋流程。NIM adapter 沿既有 tokenizer 估值，實際 hosted 容量未測；沒有裁資料、增加 context 或新建 token 框架。舊 CLI 的 Ollama factory 與 context 設定保持原樣。

模型只產生摘要、findings、引用選取、限制與研究補證提案。Python 從已選原始紀錄或既存 Python 結果供應來源與定位；摘要及各 finding 都必須有可確認的引用。未知/跨 run/超出切片的引用不能變成成功分析。這些檢查不判定所引資料是否真的支持模型的生醫敘述。

`TargetDrugLinkCard.status=analyzed` 只表示這次分析方法完成並通過結構/引用檢查；不代表原 workflow、原題、生醫結論或真模型品質通過。`analysis_runtime=injected_model` 也不等於呼叫過真 LLM。模型例外、無結構化輸出或引用錯誤回傳 `not_analyzed`，保留去敏錯誤與材料入口，沒有自動修復迴圈。

數值 confidence 保持 null，狀態沿既有 `pending_research_team_definition`。未新增證據分數、強弱權重、療效門檻或 ADMET 必填清單。

## 研究補證提案

`EvidenceRequest` 均是 `proposed_not_executed`，不直接查來源、不呼叫 Agent1、不改原 Plan。它與 Agent1 按原 Plan/來源契約找空白、沿既有工具補取材料的流程分開。

Python 依提案的結構化 source/target/drug/snapshot 選擇查找本機候選，回傳候選數、選擇條件與保存資料入口。`local_candidates_available` 只表示該範圍有材料，不表示自由文字所要求的特定實驗、效力或研究設計已被滿足；`requested_material_satisfied` 保持 unassessed。未知綁定亦不當成全 run 未取得。Agent2 不因自由文字需求而偷偷否決、執行或改寫提案。

## 驗證範圍

測試以 socket 封鎖的 fixtures 及保存 Q2–Q6 材料進行。Q2 ACVR1 六份藥物可查；Q3/Q5 保留 CLDN18.2 身分與 CLDN18 背景；Q4 保留取得範圍內空結果；Q6 只讀既存來源/排序，沒有新實測。真模型容量、分析品質與領域研究準則仍待確認。

規劃及第二次範圍審視：[AGENT2_INITIAL_PLAN_20261203.md](AGENT2_INITIAL_PLAN_20261203.md)。本輪 before/after、來源案例、mock 產物、測試及差異記錄在 `outputs/agent2_initial_20261203/`；生成產物不屬於別人重跑所需的實作檔。
