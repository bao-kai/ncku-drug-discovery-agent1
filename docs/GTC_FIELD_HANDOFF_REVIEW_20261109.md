# GTC 欄位引用與名稱交接複核（2026-11-09）

已完成本輪最小欄位修正、保存資料回放與唯一一次 TOP1 群組實測。Q2 只做離線
傳遞鏈檢查與具體契約提案，沒有新 workflow。首次六題 0/6、凍結交付條件與所有
歷史結果保留。不新增 filter、組織／異構型來源、Agent2 推論、requirement→step
Manifest 或模型裁判；不啟動 Qwen／海報。

## 錯誤資料 → 原決策 → 新決策 → 交付影響

| 資料／問題 | 原決策 | 新決策／證據 | 對實際交付的影響 |
| --- | --- | --- | --- |
| 保存 Q1 的 whole-call `/disease/associatedTargets`、`/mechanisms` 被當成 record-relative pointer | resolve 失敗也列為 `missing_or_partial`，像是真缺來源欄位 | 沒有原生欄位契約且不能解析，明列 `unverified_field_reference`；不改寫位置 | 不再把錯位置當缺欄位的依據；原始旗標保留 |
| 7 個非空集合的上述錯引用 | 欄位 missing_or_partial；集合 partial | 欄位未驗證；集合仍 partial | 不抹除可信截斷狀態；不判材料完整 |
| 2 個零筆集合的上述錯引用 | 欄位 missing_or_partial；集合 empty_result | 無返回紀錄可評估欄位，`no_returned_records`，引用另標未驗證；集合仍 empty_result | 「已查零筆」不變成「欄位缺失」或「未查過」 |
| 某材料已有 `/drug` 等可定位欄位 | 模型仍可自由寫 pointer | 選擇 coverage 範圍內 `field_id`，Python 由既有 evidence catalog 帶回原生 pointer | 有效引用不依模型撰寫位置；跨材料 field_id／衝突 pointer 被拒絕 |
| 已知同型材料欄位出現在部分紀錄，另一筆沒有該 key | 與 null／空值混算 missing_or_partial | 原生 inventory 能證明欄位位置；該筆明列 absent，另筆 null／false／0／空陣列各自保留 | 真缺 key 不會一律被當成引用錯誤；仍不自動推論為研究缺口 |
| 從未在此材料契約出現的 `/resultsSection` 或自造巢狀位置 | detail_missing | unverified reference；沒有已證 absent 記錄 | 不憑不存在的位置證明來源缺資料 |
| 實際 Q2 首次 `mention="胰臟癌 (PDAC)"` | 非連續原文，原驗證拒絕 | 維持拒絕；不拼接分散詞 | 原驗證此處是正確的，不放寬 grounding |
| Q2 修正後只剩 `mention="胰臟癌"` | literal 檢查通過，resolver 中文搜尋零筆 | 回放證實仍只傳中文；不做全題縮寫 fallback | 名稱完整性仍未修好，不能稱來源 alias 修正已完成 Q2 |

## 欄位契約的實作與界線

`execution_coverage.py` 直接重用 `evidence_selection.build_catalog` 已有的原生 evidence
units，為每個 coverage subject/source/material 產生 `field_options`。field_id 綁定該
coverage 與 native-record-relative pointer；不共用其他實體或材料的欄位位置。
新模型輸入只允許 `required_pointer=null`，以 field_id 選已存在的位置。Python 在
validate／reconcile 再驗證 field_id 所屬範圍與任何舊 pointer 是否衝突。

舊回覆的 required_pointer 不覆寫、不移除 prefix、不猜位置。若舊位置確實可解析，
只記錄該原生位置的觀察；若不能解析，又沒有此材料 inventory 的欄位契約支持，
是未驗證位置，不是已證明的來源缺欄位。非法 JSON Pointer escape 另列 invalid。

欄位觀察分開記錄 absent、null、false、zero、empty_array、empty_object、empty_string
與有原生值。來源字串 `"unknown"` 保持原字串，不轉成 null／absent；此處的「有值」
只代表位置有原始字串，**不代表該科學量已知**。未知位置與來源自己報告 unknown
不同。未返回任何紀錄時不捏造欄位缺失。

目前已知欄位依據是此材料的原生 inventory，不是任意外部 API schema。某欄位在
整批皆未出現且沒有既有契約，仍須審核，不能從模型聲稱補出 expected schema。
即使已證 absent，也不等於該欄必填或該缺口一定要補查；可選欄位與科學需求另判。

集合的 partial／empty_result／source_error／not_collected 與欄位狀態分開保存。
`all_returned_records_present` 只表示返回紀錄中的指定位置可定位，不代表未返回紀錄、
整個集合或研究問題已完整。來源引用與語意切題性仍分開驗收。

## 保存資料回放與唯一單組實測

回放使用上輪保存的 11 個初次旗標、原始 preparation 與凍結舊程式，逐筆比較舊／新
決策，未使用新的模型輸出替換舊資料：

- 7 個 `missing_or_partial` → `unverified_field_reference`。
- 2 個 `missing_or_partial` → `no_returned_records`，引用仍標未驗證。
- 2 個未指定欄位的引用保持 `not_specified`。
- **集合決策改變 0；快取決策改變 0。** 舊／新各保留 29 個快取候選快照，沒有新
  來源／模型呼叫。這次修正改的是缺欄位判斷依據，不宣稱修正前已有額外資料庫誤查。

11 個保存旗標對照在 `outputs/gtc_field_contract_20261109/saved_decision_replay.json`。
其中 8 個真實錯位置案例另凍結於 tests fixture，避免回歸依賴輸出目錄。

只對保存 TOP1 群組呼叫一次 NIM：**113.417 秒、1 次模型、0 次新來源、0 次 Planner、
0 次額外重整理**。準備 0.261 秒，模型串流 112.953 秒，驗證／coverage 判定 0.017 秒，
其餘為初始化與存檔等成本；生產 wrapper 沒有 token usage，不能估精確費用。
模型／參數沿用既有 Nemotron 設定與 SDK 零 retry，沒有原題 rubric 或舊答案回饋。
該批次前後 source hashes 相同，183 個已保存 native records 完整性通過。

模型這次兩個引用都選了有效 field_id，分別由 Python 解析成 `/datasourceScores`
與 `/action_type`，不再產生 whole-call 錯位置。兩個旗標仍描述集合截斷，coverage
仍 partial。**欄位位置通過，不代表所選欄位足以回答該旗標／原題**：集合截斷需求
本可不指定欄位，模型選中已有值的欄位，其必要性仍待審核。來源驗證狀態仍
`needs_review`，不是科學完整成功。

本次新模型選擇產生 9 個 association＋20 個 ChEMBL 的可重用快照候選；這與「相同
舊資料回放快取不變」是不同比較。按本輪單組一次 live 的限制，沒有執行這些候選、
沒有額外補查或重整理，不宣稱它們解決了集合截斷。

## Q2 名稱交接：已定位，未以猜測修補

保存的實際流程為：原題同時含「胰臟癌」與 PDAC → 第一次模型拼成不存在的連續
mention → grounding 正確拒絕 → 模型 patch 只保留中文 → normalization 沒有修改該
實體（canonical_name 原本就是 null）→ resolver 只搜尋中文 → 原生搜尋零筆。
所以這次英文遺失發生於 **模型修正**，不是正常化移除了已存在的英文 canonical_name。
完整離線追蹤在 `entity_handoff/trace.json`；0 次模型／新來源，1 次快取來源操作。

既有 schema 並非完全不能保留兩個名字：entities 可用兩個獨立 entity_ref、各自單一
literal mention 與獨立 resolve step。已另做明確標記的**手寫離線解析範例**：兩個名稱
都確實傳到 resolver，中文未解析，PDAC 經原生 alias 驗證為 MONDO_0005184，沒有合併
兩者。此範例使用既有欄位，不是模型生成／研究 Plan 修正／新的 Q2 workflow，也不
能證明 Planner 已會保留所有提及。

缺少的是：哪些非連續提及屬於哪個研究範圍、能否作候選別名，以及是否已經完整保留
原題所需提及。現有單一 mention／canonical_name 與 literal 驗證沒有這種可靠參照。
canonical_name 是身份欄位，不能改作未證實搜尋詞；把全題所有英文縮寫加給每個
entity，亦會污染多疾病問題。PDAC 候選身份經來源證實，不等於中文廣泛疾病範圍已
被證實為相同身份。因此本輪不加全題 alias fallback、不改 resolver 信任標準、不
增加模型翻譯／名稱字典／NER 審查，也不盲重跑 Q2。

### 最小契約提案（未實作，需另行決定）

現有獨立 entity_ref 可繼續承載不同範圍。若要自動處理非連續候選提及，建議只擴充
entity 的 source-span／search-candidate 交接，不增加 requirement→step Manifest：

```json
{
  "entity_ref": "scope_original",
  "entity_type": "disease",
  "mention": "胰臟癌",
  "mention_span": {"start": 10, "end": 13},
  "search_candidates": [{
    "candidate_ref": "candidate_english",
    "text": "PDAC",
    "source_span": {"start": 26, "end": 30},
    "relation_to_entity": "unverified_candidate"
  }]
}
```

offset 以上述原題 Unicode code points、end exclusive 計；Python 必須驗證 text
等於原題確切切片，不以移除中間文字或標點拼成新 mention。此 JSON 是提案例子，
不是已驗證中文／英文等價關係。

處理流程：模型提出每個 entity 範圍下的候選 span → Python 驗證 literal 與所屬
entity 參照 → resolver 只把候選當搜尋輸入，獨立保存候選的來源 identity 證明 →
只有原問題範圍的 mention 也經來源等價關係或使用者明示綁定確認，才升級原 entity
為 resolved；否則候選結果獨立保留，原範圍 needs_review／unresolved。
多疾病不得共享無所屬候選池；不同 subtype／疾病範圍不得因同題共現就合併。

需另行決定的需求變更只有：是否採用此 entity span／candidate 契約，以及無法由
來源確認的分散提及關係由誰確認。若研究範圍要限縮為 PDAC，也必須明確決定，不能
代理直接改原題以過驗收。目前不需要使用者先作決定才能交付本輪修正與診斷。

## 驗證、版本與未完成

完整離線回歸 **359 passed / 8.63 s**，包括真實錯位置、合法 field_id、錯材料 field_id、
衝突 pointer、已知 absent、未宣告巢狀位置、非法 escape、null／false／0／空值／
unknown 原值反例。首次回歸的舊測試仍期待 `/resultsSection` 為 detail_missing 而
失敗，已按本次正確性要求改為 unverified，不是降低六題品質標準；驗證歷程保留。

本輪生產程式只改 execution_coverage.py、evidence_selection.py、evidence_preparation.py。
名稱 resolver、Planner、Manifest 與需求品質標準未改。唯一 live 僅 TOP1 一組，沒有
Q2／11 組完整流程重跑。所有產物在 `outputs/gtc_field_contract_20261109/`：
`saved_decision_replay.json`、`entity_handoff/`、`live_top1/`、差異與驗證紀錄。

仍未完成：模型所選欄位與原題的語意相關性、分散名稱的自動且可信綁定、首次 Plan
需求完整性、filter／正常組織／異構型能力、原題完整科學交付。runtime passed 只稱
技術可執行；按既有凍結六題條件另作外部人工／離線審核。**首次結果仍為 0/6。**
