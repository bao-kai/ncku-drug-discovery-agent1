# 無損封包精簡與動態 target scope 離線修正（2026-11-10）

**已完成必要離線修正與原生回放，469 passed / 9.20s。本輪所有外部、模型、研究來源呼叫與下載均為 0，沒有 fresh workflow。** 依最新「先不跑實測」指示，不沿用先前 Q4 同意啟動任何測試。

## Q6：量到的改善

同一實際 1,343 筆封包，messages content 從 **2,128,292 → 640,264 tokens（減少 69.9%）**；messages JSON 從 **4,878,867 → 976,155 bytes**。原生 records 全部保留，沒有抽樣、截斷、top-k、四捨五入或跨測量方法合併。

| 實際區塊 | 前 tokens | 後 tokens | 前 bytes | 後 bytes |
| --- | ---: | ---: | ---: | ---: |
| Native records | 513,100 | 157,426 | 1,106,664 | 174,376 |
| Record metadata/row links | 317,971 | 76,935 | 655,070 | 124,461 |
| Evidence catalog | 598,221 | 146,684 | 1,393,033 | 170,285 |
| Native median ranking | 185,912 | 53,676 | 489,776 | 150,723 |
| Scalar counts | 178,579 | 39,394 | 272,933 | 52,447 |
| Output schema | 140,448 | 41,959 | 183,278 | 57,979 |
| Global coverage + alias | 145,260 | 70,884 | 250,704 | 122,040 |
| Group snapshot IDs | 45,655 | 44,314 | 53,720 | 52,378 |
| Field inventory | 662 | 510 | 1,415 | 1,245 |
| Source collections | 214 | 187 | 702 | 667 |
| Prompt / format instructions | 1,154 | 1,529 | 6,017 | 7,913 |

上表按 tokenizer 起始 offset 分配 token，分區可加總；未列的小欄位、新 source_subjects／JSON framing 見完整 partition。不是把各區塊獨立 tokenize 後冒充完全可加總。前後都用同一本機官方 tokenizer，無 padding／truncation／special tokens，舊數字逐群組重現。

| 保存 expression 群組筆數 | 前 content tokens | 後 content tokens |
| ---: | ---: | ---: |
| 51 | 226,913 | 97,374 |
| 1,343 | 2,128,292 | 640,264 |
| 51 | 223,065 | 96,851 |
| 15 | 177,585 | 85,996 |

預留現有 16,384-token 輸出 budget 後，最大群組需至少 **656,648 tokens 加 chat-template overhead**。這低於文件所述延伸 1,048,576，但仍高於文件原生 262,144；**hosted 實際設定未確認，模型是否能正確使用新封包也未實測**。本輪不做容量網路探測，不宣稱 fit 或品質通過。

## 如何無損、如何讓模型看得到

- 新 `references_v1` 是**同一模型封包內**的自包含表格；原生欄位採共用 field layout、constant／dictionary／values columns。不同 layout 保留 absent，null／false／0 與完整數字精度不變。完整原始 artifact 繼續保存。
- 相同 run／call／source metadata 共用，逐筆保留 snapshot ID、原生 ID、call metadata ref 與 native pointer。所有表與值都隨封包送入，沒有要求模型讀不可存取的本地檔案。
- Catalog 共用 scope／pointer／state header，evidence ordinal 保留原 E1… ID、record memberships 與原值的可解析指標；數值只需從同包 native record 讀取。Scalar counts 保留精確 count 與同包原值 ref，field inventory 仍可見。
- 全 run coverage 的狀態、counts、field options、snapshot／row maps 完整保留一份；原 query_context 位置是明確指向頂層的 packet alias。沒有刪除其他群組 availability，不重演跨組 false missing。
- Python 已完成的 native median 排序傳遞 record index／position，scope 與原生 median／tissue 仍能同包解析；unknown 不變，也不重新請模型排序。
- 同一 evidence-ID 集合在 JSON Schema `$defs/EvidenceId` 定義一次，各 response 欄位以 `$ref` 引用。現有程式是將 schema 送入 prompt，輸出仍由既有 Pydantic 型別解析；沒有新增 SDK／依賴或模型階段。是否改善真模型輸出尚未知。

原生來源、同 run ID／native ID／pointer／value、所有 unit membership、scalar counts、全 coverage 與排序 scope 均解碼後逐值與原封包比較一致；舊欄位的 canonical JSON 完全相同。原 1,460 筆來源 records 與四群組仍保留。本回放為 PTPN11 expression 元件，不是完整 SHP2／FAK 原題；Q6 的安全風險材料、FAK 實際來源量與整題整理能力仍未完成驗證。

## Q4：根因與最小修正

保存錯誤已精確重現：原題只宣告 disease e1，舊 ContentAnnotation schema 的 entity_ref 選項為 `[null,e1]`，discover 取得的 KRAS 等 target 沒有顯式合法 target ref。**但 null 仍合法**，保存模型也有兩群通過引用檢查。因此這同時是 schema 引用表達不足與模型錯填 disease 的問題，不能說系統使所有合法輸出都不可能。

新 input contract 使用原 execution 來源 target IDs 建立 `source-target/<run>/<native ID>`，放在獨立 `source_subject_ref`，不插入 Planner entities、不改原題。每個 ref 僅綁本 group／context 的 source snapshots；source run、原生 target ID、evidence memberships 都核對。Planner entity_ref 的選項僅包含真正 target，不能再把 disease 當 molecular target。來源 gene-level 身分不升級成 isoform；新 scope 的錯 run／錯 target／混 namespace／錯 evidence／isoform 宣稱都拒絕。

新結果使用 `source_material_v3`，run／selection／reassembly／verification 同用 source binding 與 selection scope；舊 preparation 缺少新欄位時仍是 expanded_v1，舊 v2 組裝不新增 source_subject_ref。保存的 8 群舊結果按原 preparation／contract 回放，**6 failed、2 needs_review 的 verification 狀態完全不變**，沒有把舊失敗改判成功。JSON Extra data 的保存回應仍由嚴格 parser 拒絕，未忽略尾端文字。

## 空集合與來源背景

原資料路徑確實將全部已取回候選送入 organizer：保存 Q4 的 20 筆 native records、10 群組都保留。修正新增 Python 決定的 selection_scope 與全局 target_selection_results：10 群全部標為 excluded／candidate_background，qualified 集合仍空。不同疾病使用同一 target 時，各 disease-target membership 分開，混合 scope 不把整群標為合格結果。

模型仍能描述背景來源，但不能透過組裝把背景當成 qualified set。此次**不改模型調用數策略**、不跳過 organizer、不新增自動停試政策。空集合直接用 deterministic delivery 跳過整理可另作提案，需單獨決定，不在此實作。

## 測試、版本與未解事項

16 個新案例：lossless roundtrip、absent/null/false/0／精度、錯 table refs、schema 共用／舊契約、native subject 合法與跨 run／target／evidence 反例、Planner/native ID 衝突、新版疾病引用拒絕／舊語意不重評、v3 重組／驗證一致、篩選空集合與模型路徑保留、跨疾病同 target 隔離。既有測試 mock 使用同包 decoder，沒有網路或真模型。

完整回歸：**469 passed / 9.20s**。Production 六檔：evidence_packet.py、evidence_preparation.py、evidence_selection.py、execution_organization.py、evidence_verification.py、run_nim_evidence.py。無新依賴／batching 框架／judge／isoform 功能。SHA256：`c559df747606291de043b57303125da9390da02b98096b20141f575132e24751`。

剩餘阻擋是 hosted 容量未確認、真模型對新表格／scope 的行為未驗證、Q6 必要安全風險材料與整題來源／整理尚未驗證；不是新增的研究門檻。Q4／Q6 都沒有本輪 live 成績可宣稱，前輪 Q4 停止結果與原歷史分數保存；Q3／Q5、Qwen、海報未動。待使用者另行允許實測。

稽核資料：`outputs/gtc_lossless_packet_fix_20261110/` 的 `q4_before_proof.json`、`production_changes.diff`、`component_comparison.json`、`verification.json`、前後 snapshots，以及 **verified_replay/** 的 `q6_before_after.json`、實際 after messages／decoded、`q4_scope_and_empty_replay.json`。`replay/`、`final_replay/` 是較早離線檢查，最終依 verified_replay。
