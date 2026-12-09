# 清大演講

自動整理清大資工系、資應所演講公告的 PWA。GitHub Actions 每天抓兩次公告，用 OpenRouter 免費模型抽出時間、題目、地點、講者、背景，存成 `docs/talks.json`，由 GitHub Pages 提供網頁。

## 架構

```
scraper/
  sources.py   系所來源設定（新增系所改這裡）
  rpage.py     抓清大 Rpage 系網的列表頁與文章頁
  llm.py       OpenRouter 解析（每次執行時從官方清單自動挑免費模型，失敗換下一個）
  fallback.py  規則式解析（沒 API key、額度用完或模型回傳壞掉時使用）
  __main__.py  主流程：去重 → 抓文 → 解析 → 合併排序 → 寫 talks.json
docs/          GitHub Pages 網站（index.html、talks.json、manifest、service worker、icons）
.github/workflows/scrape.yml   每天 06:00、13:00（台灣時間）自動更新
```

各來源的狀況：

| 系所 | 內容形式 | 解析方式 |
|---|---|---|
| 資工系 | 只有海報圖片，內文是空的 | 視覺模型讀海報；規則只能從標題拿到日期、題目、講者 |
| 資應所 | 有標籤的純文字（Speaker / Topic / Date…） | 文字模型；規則解析就已經很完整 |
| 資安所 | 系網目前沒有演講公告分類 | 尚未加入，出現時在 `sources.py` 加一行 |

## 本機執行

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env              # 填入 OPENROUTER_API_KEY
.venv/bin/python -m scraper       # 更新 docs/talks.json
.venv/bin/python -m http.server -d docs 8000   # 開 http://localhost:8000
```

參數：`--no-llm` 只用規則解析；`--reparse` 已抓過的文章也重新解析；`--max-llm N` 每次最多送幾篇給模型（預設 30）。

## 部署

1. 在 GitHub 建一個 repo，把這個資料夾 push 上去。
2. Settings → Secrets and variables → Actions → New repository secret：`OPENROUTER_API_KEY`。
3. Settings → Pages → Source 選 **Deploy from a branch**，Branch 選 `main`、資料夾選 `/docs`。
4. Actions → Update talks → Run workflow，手動跑一次（可勾 reparse 讓既有資料改用模型重新解析）。
5. 手機開 Pages 網址 →「加到主畫面」。

## 去重與重試

- 以文章編號（`cs-319957`）為 key，已經用模型解析過的文章不會再呼叫 API。
- 只用規則解析的文章（例如當時沒 key 或額度用完），下次執行會再試模型，最多 3 次。
- 只保留未來的演講：列表標題的日期已經過去就直接跳過，不抓內文、不送模型；已結束的場次（開始後 2 小時，或有結束時間就用結束時間）會從 talks.json 移除。

## 注意

- OpenRouter 免費模型有每日次數限制（未儲值帳號約 50 次/天）。每篇最多試 3 個模型，遇到每日額度用完的錯誤就停止，剩下的留到下次。
- 免費模型清單會變動，程式每次執行時會從 `https://openrouter.ai/api/v1/models` 重新挑選；想指定順序可設 repo variable `OPENROUTER_MODELS`。
- 資工系時間與地點只在海報上，沒有模型時卡片顯示「時間見海報」並附海報連結。
- 新增系所：打開該系「演講公告 → 更多…」，網址是 `/p/403-<site_id>-<category>-1.php`，把兩個數字填進 `sources.py`。
