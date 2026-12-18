# GTC 六題第一輪診斷（2026-11-09）

狀態：首次六題診斷、第 4／6 題修正後重測與原始 patch 回放均完成。唯一工作目錄 `D:\NCKU_Drug_Discovery`。本輪是開發診斷，
不是正式成對比較、未見題泛化測試或 NIM 服務加速實驗。

## 凍結與成功定義

執行前將原題與逐題最低交付條件凍結至
`outputs/gtc_six_diagnostic_20261109/frozen_criteria.json`，外部連線重跑副本位於
`outputs/gtc_six_diagnostic_20261109_network/frozen_criteria.json`。
實際入口為生產 `agent1_workflow.run_query`，`acceptance_case=None`；不把 rubric
或逐題答案傳入模型，不手寫／編輯 Plan。沿用最多四次 Planner 嘗試、SDK 零重試、
既有一輪條件補查。首次與通用規則修正後的 Planner 另存原始回覆與報告。

完整成功須同時滿足流程完成與預先凍結的交付條件。`references_validated`
僅代表來源欄位與引用組裝檢查，不能取代科學完整性。Agent1 只交付來源材料與
限制；療效、因果與科學充分性判斷不由本輪新增 Agent2 推論補上。

| 題 | 最低交付 | 執行前已知能力缺口 |
| --- | --- | --- |
| 1 標的 | 驗證 PDAC 身分；可追溯標的、原生關聯分數與證據維度；界定候選、已知治療與截斷範圍 | 僅 top-10 探索；關聯不是療效 |
| 2 藥物 | 藥物→已驗證標的→PDAC 證據鏈，機轉／適應症／開發狀態與來源；候選與療效分開 | 藥物紀錄跨適應症；ChEMBL 元件映射不是單一標的結合證明 |
| 3 CLDN18.2 類型 | 異構型界線；PDAC 突變／表現量／文獻原生材料及可得分母；主要類型結論的限制 | CLDN18 基因不等於 18.2；一般文獻與表現量操作未接通 |
| 4 篩選／口袋 | 嚴格 >0.7；來源支持的小分子口袋條件；原生 tractability；明確列表範圍 | 非空 filter 不可執行；tractability 不必然代表實體口袋 |
| 5 比較 | KRAS／CLDN18.2 正確身分；可比較的證據類型分布與單位／分母；使用者前提須有來源支持 | datasource score 不是各類證據筆數；異構型及 Agent2 解釋邊界 |
| 6 安全／組織 | SHP2/PTPN11、FAK/PTK2 身分；抑制劑與風險情境；正常組織表現原值、單位與高表現依據 | 正常組織表現未接通；關鍵字命中不能單獨證明風險 |

## 執行紀錄

初次受限環境在六題各四次既有 Planner 嘗試中全部回傳 `APIConnectionError`：
24 次 SDK 呼叫嘗試、0 個有效模型回覆、0 次資料庫呼叫。各題 wall time 為
0.435、0.028、0.030、0.028、0.031、0.030 秒，合計 0.582 秒。
證據：`outputs/gtc_six_diagnostic_20261109/`。這是連線阻斷，不能列為模型推理失敗。
已另用允許外部連線的相同程式批次重跑，原始失敗保留。

外部連線批次設定與逐檔 SHA-256：
`outputs/gtc_six_diagnostic_20261109_network/configuration.json`；
生產程式逐檔快照在同目錄 `source_snapshot/`，每題前後比對版本。
模型為 `nvidia/nemotron-3-ultra-550b-a55b`，temperature 1、top_p 0.95、
max_tokens 16384、thinking=true、stream=true。生產 wrapper 未收集 token usage，
不能據字數估算精確 token 或費用。

## 首次六題結果

通用 Planner 首次通過 2/6（第 1、3 題）；固定修正預算內 6/6 最終通過通用
檢查，但第 4、6 題通過時已刪除必要操作，不能算研究規格通過。
生產流程跑到整理交付 1/6；**完整流程且符合凍結最低品質：0/6**。
其他五題停止於執行階段，整理／補查屬上游阻擋，不能說是 organizer 品質失敗。

| 題 | 首次→最終 Planner | 執行／交付 | 主要問題與歸因 | 秒：Plan／工具／整理 | 模型／工具呼叫 |
| --- | --- | --- | --- | --- | --- |
| 1 | 首次通過（1 次） | 35 呼叫完成、11 組引用有效；品質未完整通過 | 8 個 unmapped 旗標，含跨組假缺口；來源截斷；泛用 organizer 內容問題 | 37.664／18.943／551.173 | 12／35 |
| 2 | mention 不符原題→第 2 次通過 | `PDAC` 解析停止；未整理 | 唯一搜尋候選 MONDO_0005184 不符合 exact-name 規則；別名驗證能力缺口 | 58.186／0.501／未執行 | 2／1 |
| 3 | 首次通過（1 次） | 中文疾病、CLDN18.2 搜尋皆無結果；未整理 | 中文／異構型解析缺口；Plan 僅 datasource scores，未有異構型原始證據比較 | 20.497／0.827／未執行 | 1／2 |
| 4 | 未實作篩選→第 3 次刪除篩選後通過 | 中文疾病解析停止；未整理 | **重大泛用修正退化缺陷**：>0.7／口袋條件沒有執行綁定；篩選能力本身未實作 | 265.239／0.366／未執行 | 3／1 |
| 5 | 首次完整 JSON 解析失敗→第 2 次通過 | 中文疾病、CLDN18.2 解析停止；KRAS 已查得但下游阻擋 | 格式失敗已由既有生成修正；異構型／證據分布能力仍未完成 | 55.944／1.638／未執行 | 2／4 |
| 6 | 未實作組織表現量、mention 不符→第 2 次刪除表現量後通過 | SHP2 有 PTPN11、SIT1 候選，解析停止；FAK／安全搜尋未執行 | **同一重大泛用修正退化缺陷**；別名解析與組織表現量能力缺口 | 84.633／0.424／未執行 | 2／1 |

總流程時間 1096.052 秒（各題 summary 的 elapsed_seconds 合計），22 次 NIM
（11 Planner＋11 organizer）、44 次來源 wrapper 呼叫（42 Open Targets＋2 ChEMBL），
0 次真實補查。模型請求／串流時間合計 1071.686 秒；來源呼叫區間合計 21.463 秒。
上表工具階段含 Python 處理，與純呼叫區間不同。來源 adapter 既有 HTTP retry
可能在 wrapper 呼叫內發生，沒有 HTTP 層請求次數紀錄，44 不宣稱為實際 HTTP 次數。
第 1 題整理與補查評估合計 551.173 秒；生產流程未單獨計時補查評估，不能另造精確值。
所有六題前後程式 SHA-256 均與初始凍結相符。

第 1 題的 183 個 prepared native records 經來源完整性檢查通過；10 個 target group
與 1 個 ChEMBL group 均 `references_validated`，各組語意覆核仍 `needs_review`。
前十名為 KRAS、TP53、CDKN2A、POLE、POLD1、TOP1、SMAD4、ACVR1、CDH11、TUBA1C；
末兩項名稱於後續原生資料核對時更正（原報告誤植 SMAD3／RPL26，原始實驗檔未改）。
這是 MONDO_0005184 的來源關聯候選，不是臨床有效標的清單。
Open Targets discovery 10/7656，ChEMBL mechanisms 20/126、mapping 也有截斷。
TOP1 組的旗標把「其餘 9 個標的未在本分組呈現」當成缺口，POLE 組也提出其他組
資料未在本封包；同輪 execution 已有這些標的的 drug／tractability 呼叫。
這些組內可見性描述不能成為全輪尚未取證的結論。POLD1 組另有範圍含糊的全域缺口。
8 個旗標全是 unmapped，沒有因假缺口而多呼叫資料庫；截斷與假缺口不能混算為
8 個獨立且必要的補查任務。

## 問題分級、修正與未完成

- **重大、泛用、已最小修正：**`natural_language_planner.py` 在局部 patch／整份重寫
  正規化後呼叫 `execution_capabilities.validate_runtime_repair`。原有未實作操作
  不得透過移除或無註冊等價綁定的可執行操作替換，讓能力缺口消失。
  不新增篩選／組織表現量來源，不改驗收門檻；阻擋維持可見，並保留較佳修正基底。
  此修正只防止已暴露的修正退化，**不宣稱能驗證任意首次 Plan 的完整研究需求**。
- **重大、泛用、未修：**跨組假缺口。提示與完整 execution ledger 已存在仍會出錯；
  自由文字缺口沒有可可靠判定全域等價的型別資料。本輪未以關鍵字刪除旗標，
  未新增語意裁判或全域缺口架構。須統籌決定後續處理，不能宣稱已解決。
- **重大、泛用、未修：**首次 Plan 的原題需求覆蓋沒有完整驗證。新版第 4 題首次
  Plan 把 >0.7／口袋篩選寫成 completion_criteria 中的 post-processing，沒有
  executable filter 仍通過通用檢查。新修正只防修正退化，不解決這個首次省略路徑；
  不以逐題答案／rubric 回饋補成盲測成功。
- **重大能力缺口、未擴建：**中文／來源別名／異構型解析、一般文獻／表現量材料、
  證據分布及篩選條件。解析器保守停止比錯配實體正確，但任務仍未完成；
  不以硬編碼 PDAC、SHP2、FAK 或 CLDN18.2 特例過題。
- **非獨立阻斷／如實保留：**既有 top-10 與 ChEMBL page 上限、重複截斷旗標、
  格式／mention 的有限修正、缺少 token usage。截斷如影響該題必要交付仍算未完整，
  不因它是既有限制而豁免成功標準。

修正前完整離線 316 passed / 5.53 s；修正後 323 passed / 5.96 s。
七個新回歸涵蓋兩種未實作操作的刪除／替換、局部 patch、整份重寫，以及既有
source binding 修正仍可使用。首次測試有一個測試斷言誤讀 initial_plan（該欄是
resume seed），已改查首次 attempt 的 candidate_plan，並通過完整套件。

修正後只重測第 4、6 題各一次至既有最多四次 Planner 預算；資料另存
`outputs/gtc_six_diagnostic_20261109_repaired/`。它們是開發修正後重測，不混入首次六題。

| 題 | 修正後實測 | Plan／工具／總秒數 | NIM／來源呼叫 | 最低品質 |
| --- | --- | --- | --- | --- |
| 4 | 首次通用檢查通過；篩選僅文字後處理；中文實體解析停止 | 43.518／0.399／43.919 | 1／1 | 未達；首次需求覆蓋缺口仍存在 |
| 6 | 4 次後 `blocked_at_planner`；第 2 次越權新步驟被既有檢查拒絕，第 3 次刪除未實作操作被新檢查拒絕，第 4 次仍保留未實作操作而未通過 | 309.010／未執行／309.012 | 4／0 | 未達；能力缺口正確保留 |

新版兩題合計 352.931 秒、5 次 NIM、1 次來源 wrapper 呼叫、0 次整理或真實補查，
品質成功 0/2；每題前後新版程式雜湊均不變。最後一次 NIM 生成等待亦完整計入。
第 6 題新檢查實際攔的是 `compile_target_safety_profile` 刪除；正常組織表現量
要求仍保留為未實作，不把安全概況組裝當新增 Agent2 能力實作。

`captured_patch_replay.json` 精確回放首次批次第 4 題第 3 次 patch、第 6 題第 2 次
patch：先按原始 base 合併，舊 runtime findings 均為空，新修正均拒絕。
此回放 0 次模型／來源呼叫，是確切錯誤路徑的工程回歸，不是新的端到端成功案例。

全工作合計（連線正常的首次批次＋兩題重測）1448.983 秒、27 次 NIM、45 次來源
wrapper 呼叫、0 次真實補查。另有先前受限環境的 24 次失敗 SDK 嘗試、0.582 秒；
不把這 24 次宣稱為服務端實際生成。模型串流時間合計 1424.170 秒，來源呼叫區間
合計 21.855 秒。未取得 token usage／費用，沒有估算。未追加更多實測。

## 證據定位

- 原始連線失敗：`outputs/gtc_six_diagnostic_20261109/`。
- 正式首次六題：`outputs/gtc_six_diagnostic_20261109_network/`；
  `frozen_criteria.json`、`configuration.json`、`source_snapshot/`、
  `batch_results.json`、`final_source_hashes.json`、`metrics.json`。
- 各 `qN_initial/`：`planner_call_1.input.json` 與 `.result.json` 是首次模型輸入／輸出；
  後續編號是既有修正；`planner.report.json` 保留每輪 candidate／錯誤／回饋；
  `plan.json` 是通用檢查最後接受的 Plan；`execution.json` 含每次來源參數／原始回覆／
  狀態／時間戳。第 1 題另有 `organization.json`、`.preparation.json` 與
  `.followup.execution.json`／`.followup.preparation.json`，後兩者存在不代表有真實補查。
- 批次 runner：`tmp/run_gtc_six_diagnostic.py`；只從儲存紀錄擷取用量：
  `tmp/review_gtc_six_diagnostic.py`。未製作海報，未啟動 Qwen 重複比較。
- 修正版另含 `production_repair.diff`、`test_executable_inventory.py` 快照、
  `verification.json`、`captured_patch_replay.json`、`metrics.json`，以及同結構的
  `configuration.json`／`source_snapshot/`／`batch_results.json`／`final_source_hashes.json`。
  `tmp/replay_gtc_six_repairs.py` 可重現離線 patch 回放。

## 正式部署成對比較前置條件

1. 先固定本輪重大問題的處置與同一程式版本、原題、提示、修正與補查預算；
   兩部署均使用獨立新聊天，保留所有失敗，逐題成對且交錯順序。
2. 本地設定已讀為 `qwen3:14b`、context 8192、生成上限 4096、temperature 0、
   keep_alive 30m。尚須保存實際 digest、量化、Ollama 版本、thinking 實參、
   CPU/RAM、預載／冷啟動狀態、finish reason、usage 與停止清理時間。
   本輪只讀硬體，GPU 為 RTX 5060 Laptop 8151 MiB，driver 581.29；
   CIM 讀取 CPU/RAM 被環境拒絕，未為取得資訊擴權，也未啟動 Qwen。
3. 以同一來源快照／凍結補查回應評估選材與補查，再區分真實連線端到端時間；
   原生資料庫波動不直接歸因模型。無法容納完整輸入須列部署容量失敗，
   不偷偷截斷或只為其中一邊改拆分。
4. 分開公布首次 Plan、固定修正預算內可執行率、最低交付完成率、材料覆蓋／
   假缺口、追溯率、必要補查完成率，以及各階段時間、實際模型／工具次數。
   涉及科學充分性的判定須有領域覆核，不用另一個模型作唯一裁判。
5. 比較結果的歸因是「現有本地 Ollama/Qwen 與託管 NIM/Nemotron 的部署組合」。
   不聲稱隔離 NIM 服務效益；本輪尚未執行新的 Qwen 對照。
