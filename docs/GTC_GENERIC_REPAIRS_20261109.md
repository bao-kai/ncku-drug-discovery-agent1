# GTC 泛用流程修正與驗證（2026-11-09）

狀態：前兩項修正、離線回歸、Q1 一次重新整理、Q2 一次 workflow 及解析層回放均完成；第三項交付具體方案。
首次六題 0/6 及先前修正後結果保留；本輪不改凍結品質條件，不啟動 Qwen 或海報。
唯一工作目錄為 `D:\NCKU_Drug_Discovery`。

## 1. 跨組材料與缺口

根因：現有全輪 ledger 可見，但缺口只有自由文字與局部 evidence_ids；Python
不能把「本組未附」與「本輪未取得」可靠區分。單靠提示已在實測失敗。

最小變更是 `execution_coverage.py` 與現有整理／補查路徑的串接：

- 以原生 disease/target/pair、source、material kind、call ID、JSON pointer 建立
  coverage_id；保留 collection 狀態、原始筆數、snapshot／群組與來源 URL。
  明確區分 collected、partial、empty_result、source_error、not_collected。
- 缺口可引用 `coverage_refs`：coverage_id、subject_ref、source、material_kind，
  以及可選的原生紀錄內 required_pointer。Python 驗證整組鍵相符，不讀缺口文字猜測。
- 「集合已取得」不代表所需細節已取得。欄位未指定、欄位缺失、部分紀錄缺欄位、
  集合截斷、查無結果分別保留；不把零筆或截斷視為補齊。
- 原始模型回覆與旗標保留，另存 initial_coverage_decisions。沒有結構引用的舊旗標
  是 `coverage_unmapped_requires_review`，不靠關鍵字刪除或自動判成全輪未取得。
- 同一 native subject/source/material 的已存 snapshots 可透過既有 context／一輪
  重整理重用，原來的引用驗證與 source integrity 檢查仍執行；不新增 LLM 裁判。
  新取證仍只使用原有的 grounded followup catalog，不增加資料來源或自由查詢。

`tests/fixtures/gtc_coverage_native.json` 保留原 Q1 的原生回應子集，包含 TOP1、
POLE、POLD1、空 CDKN2A 與截斷集合，以及原始問題旗標。工程回放加入的 typed refs
是測試註記，沒有宣稱它們是舊模型輸出，也沒有回寫舊結果。
11 項新增回歸已通過：三個真實問題、錯誤 subject/source/material、截斷、空結果、
缺欄位、來源錯誤與未執行，以及零網路快取重整理。全套 `pytest tests`：
**334 passed / 5.53 s**。首次以 repository root 收集測試時，歷史輸出目錄的
test_*.py 快照被 pytest 當成測試而導致 import error；正式回歸明確指定 `tests/`，
未改動歷史快照或周邊測試設定。

真實模型批次：`outputs/gtc_generic_repairs_20261109/coverage_q1/`。
輸入是原 Q1 的 `execution.json`，SHA-256 與當前生產程式逐檔快照在 configuration。
**此為重新整理，沒有 Planner，不能當成新的端到端成功**。原 execution 的 35 次
來源呼叫不重抓，既有 followup catalog 也沒有可新查候選；最多一輪快取重整理。
本批次期間不修改生產程式。逐組回覆、準備輸入、初次／最後結果均保留。

實測完成：**572.503 秒、12 次 NIM（11 次初次整理＋1 次重整理）、0 次新來源呼叫**。
11 組來源引用有效；183 個 prepared native records 完整性通過；批次前後 source hashes
相同。ACVR1 組透過既有一輪途徑，重用 9 個其他 association snapshots 與 20 個
ChEMBL snapshots（兩筆 reuse 請求，29 個快照，只重整理該組）。

初次與最後各 11 個旗標；coverage 分類皆為 **9 個 partial、2 個 empty_result**。
已核對保存問題涉及的 TOP1／POLE／POLD1：本次沒有把其他組已取到的 drug／tractability
材料說成全輪未取得。這是本次有範圍的模型觀察，不是泛化假缺口率 0 的證明。
旗標數比舊版 8 個多，不能以數量單獨評估好壞；目前主要重複集合截斷，另有
CDKN2A、CDH11 的零筆 drug 查詢。原有 followup.requests 仍有 `unmapped`，其意義是
沒有來源工具補查 binding；最後旗標另有 typed coverage 判定，並非不知是否已取證。

**限制仍保留：**模型多次把 whole-call `/disease/associatedTargets`、`/mechanisms`
填在應為 native-record-relative 的 required_pointer。Python 找不到該位置的欄位，
沒有把細節判成已取得；partial／empty_result 分類來自原生 collection metadata，
不依這些錯誤 pointer。這是欄位定位的模型問題，尚未通過欄位級缺口判斷驗收。
不追加同題實測，不把本次引用／coverage 範圍檢查當作原 Q1 科學完整成功。

後續另加入 coverage index 與原 execution scope 的重建一致性檢查；原 Q1 最後的
prepared input 以此檢查回放通過（183 records）。此項是離線驗證，沒有再跑 Q1。

## 2. 可信來源別名解析

官方 GraphQL schema 與原始 identity 回覆已保存於
`outputs/gtc_generic_repairs_20261109/alias_probe/`。
4 次 schema introspection、12 次候選／identity 來源 wrapper 呼叫，0 次模型。
Disease.synonyms 提供 terms/relation；Target.synonyms 提供 label/source。

已確認原生資料：PDAC 是 MONDO_0005184 的 hasExactSynonym；SHP2 是 PTPN11
的來源別名，而保存的另一候選 SIT1 沒有相同別名；FAK 的原生候選中有 PTK2
精確別名。CLDN18 identity 沒有 CLDN18.2 精確別名。這些觀察只用於驗證，不是
生產字典或特定疾病規則。

已實作共用方式：保留既有精確搜尋名稱路徑；名稱不符時，以原文／字面括號別名
對照每個候選 identity 的可信精確別名，唯一符合才選 ID。疾病的 related／broad／
narrow synonyms 不作等價依據；取得候選詳情失敗或多個候選同樣符合時保留未解析。
PlanExecutor 的來源呼叫仍納入同一 execution audit，不用模型猜 ID 或唯一候選即接受。
Q6 僅驗證解析層，不為尚缺正常組織功能重跑整個 workflow；Q2 最多一個新版批次。

`query_opentargets.choose_source_candidate` 同時由既有 standalone resolver 與
PlanExecutor 使用。identity 回應 ID 必須等於所查 candidate ID；每個候選都檢查，
精確別名唯一符合才選；PlanExecutor 重用選中候選已查的 identity，不再多查一次。
結果保留匹配詞、原生 JSON pointer、別名來源、選中 identity call ID 與所有候選
identity call IDs。沒有模型翻譯、硬編碼 PDAC／SHP2／FAK 字典或 CLDN18.2→CLDN18 退回。

來源別名 11 個回歸與新 coverage provenance 回歸通過，完整離線套件
**346 passed / 7.16 s**。包括真實保存候選的唯一已證別名、多候選唯一匹配、
未證實的唯一搜尋候選、三類非 exact 疾病 synonym、兩個已證別名衝突、錯誤 identity
及 CLDN18.2 異構型反例。多義衝突是明確標記的合成反例，沒有當成真實來源現況。

原始 Q2 的 PDAC mention 解析層回放：**通過**，2 次快取 wrapper 操作、0 次新
來源／模型。原始 Q6 的 SHP2＋FAK 解析層回放：**通過**，9 次快取 wrapper 操作、
0 次新來源／模型，分別取得 PTPN11 與 PTK2，並保存來源匹配 pointer。
這些是使用實際來源回應的離線 resolver fixture，不是新的自然語言完整 workflow。

原 Q2 的唯一新版 `run_query` 批次：**未完成**。Planner 首次 mention 不符合原題，
第 2 次修正後只保留「胰臟癌」；沒有把原題另處的 PDAC 保留為同一實體的別名。
Open Targets 中文搜尋零候選，故 **77.952 秒、2 次 NIM、1 次來源呼叫**後
`blocked_at_execution`；整理／補查未執行。Planner 77.550 秒，工具階段 0.400 秒。
本次沒有進入 PDAC source-alias 路徑，不能稱為「別名修正已使 Q2 workflow 成功」。
根因是 Planner 選出的 mention 丟失可用英文別名，而該來源沒有提供中文名稱匹配。
原題中分散的中文疾病與縮寫之同義關係，不能只憑模型宣告或硬編碼確認。
本輪按指示不新增中文翻譯／跨 mention 同義建構、不盲目再跑。

本輪兩個模型批次均使用既有 Nemotron 設定（temperature 1、top_p 0.95、16384
max_tokens、thinking=true、stream=true；SDK max_retries=0），沒有傳入逐題 rubric。

## 3. 首次 Plan 文字承諾與執行綁定

現有 QueryManifestV2 的 evidence_requirements、completion_criteria 都是
`list[str]`。ResearchPlanStepV2 雖有 operation、filters、ranking、aggregation，
卻沒有 requirement→step／參數的參照；通用 validator 只能驗證已出現的操作。
因此無法可靠識別「completion_criteria 承諾 post-processed filter，但沒有 executable
filter」；重用第 4 題 rubric 或語言關鍵字規則會成為題目特例，不能算通用修正。

本輪不新增 Manifest 或模型審查，**需求覆蓋仍待人工審核**，即使 runtime checks
通過也不標為已驗證原題。最小後續方案供統籌決定：

1. 以新契約版本加入需求項，包含 requirement_id、原題連續 span、需求的結構描述，
   以及 bindings（step_id、operation、可執行參數路徑）；保留 unsupported／needs_review。
2. Python 只驗證引用存在、來源／metric／參數已有執行綁定；未實作 filter 或資料
   操作維持 unsupported。自由文字不構成 binding，也不新增 filter 實作。
3. Planner 自己列出的需求不能證明原題已全覆蓋。完整性須由人工確認已凍結需求清單，
   或另經授權的獨立需求抽取與審查；後者仍須保留不確定性，不能由模型自證通過。

這需要新的通用需求覆蓋契約，超出前兩項最小修正，本輪只提出方案與限制。
先前的防 patch 刪除檢查仍保留；它只防修正退化，不能替代首次語意覆蓋檢查。

## 可追溯性與帳務

所有新產物置於 `outputs/gtc_generic_repairs_20261109/`。原始六題與先前修正批次不覆寫。
上輪報告末兩個候選名稱誤植已按原 execution 更正為 CDH11／TUBA1C，原始實驗檔未改。

| 項目 | 結果 | NIM 次數 | 新來源 wrapper 次數 | 時間／範圍 |
| --- | --- | --- | --- | --- |
| Q1 saved execution 重新整理 | 引用與本次跨組 coverage 檢查通過；科學完整未驗收 | 12 | 0 | 572.503 s（模型串流 570.455 s） |
| 官方 schema／別名探查 | 原生資料確認，可重放 | 0 | 16 | 12 次 identity/search 合計 4.401 s；4 次 schema 未逐 call 計時 |
| Q2 新版 workflow | 中文 mention 搜尋零筆而停止 | 2 | 1 | 77.952 s（模型串流 77.547 s；來源 call 0.394 s） |
| 原 Q2 PDAC resolver 回放 | 通過，2 個快取來源操作 | 0 | 0 | 離線解析層，未計性能 |
| 原 Q6 SHP2／FAK resolver 回放 | 通過，9 個快取來源操作 | 0 | 0 | 離線解析層，未計性能 |

本輪總計 **14 次 NIM、17 次新來源 wrapper 操作**；Q1 原有 35 次來源未重抓，
11 次 resolver 快取回放操作不算新網路請求。兩個模型批次流程時間相加 650.455 秒，
模型串流時間合計 648.002 秒；探查在 Q1 等待期間進行，不將相加值冒充整輪經過時間。
來源 adapter 內部重試的 HTTP 次數未另計，wrapper 次數不是精確 HTTP 次數。
token usage／費用仍未取得，沒有推算。沒有第二次 Q1／Q2 新批次。

主產物：`coverage_q1/{configuration,summary,organization}.json` 及 preparation／followup
檔、`alias_probe/{identity_schema,synonym_schema,native_alias_calls}.json`、
`alias_q2/{configuration,batch_results,metrics,final_source_hashes}.json` 與 `q2_initial/`、
`alias_resolver_replay/`、`pdac_resolver_replay/`。
`production_changes.diff`、`verification.json`、`test_snapshots/*.snapshot.txt` 保留修正與回歸。
Q1、Q2 各自批次的程式 SHA-256 前後一致；Q1 後增加 alias 與 coverage integrity
檢查，兩個版本各有自己的 source_snapshot，不混作同一版本。

可交付給統籌的判斷：前兩項有明確工程回歸；Q1 有一次真實模型的有限範圍通過；
alias 有官方原生資料與解析層回放通過；Q2 真實 workflow 仍失敗，Q6 原題仍缺正常
組織材料；首次 Plan 的原題覆蓋、欄位 pointer 準確度、科學完整性均仍待審核。
**首次六題的完整成功率仍為原紀錄 0/6，不因本輪元件結果改寫。**
