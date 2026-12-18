# 初版 Agent2 規劃與範圍審查

日期：2026-12-03（台灣）。狀態：已完成現況核對，待統籌重新審視；尚未實作本規劃。

使用者授權順序為「先做一次規劃，再做一次重新審視後，執行這些規劃」。本輪先保存規劃，由統籌審查實作範圍；不要求使用者重複核准。Q6 新測試保持暫停。本輪不呼叫模型、來源或 Ollama 服務。

## 1 現況與可沿用部分

| 現有落點 | 已有行為 | 本次缺口 |
| --- | --- | --- |
| `agent2.py` 的 `TargetEvidenceInterpreterAgent` | 無外部工具；以 `get_chat_model()` 和 `EvidenceInterpretation` 進行一次結構化 LLM 解讀 | 只接受舊 `DiseaseTargetEvidence`；不是新版完整材料的 Agent2 分析流程 |
| `agent.py` 的 `load_agent1_evidence` / `run_agent2_as_json` | 檢查舊 `Agent1RunOutput` 的 producer/run_id/時間與資料 | 新 `run-query` summary 不符合舊輸入形狀；不能假稱已接通 |
| `execution_organization.native_material_delivery` | 保存 execution/preparation 入口、完整基本紀錄索引、群組範圍、來源狀態 | 尚無 Agent2 局部讀取器及分析接線 |
| `local_material.basic_record_inventory` | snapshot、來源、Plan step、原生 target、原生 pointer，不由 Organizer 選取控制交付 | 需要按本次分析對象取得材料並保留未綁定/背景狀態 |
| `EvidencePreparation`、`resolve_json_pointer`、既有原生來源一致性驗證 | 可核對保存紀錄、原生欄位與實際來源回覆 | 可重用，不另建資料庫或重寫來源 adapter |
| 現有 Plan 缺項與追加補查 | 已有取得/未查/查無/未提供/失敗等狀態及限定工具映射 | 不是 Agent2 的研究性 `EvidenceRequest` |
| `PROJECT_STATUS.md` 已確認的 Agent2 職責 | 疾病－標的－藥物分析、原始引用、研究補證請求、`TargetDrugLinkCard` | 全專案搜尋未發現 `EvidenceRequest` / `TargetDrugLinkCard` 的正式類別；目前仍是設計 |

`docs/AGENT1_HANDOFF.md` 保留 9 月舊狀態，有些 adapter/執行器現已存在；本計畫以當前程式與較新的 PROJECT_STATUS/ARCHITECTURE/material-delivery 文件為準，不因舊狀態重做 Agent1。

## 2 初版範圍與責任

Agent2 接收同一 Agent1 run 保存的原題、已確認範圍、Plan、基本紀錄及狀態，針對一個明確分析切片進行有來源依據的定性分析。可整理現有機制、活性/效力、選擇性、分子性質、臨床階段或 ADMET 材料，但僅在來源實際提供、且與本次問題相關時處理，不強制每題補齊所有種類。

區分來源事實、既存 Python 推導與 LLM 解讀。數值 confidence 保持 null，狀態沿用 `pending_research_team_definition`。不另訂證據權重、療效分數、強弱分級、完成門檻、ADMET 合格線或候選排名。來源關聯分數不能當療效或臨床可信度。

首版包括實際 tool-free LLM 分析方法與可注入 model mock 的測試路徑，不只實作 reader。離線 mock 通過只能證明接線/契約/引用檢查，不能證明真實模型分析品質或研究結論正確。

不新增自動擴查、Agent2 直接檢索工具、自動採用 EvidenceRequest、重跑整題、Reviewer、多 agent、圖資料庫或新平台。不更動 Agent1 Planner、operation/rules、來源需求與既有追加式補查。

## 3 局部讀取與可回查方式

1. 以 `run-query` 的 `summary.json` 及其 `delivery.material_delivery` 為入口，讀取其指向的 preparation/execution。原題、Plan 取自同 run 已保存欄位；保留 human-confirmed context/research clarification。
2. 核對 summary/run、delivery/source_run、preparation/source_run、execution/run 及各紀錄 origin 的一致性，沿用原生值/來源/pointer 檢查。不得以加一個 producer 字串，將新資料硬塞進舊 `Agent1RunOutput`。
3. Python 可以在本機讀完整 ledger 建索引；模型只接收本次疾病/target/drug/source 或明確 snapshot 選定的材料，以及與之相符的 Plan、身分、取得狀態與限制。沒有資料庫/新持久層，也不把所有原始資料或其他 target 的全部欄位選項塞入模型。
4. target 優先沿既有 `native_target_scopes`、基本紀錄、來源明示/已驗證綁定；drug 沿原生 `drug.id` / `molecule_chembl_id` 等識別，不靠標題子字串或猜別名。未綁定的 ChEMBL 複合體、文獻、跨標的背景不自動歸給指定單一基因。
5. gene/isoform 關係沿保存的 UniProt binding 及原 mention。CLDN18 的疾病資料仍是指定 CLDN18.2 的父基因背景，不提升為 isoform-specific。來源未提供異構型清單不等於沒有異構型。
6. 保留 `basic_record_group_scopes`、`assessed_filters`、Plan/material 狀態、source collection 計數/截斷與 Python 既存正常表現量排序。被排除或背景材料可以作清楚標示的上下文，不能默認成符合篩選的證據；不讓模型重新計算原生相對排序。
7. 不在本次切片，不等於全 run 未取得。reader 回傳切片包含哪些 snapshot/欄位，以及完整本機 ledger 的可定位資訊。所需資料已在本機時，先回傳其定位，不能偽裝成外部未取得而自動補查。
8. 保留原生巢狀內容、0/false/null、單位、方法、疾病名稱及每列臨床階段的真實綁定；不得裁字或任意取前幾筆讓模型輸入勉強通過。若切片仍超出所用模型可確認容量，記錄未分析/容量未確認，不悄悄刪資料、改模型或拆成任意多次呼叫。

失敗/部分 run 若只有 execution、沒有有效 preparation/material index，先回傳已保存狀態與來源入口，標示不可進行本版分析；不因此假造一份完成交付。已存在有效 preparation、但 Organizer 失敗的 run，材料可局部分析，原工作流失敗狀態仍保留，不宣稱整題完成。

## 4 模型分析與輸出契約草案

新增針對新版材料的 `TargetDrugEvidenceAnalysisAgent` 方法，沿用目前 `get_chat_model()`。不將舊解讀器冒稱為新版 Agent2，也不改舊 API 的接受條件。初版先提供可由 Python 呼叫的保存材料分析入口，不新增 CLI 指令、旗標或使用者設定；是否把它接到現有 `agent2 --evidence` 留待統籌範圍審查。

模型只負責回答當次分析問題、指出材料支持/不能支持什麼、提出相關補證理由；來源 metadata、run/subject、欄位定位及文件路徑由 Python 從已選材料供應，不要求模型自由重填。

最小 `TargetDrugLinkCard` 包含：

- 原題、分析對象/原 mention、來源 run 與本次材料範圍，由 Python 保存。
- 模型分析摘要與有引用的 findings；模型只能選擇本切片的原始引用。
- 與本題相關的限制/未知/衝突，保留來源範圍與原工作流狀態；不預填研究通過。
- 研究性 `EvidenceRequest` 提案清單。
- 既有 research disclaimer 與未定義數值 confidence 的狀態。

引用保留 source、snapshot、call、原生 JSON pointer、取得時間及必要的基因/異構型/篩選範圍。引用既存 Python 結果或取得狀態時，另保留其 execution/state pointer 與 producer，不冒充原始來源觀察。未知引用、跨 run 引用或不存在 pointer 的分析不得當作引用驗證成功；來源引用存在仍不代表模型敘述的生醫語意正確。

## 5 研究 EvidenceRequest 與 Agent1 補查的分界

| 項目 | Agent1 現有 Plan 缺項補查 | 本版 Agent2 EvidenceRequest |
| --- | --- | --- |
| 依據 | 原 Plan/既定來源材料契約中尚未取得的欄位 | 為回答研究問題，分析者提出所需證據與理由 |
| 本機已有材料 | 原流程查快取/整理交付 | 附本機可查定位，不自動要求外部重查 |
| 提案內容 | 既有來源/locator/工具映射 | 原題連結、對象範圍、需要的材料、理由、依據的原始引用 |
| 執行 | 仍沿現有一輪、追加式、已授權工具邊界 | 初版只保存 `proposed_not_executed`，不 dispatch、不變更 Agent1 Plan |
| 不支援/範圍不明 | 明列未解或未知 | 保留未確認對象/來源與需釐清事項，不猜 ID、不新增工具 |

研究提案不能僅因本切片沒有某欄位，就聲稱全 run 無此資料。也不能把既有來源明示未提供或查無改成未查，或讓同一個分析失敗遞迴產生模型/來源呼叫。

## 6 預計最小實作落點

| 落點 | 修改內容 |
| --- | --- |
| `agent2_material.py`（小型 reader） | 新版保存交付的局部讀取/索引、來源與 scope 回查；不含任何來源 API 或模型 |
| `agent2.py` | 新材料分析入口、局部 prompt、現有模型 factory、可注入 mock、Python 供應 metadata/引用及輸出核對；舊類別保留原行為 |
| `schemas.py` | 只增加本版必要的分析切片/引用、EvidenceRequest 與 TargetDrugLinkCard 結構；不創建新版 Agent1 Stage1 大框架 |
| `tests/test_agent2_material.py`、`tests/test_agent2_analysis.py` | 針對下列契約行為的必要離線驗證；不以大量鏡像測試充數 |
| `docs/ARCHITECTURE.md`、README、PROJECT_STATUS | 初版入口、與舊 Agent2 的差別、離線已證明範圍與未完事項 |

引用解析直接重用既有 pointer 工具；如 reader 需少量來源鍵名對應，限當前保存來源形狀，不引入通用 plugin/ORM/新 adapter registry。實作前依統籌意見刪除或調整不必要的新增類別/欄位。

## 7 離線驗證與保存案例

所有測試 socket 封鎖、模型 mock，不啟動本機模型服務或 NVIDIA，不查新來源。先凍結 before hashes/diff 與使用案例出處，再實作、驗證、保存 after/diff；不覆寫舊結果。

1. 保存 Q2 ACVR1 材料：6 份已回傳藥物基本紀錄均可查，不因 Organizer 只選部分而遺失；按單一 drug/source 選取不混入其他 target。引用逐筆對原生 call/pointer，而非只用 reader 同一函式自證。
2. 保存 Q3/Q5：CLDN18.2 mention、P56856-2 身分與 CLDN18 基因背景保持分開；KRAS 不混入另一 target 的疾病/藥物資料；來源最高階段不轉成每一疾病的階段或 PDAC 核准。
3. 保存 Q4：在已取得 10 個內篩選空結果，保留截斷與已排除範圍；不能回成全資料庫不存在。
4. fixtures/保存 Q6：0/false、來源失敗/未查/查無/未提供、已有 Python 表現量排序與方法/單位範圍不丟失；不作 Q6 新模型測試。
5. 真正分析呼叫路徑：mock 收到的確為當次局部材料；實際呼叫 tool-free 分析方法並產生 card，而非只有 reader 後填一個固定分析字串。
6. 來源引用/請求契約：合法原始引用可回查；未知、錯對象、跨 run 或壞 pointer 不被標為驗證成功；研究補證提案保存不執行。模型例外/無結構化回覆維持失敗與原材料，不採預設成功、不重試/遞迴擴查。
7. 保留舊 Agent2 loader 與既有 material-delivery 相關回歸。mock 對生醫敘述的示例不是 gold standard，不把引用通過叫做語意或研究通過。

## 8 模型與尚未決定事項

目前 `model_factory.py` 的程式預設是 Ollama development `qwen3:14b`、`num_ctx=4096`，亦保留可設定的 Anthropic 舊 backend。本計畫沒有讀印 `.env`，所以這是程式預設，不聲稱已確認使用者實際 provider。首版沿同一 factory，不擅自轉到 NIM、付費模型或改 context。

離線 mock 不會選用任何真實 backend。真正部署前需確認該 Agent2 模型與可用容量，以及研究團隊未決標準；這些不是現在建立 reader/分析介面及 mock 驗證的阻塞，也不由代理自行訂定。

本次交統籌重新審視：是否接受上述局部方法入口（先不新增 CLI）、最小 card/request 欄位與不自動擴查的界線。收到範圍審查後才改 production；已明確的離線現況盤點可先繼續。台灣 12/3 上午 7:00 續作由統籌安排，不在此另建排程或增加自動模型呼叫。

## 9 第二次審視與實作定案

2026-12-03 統籌已讀完整規劃，完成第二次範圍審視並指示開始實作；不需使用者再次批准。採 Python 方法入口，不新增 CLI。實作時依下列修訂縮小範圍：

1. 目標是現有材料的有引用定性分析。機制、活性、選擇性、ADMET 僅是可能的來源內容，不新增固定必填清單/模組或評分。
2. Python 只驗證可確定的 run/subject/snapshot/pointer 與來源範圍。引用存在不保證生醫語意正確；原生未綁定維持 unknown，合法多標的及背景不誤標成單標的直接證據。
3. 本切片缺少不等於整個 run 未取得。EvidenceRequest 以結構化對象/來源/引用查本機候選，附定位與「候選材料存在、自由文字需求是否滿足未判定」狀態；不從自由文字強行否決提案，不自動外查。
4. 不建 token 估算框架。mock 注入完整測分析介面；真模型容量未確認時明示 unverified，已知容量錯誤不假裝成功，不裁資料/增加 context/追加呼叫。沿現有模型 factory，沒有真實模型驗證。
5. 無可靠原生對應的 study/disease/target/drug 切片回傳 unsupported/unknown，不新增 registry 或猜名稱對應。
6. 舊 preparation 有效但缺 basic_records，沿 `basic_record_inventory` 重建本機索引，不重建 Stage1；沒有有效 preparation 的 partial 只交來源入口與狀態。
7. 減少 schema 階層及重複 metadata。模型只交分析、引用選取與研究提案；原生 metadata 由 Python 填入，數值/既存排序不由模型重算。
8. 最終稱「Agent2 初版實作與離線契約驗證」，不稱真模型分析或研究能力驗收完成。

保存案例的獨立盤點位於 `outputs/agent2_initial_20261203/saved_case_inventory.json`。Q2 有 6 筆 ACVR1 藥物可回查；Q2 的 20 筆 ChEMBL、Q5 的 4 筆 ChEMBL、Q6 的 80 筆紀錄沒有既存 native_target 綁定，初版不能硬分給某個基因。這些仍可按 source/snapshot 明確取得，target 切片需保留未知範圍提示。
