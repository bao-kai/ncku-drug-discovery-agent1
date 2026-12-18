# Agent2 全部相關證據分階段分析規劃

2026-12-03。此版接續初版，已由統籌依使用者「先重新審視提案後實作」完成第二次範圍審視並授權實作，不再向使用者重複詢問。只離線 mock/socket 封鎖驗證；Q6 新實測暫停。

## 定案與最小落點

- 保留 `Agent2MaterialReader` 與 Agent1 完整原生 ledger、基本紀錄、scope/未知/截斷/失敗。新流程預設處理 reader 選定問題範圍的全部紀錄；不能把一個 slice 的結果宣稱原題全部證據已綜合。完整處理覆蓋亦不代表研究資料充分。
- `agent2_evidence.py`：Python 建立有欄位意義/原生值/來源/subject/filter scope 的結構化基本卡；研究文本保留欄位與原文位置，超長單文分段、有重疊關聯，仍是一份來源紀錄。驗證引文、只對同紀錄同位置的重疊重複作精確合併；不做語意去重。保留 DOI/PMID/NCT 同來源精確關聯，但不刪不同紀錄/版本，不宣稱獨立研究數。
- `agent2_nim.py`：550B NIM adapter，沿既有 `nim_inference` model/params/端點與 SDK0 單次串流，不改 Agent1。550B 此 schema 的 hosted json_schema 能力未證實，因此使用既有 Planner 普通 messages 的 JSON 提示、嚴格單物件解析、未知/重複引用拒絕；不送假定可行的 response_format，不修復循環。只取既有環境憑證，不讀印 `.env`。
- 容量沿已有凍結 Nemotron tokenizer（可用時才使用）與現有專案保守工作界線 262144、16384 輸出預留；262144 不是已驗證的 550B 託管容量。完整 request/messages（schema/指令在 messages 中）納入估值。chat framing/hosted 容量仍未驗證，不把本機估值當 usage。缺工具時明示 unknown，不發真請求；mock 可注入已知估值測完整流程。不新增依賴、通用 token 框架或 CLI 設定。
- `agent2_workflow.py`：同一 Agent2 的材料清單、抽取、容量分批、可追溯分層比較/再綜合、本機原文回查與最終輸出。不是新增抽取 Agent/Reviewer。每個計畫批次至多一次 model call；中斷/格式錯誤按實況保留，不自動重跑。綜合層必須實際減少完整下一階輸入估值並推進合併，不只比較節點數；單節點不能容納或無推進時明示未完成，無自由遞迴。必要原文回查最多一輪，後續需求保存不執行。
- 新 Agent2 路徑預設走 550B，不再以初版舊 Qwen factory 作預設；保留舊 Legacy Agent2/CLI 回歸。新流程只提供 Python 方法，不新增 CLI 選項。`schemas.py` 現有研究 EvidenceRequest 可重用；原生 metadata 一律 Python 供應。

## 資料流與覆蓋

1. 保存問題/Plan/來源版本 hash 與完整選定材料清單，每份紀錄都有 Python 基本卡及逐階段狀態；未知綁定、排除、背景與原工作流失敗不因分析而提升。
2. 原生結構化資料由 Python 保存欄位意義、0/false/null/單位及原排序，不要求 LLM 搬數值。研究敘述抽取保留對象/條件/結果/限制與原文片段；位置由 Python 查核，不把章節或段落當多項獨立研究。
   原生角色分流含 ClinicalTrials resultsSection/outcome/adverse-event/限制/arm/intervention 研究敘述；行政／書目欄位保留基本卡，不因字串型別就送抽取。未知文字角色保留未分類，不假完成；不是生醫相關性刪選。實際保存路徑核對見 `native_text_roles.json`。
3. 完整紀錄能放入一批就不切；單文/卡超界才按原位置分段/分部。每個片段可回查原記錄，所有片段/失敗/未處理都有狀態。原始來源留本機，不改寫。
4. 所有基本卡/抽取卡進入容量分組與層次綜合。模型對每個輸入節點都有 assessment，並輸出有唯一鍵引用的跨證據比較。Python 保存來源 lineage、支援/相反/限制/未處理內容；不能漏一群而標全面完成。這只檢查可追溯性，不證明主張真的受到支持。
5. 最終模型可選已提供紀錄與原生文字欄位/範圍作本機回查，不送全 ledger；回查材料仍按容量分組。只執行一輪；再次回查需求或缺少原文，明示未解，不自由循環。
6. 研究性 EvidenceRequest 仍是 `proposed_not_executed`，先附本機候選與定位；`local_available` 不等於需求滿足，與 Agent1 原 Plan 缺項補查分開，不新增檢索工具。
7. 保存各次 request、raw response/partial、去敏錯誤、容量估值、用量原值、批次與總呼叫數。相同來源/run/版本/問題/抽取契約的已完成卡可重用；不同問題/來源/契約不能沿用舊解讀。重用不覆寫舊執行紀錄。

## 邊界與風險

- 不新增生醫分數、品質門檻、固定 ADMET 清單、來源優先權或多模型投票。
- 同 NCT 可能是不同報告/版本；不同 ID 亦不證明研究獨立。所有原紀錄保留，獨立研究數未確認。
- 分層綜合仍可能有語意遺漏，故保存全部卡、逐層分析與原文回查。來源/quote/coverage 驗證不代表生醫正確；真模型和專家判讀仍待驗。
- 尚未確認 hosted 550B 的實際可用 context/schema/輸出品質，不因 mock 通過就聲稱 live 可用或研究作答完成。

## 必要離線驗證

全材料狀態覆蓋；多批相反/限制進綜合；跨 run/subject 隔離；長文位置/重疊；structured 0/false/null/單位/原生排序；卡片溢出可分組與無法減少時的真實未完成；本機回查不送全 ledger；未知/重複引用與錯引文拒絕；模型中斷不丟材料/不假完成；NIM 實際 request 由 mock 核對（550B、SDK0、無 response_format）；cache 不跨來源/版本/問題；舊 Agent2 與 Agent1 回歸。

before/after/diff、各階段 mock/保存案例與測試記錄：`outputs/agent2_complete_evidence_20261203/`。研究與真模型待驗事項需與已通過的離線工程契約分開報告。
