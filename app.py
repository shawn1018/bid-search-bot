import streamlit as st
import pandas as pd
import httpx
import re
from bs4 import BeautifulSoup

# --- 1. 自動讀取關鍵字與排除關鍵詞 ---
def read_text_file(filename, default=""):
    for enc in ("utf-8", "big5"):
        try:
            with open(filename, "r", encoding=enc) as f:
                return f.read().strip()
        except FileNotFoundError:
            return default
        except UnicodeDecodeError:
            continue
    return default

# --- 2. AI 智慧分析函數（REST API + Google Search Grounding） ---
def ai_analyze_tender_with_google_search(tender_name):
    api_key = st.secrets.get("GEMINI_API_KEY")
    if not api_key:
        return "❌ 未設定 GEMINI_API_KEY，請檢查 Streamlit Secrets。"

    prompt = f"""
    請使用 Google 搜尋引擎詳細搜尋並專業分析以下台灣政府標案：
    標案名稱：「{tender_name}」

    請利用你的 Grounding 能力，為我整理出該標案最精確的內容：
    1. **預算金額** (請務必查出具體新台幣金額，若無公開請說明)
    2. **截標與開標日期時間**
    3. **標案案號** (若有)
    4. **案件背景與詳細脈絡** (包含新聞、捐贈背景或機關說明)
    5. **廠商投標資格關鍵要求**
    6. **標案工作重點 (3點核心條列)**
    7. **AI 商業評估** (包含風險評估或商機建議)

    請使用『繁體中文』，以專業 Markdown 格式回覆。
    """

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "tools": [{"googleSearch": {}}]
    }

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(url, json=payload)
            if resp.status_code != 200:
                return f"❌ Google API 伺服器錯誤: {resp.status_code}\n{resp.text}"

            data = resp.json()
            candidate = data.get("candidates", [{}])[0]
            text_response = candidate.get("content", {}).get("parts", [{}])[0].get("text", "無法生成摘要。")

            source_info = ""
            grounding = candidate.get("groundingMetadata", {})
            rendered_content = grounding.get("searchEntryPoint", {}).get("renderedContent")
            if rendered_content:
                source_info = "\n\n---\n📚 **Google 實時搜尋來源：**\n" + rendered_content

            return text_response + source_info
    except Exception as e:
        return f"API 請求時發生錯誤: {e}"

# --- 3. 核心標案列表搜尋邏輯 ---
def search_keyword_sync(keyword):
    url = "https://www.taiwanbuying.com.tw/Query_KeywordAction.ASP"
    headers = {
        "User-Agent": "Mozilla/5.0",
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
                            "序號": match.group(1),
                            "內容": match.group(2).strip(),
                            "日期": match.group(3).strip(),
                            "關鍵字": keyword
                        })
            return results
    except Exception:
        return []

# --- 4. Streamlit 網頁介面 ---
st.set_page_config(page_title="標案 AI 搜尋系統 v2.5", layout="wide")
st.title("🚀 標案 AI 搜尋與 Google 2.5 實時分析")

if "df" not in st.session_state:
    st.session_state.df = None
if "excluded_count" not in st.session_state:
    st.session_state.excluded_count = 0

init_kw = read_text_file("keywords.txt", default="文物\n整飭\n書畫")
init_exclude_kw = read_text_file("exclude_keywords.txt", default="")

col1, col2 = st.columns(2)
with col1:
    keywords_input = st.text_area(
        "🔧 搜尋關鍵字 (一行一個，同步 keywords.txt):",
        value=init_kw,
        height=150
    )
with col2:
    exclude_input = st.text_area(
        "🚫 排除關鍵詞 (包含這些詞就刪去，一行一個，同步 exclude_keywords.txt):",
        value=init_exclude_kw,
        height=150,
        placeholder="例如：\n停車場\n空調\n公廁"
    )

if st.button("🔍 開始搜尋並同步清單"):
    keywords = [k.strip() for k in keywords_input.split("\n") if k.strip()]
    exclude_keywords = [k.strip() for k in exclude_input.split("\n") if k.strip()]

    if not keywords:
        st.warning("請至少輸入一個搜尋關鍵字。")
    else:
        with st.spinner("📡 正在抓取並篩選最新標案清單..."):
            all_data = []
            for kw in keywords:
                all_data.extend(search_keyword_sync(kw))

        if all_data:
            df = pd.DataFrame(all_data)
            # 依日期由新到舊排序 + 去重
            df["日期_tmp"] = pd.to_datetime(
                df["日期"].str.extract(r"(\d{4}/\d{1,2}/\d{1,2})")[0],
                errors="coerce"
            )
            df = df.sort_values(by="日期_tmp", ascending=False)
            df = df.drop_duplicates(subset=["內容"], keep="first").reset_index(drop=True)
            df = df.drop(columns=["日期_tmp"])

            # 二次篩選：刪去包含「排除關鍵詞」的標案
            excluded_count = 0
            if exclude_keywords:
                exclude_mask = df["內容"].apply(
                    lambda text: any(ex.lower() in str(text).lower() for ex in exclude_keywords)
                )
                excluded_count = int(exclude_mask.sum())
                df = df[~exclude_mask].reset_index(drop=True)

            st.session_state.excluded_count = excluded_count

            if not df.empty:
                df["序號"] = df.index + 1
                st.session_state.df = df
            else:
                st.session_state.df = None
                st.warning(f"原本抓到並去重後有標案，但已全部被排除關鍵詞過濾掉（共排除 {excluded_count} 筆）。")
        else:
            st.session_state.df = None
            st.session_state.excluded_count = 0
            st.error("找不到符合條件的標案。")

# --- 5. 顯示結果、AI 分析與 LINE 推播 ---
if st.session_state.df is not None:
    df = st.session_state.df
    msg_summary = f"✅ 找到 {len(df)} 筆標案（已按日期由新到舊排序）。"
    if st.session_state.excluded_count > 0:
        msg_summary += f" 已自動排除 {st.session_state.excluded_count} 筆包含黑名單關鍵詞的標案。"
    st.success(msg_summary)
    st.dataframe(df, use_container_width=True)

    csv = df.to_csv(index=False).encode("utf-8-sig")
    st.download_button("📥 下載結果 (CSV)", csv, "標案總匯總.csv", "text/csv")

    st.markdown("---")
    st.subheader("🧠 Gemini 2.5 × Google 實時深度分析")
    st.write("直接呼叫 Google API 查出標案背景與預算。")
    selected_tender = st.selectbox("請選擇想分析的標案:", options=df["內容"].tolist())

    if st.button("🚀 執行 AI 深度分析 (含全網預算查詢)"):
        with st.spinner("Gemini 2.5 正在調用 Google 搜尋引擎分析中 (約需10秒)..."):
            analysis = ai_analyze_tender_with_google_search(selected_tender)
            st.markdown(analysis)

    st.markdown("---")
    st.subheader("🤖 LINE 群組一鍵推播")
    if st.button("🚀 傳送清單到 LINE 群組"):
        try:
            line_token = st.secrets["LINE_TOKEN"]
            user_id = st.secrets["USER_ID"]
            msg = f"\n🔍 標案搜尋結果 (共 {len(df)} 筆)：\n" + "-" * 15 + "\n"
            for _, row in df.head(15).iterrows():
                msg += f"📌 {row['內容']}\n📅 {row['日期']} | 🔑 {row['關鍵字']}\n\n"
            if len(df) > 15:
                msg += f"...等其他 {len(df) - 15} 筆，請至系統查看。"

            payload = {"to": user_id, "messages": [{"type": "text", "text": msg}]}
            headers = {"Authorization": f"Bearer {line_token}", "Content-Type": "application/json"}
            with httpx.Client(timeout=15.0) as client:
                r = client.post("https://api.line.me/v2/bot/message/push", headers=headers, json=payload)
                if r.status_code == 200:
                    st.success("✅ 已傳送至 LINE")
                    st.balloons()
                else:
                    st.error(f"發送失敗: {r.text}")
        except Exception:
            st.error("❌ 金鑰設定錯誤，請檢查 Streamlit Secrets。")
