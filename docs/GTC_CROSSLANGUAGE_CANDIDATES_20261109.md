# 英文搜尋候選與來源身份／範圍驗證（2026-11-09）

後續使用者另外明確選 A，確認原 Q2 整題採 PDAC 研究範圍；其單次獨立完整流程
已完成，見 `docs/GTC_HUMAN_CONFIRMED_Q2_20261109.md`。這是人工確認 scope 後的測試，
不是下述自動跨語言方法已解決；本文件的 literal-alias gate 歸因與停止結論保留。

本輪依新授權恢復一個具體方法：同一次 Planner 產生英文搜尋候選，再交來源查驗。
工程驗收與既有凍結科學判準分開；沒有重算歷史 0/6，也沒有海報、Qwen 或六題批次。

**結果：候選傳遞與原生查詢可執行，但中文身份／範圍仍未確認，停止本方法的規則與 API 重試。
工程上的指定完整流程尚未通過；原 Q2 fresh 未執行，organizer 未執行。**
沒有將部分成功分支當整題成功，`run_query` 的 execution incomplete 提早返回行為完全不變。

**歸因更正：最終 scope gate 只將 literal_names 與來源 `_identity_alias_terms`
作正規化後精確比對。description／parents／ancestors 僅保存，沒有參與 semantic scope
判定。這次直接拒絕的原因是沒有原中文 exact name／alias；不是程式辨識出定義包含
良性腫瘤而拒絕。後者是根據保存定義作出的事後人工審核風險。**

## 最小合約與修改

四個生產檔案：

- `schemas.py`：`PlannedEntityV2.search_candidates` 預設空串列；每項只有 `text`、
  `generation_basis`。原 `mention`、entity_ref、操作 scope 留存。這是搜尋假設，
  不填入 `canonical_name`／`entity_id`，也沒有新模型階段或模型產生的 offsets。
- `natural_language_planner.py`：同一泛用 entity policy 用於 initial／patch。
  英文線索留在該 entity，不能取代原文、合併角色或自行把廣義病種換成亞型。
  既有清除未驗證 ID／canonical_name 的流程保留，候選則保留。
- `query_opentargets.py`：增加疾病身份／範圍查詢，取原生 name、description、
  synonyms 的 relation、parents 的 id/name、ancestors。沒有疾病字典、題目 few-shot、
  新資料庫、獨立裁判模型或新驗證框架。
- `plan_execution.py`：只有帶 search_candidates 且無 ID 的 entity 進入新路徑。
  分別查 literal／原文括號名稱及所有候選，保留每筆原生回應與 call ID。
  沿用唯一來源名稱／alias 選擇器，再檢查 native ID 及 native 名稱／alias。
  `entity_resolution_attempts` 即使步驟失敗也保存生成依據、搜尋、候選、身份證明、
  定義／階層與範圍狀態。scope_status 實際依原文名稱／alias 精確比對決定，
  不是定義／階層語意比較結果。沒有把失敗候選放進下游 resolved entities。

狀態區分 `verified`、`needs_review`、`ambiguous`、`identity_mismatch`、
`zero_candidates`、`source_error`。身份已確認但原文等價未確認時，identity_status
可為 verified，scope_status 必須是 needs_review，解析步驟仍失敗。

來源原文 exact name／exact alias 可以支持原文的來源綁定；這不是獨立語意判斷器。
對疾病，只有 hasExactSynonym 進入既有 identity alias 選擇，related／broad／narrow
relation 不當同義確認。來源本身的 alias 與定義也可能有範圍問題，仍需審核。

## 本輪實測與必要技術修正

最小測試問題為「解析胰臟癌的疾病身份。」，**不是原 Q2 改題後的成功替代品**。
透過既有 production Planner（最多四次，實際一次）和 Executor 執行完整的這個
identity-only Plan；沒有手寫／修改 Plan，沒有刪步驟，沒有額外翻譯模型呼叫。

| 執行 | 模型 | 來源 wrapper | 結果與耗時 |
| --- | --- | --- | --- |
| 官方 schema 預查 | 0 | 1 | 保存 Disease 欄位回應；未展開足夠深度的 parents 型別 |
| 最小解析 fresh | 1 Planner | 5（4 success、1 error） | 43.586 秒；查詢 parents 漏子欄位，HTTP 400 |
| 技術修正後來源重放 | 0 | 5（全部 success） | 1.849 秒；identity verified、scope needs_review、execution incomplete |

合計 1 次 NIM、11 次來源 wrapper；wrapper 數不等於底層 HTTP retry 次數。
SDK max_retries=0。首次 Planner 41.261 秒；沒有 organizer／補查／完整 Q2。
首次生產碼 hashes 前後一致。修正只把 GraphQL `parents` 改為 `parents { id name }`；
原失敗及版本保留，來源重放使用未改動的同一保存 Plan，不再呼叫模型。

## 已知的實際語意阻塞

Planner 保留原文「胰臟癌」，並提出三個未驗證搜尋候選：pancreatic cancer、
pancreatic carcinoma、pancreatic neoplasm。生成依據聲稱前兩者為對應／同義，
也自行指出第三者較廣、可能含良性與惡性；這些都是 **模型主張**，不是驗證結果。
模型仍提出超出原疾病範圍的搜尋線索，不能宣稱語意能力已通過。
但這不是本次拒絕的直接程式原因，也不能把整體阻塞歸為純模型候選生成失敗。

中文原文查詢零 hits。來源選擇器找到英文 exact search name：
`MONDO_0021040 / pancreatic neoplasm`。其原生身份回應確認 id/name，卻定義為
包含良性或惡性、涉及胰臟的腫瘤；父節點含 digestive system neoplasm、
Abnormality of the pancreas、pancreas disorder。英文 pancreatic cancer 還出現在
該回應的 hasExactSynonym 中，另有相似大小寫項目列於 hasBroadSynonym。
這正說明英文搜尋命中或 alias 標籤不能直接充當中文疾病範圍等價證明。
上述良惡性與範圍差異是事後人工審核觀察；程式未讀取這些內容作語意判斷。

沒有返回原中文的 exact name／alias，也沒有可獨立查證的中英術語對照／中文定義。
目前 English description 與 hierarchy 能呈現候選的來源範圍，**無法獨立證明它與
原中文等價**。它們也沒有證明 PDAC 是整個「胰臟癌」的等價替換。本輪保留
`mention=胰臟癌`、null ID／canonical_name，未把英文候選傳為已解析原文身份。
保存的定義已顯示候選較廣的實際風險；程式沒有自行用同一模型宣告翻譯通過。

實際拒絕條件是 literal_names 中的原中文「胰臟癌」未在來源 name／identity aliases
精確命中。因此，**即使提出完全正確的英文翻譯，只要該來源仍無原中文 exact alias，
現有 gate 一樣必定回 needs_review**。新增英文候選改善了搜尋入口，卻尚未建立
跨語言可接受的驗證依據。重新生成英文候選本身無法解除這個結構性限制；不能把
結果寫成程式已完成 semantic scope 判斷，或只有模型需要再試一次。

此處停止新規則／新 prompt／API 重試。不查遍其餘候選來賭一個成功，不補做
完整 Q2，不換成 partial organization。後續仍缺來源可查證的原中文對照及可審核的
範圍等價依據；未另獲方法與範圍授權前，不擴充資料來源或判斷系統。

## 離線驗證與交付邊界

完整回歸 **385 passed / 7.77 秒**，新增 10 個離線案例：來源支持原文 alias、
英文 broad／subtype 不證明中文等價、多疾病角色不串候選、中文 target、
多候選歧義、錯 ID、零候選、搜尋名稱與原生名稱衝突、同次 Planner 輸出保留
搜尋假設而清除未驗證身份。這些是 mock／確定性路徑測試，不是模型語意能力或
科學驗收證據。385 tests 證明目前實作路徑與拒絕行為，**不證明已解決跨語言解析**，
也沒有驗證 description／hierarchy 的自動語意比較能力。最終原生 parents 回應形狀
已在 live source-only 重放確認。

目前沒有觀察到中文被錯誤升格為已驗證身份；已知的範圍缺口仍實質阻擋完整
流程，不能以 tests 通過宣稱整體無重大問題或已交付 Q2 藥物結果。先前 PDAC
成功取證、歷史 frozen 判準與四態評估全部保留，不因本輪改寫。

產物在 `outputs/gtc_crosslanguage_candidates_20261109/`：schema_probe.json、
minimal_resolution/（原輸入／模型輸出、Plan、完整 execution、原技術錯誤、版本）、
source_contract_replay/（相同 Plan 的原生回應／稽核及修正版快照）、
production_changes.diff、test_crosslanguage_candidates.snapshot.txt、verification.json。
成功來源回應保存 raw_response；HTTP 400 由既有 adapter 拋出並保存完整錯誤文字，
沒有假稱該錯誤另有成功 raw_response。
