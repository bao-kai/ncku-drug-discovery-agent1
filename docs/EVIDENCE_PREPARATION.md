# 證據整理模型的呼叫前準備

此步驟接在已保存的工具查詢結果之後，產生每組證據的模型輸入。
完全在本機執行，不需要 API Key，不呼叫 LLM，也不新增資料庫查詢。
這是證據整理功能的呼叫前部分，不代表 QueryManifestV2 通用執行器已完成。

## 執行方式

在 `D:\NCKU_Drug_Discovery` 的 PowerShell 執行：

```powershell
.venv\Scripts\python.exe evidence_preparation.py `
  --evidence outputs/agent1_APP_full_evidence.json `
  --followup outputs/evidence_followup/APP_NCT04241068_20261106.json `
  --output outputs/evidence_preparation/APP_ready_for_source_material_20261107.json
```

`--evidence` 使用現有 `Agent1RunOutput` 格式。`--followup` 可省略；提供時，
使用已完成或仍有缺口的 `EvidenceFollowupCase`，不會重新執行補查。
輸出不得覆蓋輸入。錯誤輸入或補查來源無法對應時，不產生新的準備結果。
既有同名輸出若存在，不代表本次準備成功，應以指令退出狀態為準。

## 資料處理

1. 保存每筆原始紀錄，包括空值、原生欄位、來源 ID、URL、時間與來源 run。
2. 已保存的補查結果必須與原 run 的 disease/target、原始紀錄內容及來源對應。
   原始資料與補查資料分開保存，透過 snapshot ID 連結。
3. 依來源、datasource、disease、target 與藥物名稱分組。明確的原始
   disease/target ID 優先；缺少時使用查詢範圍，不視為額外的關聯證據。
   藥物名稱只正規化大小寫與前後空白，不推斷別名、不建立假藥物 ID。
4. 統計各欄位 populated / null / empty / absent 數量及頂層 scalar 值分布，保留原始擷取總數、
   截斷狀態、警告及分數。這些是資料盤點，不是品質評分。
5. 產生每組的 system/user messages、預期回傳 schema 與序列化訊息位元組數。
   所有本組紀錄都會提供；補查與其原紀錄互為可追溯的 context。

目前不做剪枝、抽樣、欄位刪除、靜默截斷或同義藥物解析。
空來源仍保留其擷取狀態，但不虛構一組模型工作。

## 準備結果

| 欄位 | 用途 |
| --- | --- |
| `stage` / `model_invoked` | 固定為 `ready_for_model` / `false`，避免誤認為完成推論。 |
| `query_context` / `source_collections` | 原查詢實體、來源分數、擷取數量與限制。 |
| `source_records` | 完整來源快照，包含原生紀錄。 |
| `source_field_claims` | 既有 Python 直接複製的事實，保留原補查格式。 |
| `collection_review_flags` / `supplemental_requests` | 既有缺口、解決狀態與補查結果，不混入新的模型判斷。 |
| `groups` | 分組鍵、原紀錄與 context 的 snapshot IDs、欄位盤點及 Python 統計。 |
| `model_inputs` | 每組可交給未來模型介接層的 messages、response schema 與大小。 |

`response_schema` 是提示與 Python 驗證使用的格式，不代表特定 NIM 端點
支援原生 JSON Schema structured output。此處不指定模型、生成參數、
自動重試或呼叫批次；尚未送出任何 API 請求。

## 接上 NVIDIA 模型

`run_nim_evidence.py` 是模型呼叫入口，不需手動複製官網範例。
SDK 已安裝在專案的 D 槽虛擬環境；新環境可使用 `requirements.txt` 安裝。
在專案 `.env` 已保留空白欄位，填入自己的金鑰：

```dotenv
NVIDIA_API_KEY=你的完整金鑰
```

儲存後，在專案目錄執行：

```powershell
.venv\Scripts\python.exe run_nim_evidence.py
```

程式讀取上面產生的 APP 準備檔，從快照重建目錄，只呼叫整理模型處理第一組證據一次，
再執行 Python 檢查。額外的模型初查已依使用者要求移出預設流程。
使用 NVIDIA endpoint 與 `nvidia/nemotron-3-ultra-550b-a55b`，
保留使用者提供的官網範例參數：temperature=1、top_p=0.95、
max_tokens=16384、enable_thinking=true、stream=true。
金鑰只從環境變數或專案 `.env` 讀取，不寫入程式或輸出結果。
原本 Ollama Planner 的 provider 設定不受影響。

SDK 自動重試關閉，避免失敗時暗中重複請求。
網路操作 timeout 為 1200 秒；這不是整段串流的總執行時間上限。
兩個展示案例的實測結果見 PROJECT_STATUS.md。

結果保存到 `outputs/evidence_organization/APP_nim_group_1.json`：

- `reasoning_text` 與 `response_text` 分開保存，不把推理文字當成 JSON。
- `structured_output` 只在 JSON 與來源引用檢查通過後填入。
- `references_validated` 僅表示格式與來源引用有效，不代表科學敘述已驗證。
- API 錯誤、非正常結束、JSON/引用錯誤分別標示；已收到的內容仍保留供診斷。
- 不自動改寫或重送失敗答案，也不一口氣執行全部 24 組。
- 預設不呼叫模型初查、不產生新的 `.semantic.json`；歷史實驗與輸出保留供回查。
- 另外保存同名 `.verification.json`，未經語意審查的項目保持 needs_review。

首次真實模型測試已完成並揭露內容錯誤；查驗範圍、原始結果與修正依據
見 `docs/EVIDENCE_VERIFICATION.md`。引用存在不等於措辭受到來源支持。

## 現行整理合約 source_material_v2

Python 從本次來源原生的 NCT 識別欄位建立 `subjects`，並用原題明確指定的
NCT 縮小範圍。缺口的 `subject_ref` 指向研究對象；只有一個對象時可省略，
Python 會自動指定並加入該對象已有的來源 `evidence_ids`。多個對象時必須選擇，
不因共用 Q1 或藥物名稱而推測。若原題指定的研究沒有已取得來源，保留對象與
空連結，不接到其他研究。明確矛盾的試驗來源連結會被拒絕。

目前這項對象綁定處理 NCT 試驗，不宣稱已支援所有疾病、標的或文獻對象。
模型原始回應與 Python 組裝結果分開保存；來源驗證會重新組裝以檢查結果。
這項修改不自動執行補查，也不表示來源一定存在所缺資料。舊 v1 結果依舊合約驗證。

## 歷史整理合約 source_material_v1

缺口來源連結：Python 會將 `missing_material` 中明確出現的 NCT、PMC 或
帶 `PMID` 標籤的識別碼，與當次 catalog 的原生識別欄位精確比對，將相符
來源加入該缺口的 `evidence_ids` 並保留去重後的模型原有選取。沒有識別碼
或沒有相符來源時不推測；同一個 Q1、藥物或群組不足以建立連結。一般數字
不視為 PMID，且不依文字片段連結不同試驗。整個原生文獻清單仍依原有
catalog 粒度保存。原始 `response_text` 不變，因此可區分模型選取與
Python 組裝結果。這項處理只建立追查位置，不代表缺少的結果已取得。

Agent 1 的小 Agent 選取本次已取得的相關引用與原始觀察，保留觀察的條件與出處。
以 `Q1` 綁定原問題。Python 逐值組裝 `source_facts`，並依來源原生欄位將
`claims` 分列為 `reference`、`reported_outcome_table`、`source_field`。
分類依欄位的來源與位置，只有非空欄位會列為引用或結果表。
結果表分類表示它位於登錄的結果區，具體量測值及缺值仍按來源原樣呈現。

`review_flags[].missing_material` 說明本次缺少的原始資料，搭配可追查的
`evidence_ids`。它可供 Agent 1 依 Plan 補取資料，這個整理步驟只產出缺漏紀錄。
Agent 2 負責證據強度、效益與因果判讀，分析需要更多資料時可提出 EvidenceRequest。
驗收檢查引用、觀察、時間、族群、分母、來源與資料缺漏。

## 舊版整理合約 question_evidence_v2

Python 將整句研究問題原封不動存為 `questions["Q1"]`。目前的準備輸入只有
原題，未提供可定位的 Plan 子問題。每個 `claims` 或 `review_flags` 項目選用
`question_id` 與 `evidence_ids`，同一題可有多組證據。待判讀項另可附
`unresolved_question` 說明尚缺資訊。原文從該次請求的問題表回查。
程式會檢查問題與證據編號。候選解釋與使用者問題或所引來源的關係由案例驗收。

## 舊版整理合約 question_evidence_v1

每個子問題引用使用者原問題中的片段，依可直接查閱的來源欄位列入 `claims`，
或依仍待判讀的部分列入 `review_flags`。兩者皆可引用同一來源。
無相關證據的待判讀問題可使用空清單。若原問題片段不足以說明具體缺口，
待判讀項可用 `unresolved_question` 補一句中性的問題。`question_span` 仍逐字引用原題。
直接證據項只收問題片段與引用。Python 依此次請求組裝群組、快照、原始值和欄位狀態。
引用有效性由程式檢查；選取是否完整、相關，以及是否應待判讀，另用案例驗收。
案例依據見 EVIDENCE_SELECTION_PILOT.md。

## 舊版整理合約 source_selection_v1

準備時可用 `--question` 傳入研究問題。模型看到研究問題、原始紀錄與群組內證據目錄。
模型以 `evidence_ids` 選取資料並回傳解讀。Python 將解讀放入 `model_interpretation`，
從來源組裝所選的 `source_facts` 與可回查的 `sources`。每個 ID 只在該組目錄內有效。
Open Targets 值的計數以符合欄位、值、狀態及群組角色的快照為單位。試驗結果指標連同定義、
分母、時間與族群整筆保留。缺欄標記 `missing_field_ids` 只可引用確實空值或缺欄的單元。
解讀中的因果主張、遺漏及過度推論仍需比對來源。驗證器從快照重建輸出以檢查正式資料欄位。

## 舊版自由敘述輸出（歷史結果查讀用）

模型回傳 `group_id`、`claims` 與 `review_flags`。每個 claim 包含
`subject`、`predicate`、`statement`、`qualifications` 及 `evidence_refs`。
Review flag 包含問題描述、缺少的資訊及來源引用。
這是暫定結構，不是正式核定的科學分類表；沒有新增數值信心分數。

模型看到的事實與回傳引用統一使用 `snapshot_id` 加 `json_pointer`：

```json
{
  "snapshot_id": "對應來源快照的 ID",
  "json_pointer": "/protocolSection/statusModule/overallStatus"
}
```

新回應可用 `reference_scope=raw_record` 或 `collection_metadata` 明確選擇
原生紀錄或同 run/datasource 的擷取 metadata，詳見 `docs/SEMANTIC_CHECKER.md`。
JSON Pointer 可定位巢狀物件與陣列；例如 `/items/0/name`。
空字串指向整筆 raw record。若要指出缺少欄位，引用確實存在的上層物件，
並在 review flag 描述缺口，不能引用不存在的欄位。

`validate_organized_group()` 已可離線驗證回傳結構、group ID、引用範圍及
欄位是否存在。它不判斷文字主張是否受到該欄位的科學支持；這項語意驗證
仍需後續測試和領域審查。自動測試中的模型回應都是人工測試資料。

## 2026-11-06 實際準備結果

使用已保存的 APP run 與已保存的 NCT04241068 補查：

- 143 筆 Open Targets 紀錄，加上 1 筆 ClinicalTrials.gov 紀錄。
- 24 組、24 份待呼叫模型的輸入；每筆紀錄恰好隸屬一組。
  Context 會另外重用相關快照，不計為新增證據。
- 每組包含完整原始紀錄，沒有刪除空值或截斷證據。
- 輸出：`outputs/evidence_preparation/APP_ready_for_model_20261106.json`。

位元組數是訊息 JSON 的大小，不是 token 數，也不是端點接受長度的保證。
模型 tokenization 與端點限制需接通後另行確認。
已產生實驗性的真實模型輸出與來源查驗報告；尚非 Agent 2 的正式資料庫交付包。
Parquet/DuckDB 儲存、領域專家核定的科學證據充分性驗證及模型結果正式入庫
尚未完成。
