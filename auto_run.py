import os
import re
import httpx
import pandas as pd
from bs4 import BeautifulSoup

# --- 1. 讀取關鍵字檔案（支援 UTF-8 / Big5） ---
def read_keywords_file(filename):
    if not os.path.exists(filename):
        return []
    for enc in ("utf-8", "big5"):
        try:
            with open(filename, "r", encoding=enc) as f:
                return [line.strip() for line in f if line.strip()]
        except UnicodeDecodeError:
            continue
    return []

# --- 2. 抓取單一關鍵字 ---
def search_keyword(keyword):
    url = "https://www.taiwanbuying.com.tw/Query_KeywordAction.ASP"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.taiwanbuying.com.tw/Query_Keyword.ASP"
    }
    data = {"txtKeyword": keyword, "keyword": keyword}

    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, data=data, headers=headers)
            resp.encoding = "utf-8"
            soup = BeautifulSoup(resp.text, "html.parser")

            results = []
            blocks = soup.find_all(["tr", "li"])
            pattern = re.compile(r"(\d+)\.?\s*(.*?)\s*\((.*?)\)")

            for block in blocks:
                text = block.get_text(separator=" ").strip()
                if re.search(r"\d{4}/\d{1,2}/\d{1,2}", text) and "Copyright" not in text and 10 < len(text) < 300:
                    match = pattern.search(text)
                    if match:
                        results.append({
                            "內容": match.group(2).strip(),
                            "日期": match.group(3).strip(),
                            "關鍵字": keyword
                        })
            return results
    except Exception as e:
        print(f"搜尋 '{keyword}' 發生錯誤: {e}")
        return []

# --- 3. 主程式 ---
def main():
    print("🚀 啟動自動化標案搜尋機器人...")

    keywords = read_keywords_file("keywords.txt")
    if not keywords:
        print("❌ 找不到 keywords.txt 或內容為空，終止執行。")
        return

    exclude_keywords = read_keywords_file("exclude_keywords.txt")
    if exclude_keywords:
        print(f"🚫 載入 {len(exclude_keywords)} 個排除關鍵詞: {', '.join(exclude_keywords)}")
    else:
        print("ℹ️ 未設定排除關鍵詞（不進行黑名單過濾）。")

    # 全部搜完
    all_raw_data = []
    for kw in keywords:
        print(f"正在搜尋關鍵字: {kw}")
        all_raw_data.extend(search_keyword(kw))

    if not all_raw_data:
        print("今日無符合資料。")
        return

    # 排序（由新到舊）與去重
    df = pd.DataFrame(all_raw_data)
    df["日期_tmp"] = pd.to_datetime(
        df["日期"].str.extract(r"(\d{4}/\d{1,2}/\d{1,2})")[0],
        errors="coerce"
    )
    df = df.sort_values(by="日期_tmp", ascending=False)
    df = df.drop_duplicates(subset=["內容"], keep="first").reset_index(drop=True)
    df = df.drop(columns=["日期_tmp"])

    # 二次篩選：排除包含「排除關鍵詞」的標案
    if exclude_keywords:
        exclude_mask = df["內容"].apply(
            lambda text: any(ex.lower() in str(text).lower() for ex in exclude_keywords)
        )
        excluded_count = int(exclude_mask.sum())
        df = df[~exclude_mask].reset_index(drop=True)
        print(f"🧹 已排除 {excluded_count} 筆包含黑名單關鍵詞的標案。")

    if df.empty:
        print("排除黑名單關鍵詞後，今日無符合資料。")
        return

    total_bids = len(df)
    print(f"搜尋結束，共剩餘 {total_bids} 筆不重複標案（已按日期由新到舊排序）。")

    # 分批發送 LINE
    line_token = os.environ.get("LINE_TOKEN")
    user_id = os.environ.get("USER_ID")
    if not line_token or not user_id:
        print("❌ 找不到 LINE 金鑰。")
        return

    batch_size = 15
    url = "https://api.line.me/v2/bot/message/push"
    headers = {
        "Authorization": f"Bearer {line_token}",
        "Content-Type": "application/json"
    }

    for i in range(0, total_bids, batch_size):
        chunk = df.iloc[i:i + batch_size]
        msg = f"\n🔍 標案搜尋結果 ({i+1}~{min(i+batch_size, total_bids)} / 共 {total_bids} 筆)：\n"
        msg += "-" * 20 + "\n"
        for _, row in chunk.iterrows():
            msg += f"📌 {row['內容']}\n📅 {row['日期']} | 🔑 {row['關鍵字']}\n\n"

        payload = {"to": user_id, "messages": [{"type": "text", "text": msg}]}
        with httpx.Client(timeout=15.0) as client:
            r = client.post(url, headers=headers, json=payload)
            if r.status_code == 200:
                print(f"✅ 成功發送第 {i+1} 批次")
            else:
                print(f"❌ 第 {i+1} 批次發送失敗: {r.text}")

if __name__ == "__main__":
    main()
