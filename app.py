import streamlit as st
import fitz
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity
from openai import OpenAI
from openai import AsyncOpenAI
import numpy as np
import re
import math
import io
import csv
import base64
import streamlit.components.v1 as components
from streamlit_paste_button import paste_image_button
import hashlib
import concurrent.futures
import asyncio
from google import genai
from google.genai import types
import time

# --- 外部CSSの読み込み ---
def local_css(file_name):
    try:
        with open(file_name, encoding="utf-8") as f:
            st.markdown(f'<style>{f.read()}</style>', unsafe_allow_html=True)
    except FileNotFoundError:
        pass

# --- 時間フォーマット関数 ---
def format_time(seconds):
    if seconds < 60:
        return f"{int(seconds)}秒"
    else:
        m = int(seconds // 60)
        s = int(seconds % 60)
        return f"{m}分{s}秒（{int(seconds)}秒）"

# --- 定数 ---
COST_PER_1M_TOKENS_USD = 0.02
EXCHANGE_RATE_JPY = 150

# Gemini 3 Flash 料金 (暫定単価: 入力$0.075/1M, 出力$0.30/1M)
COST_GEMINI_INPUT_1M = 0.075
COST_GEMINI_OUTPUT_1M = 0.30

# OpenAI GPT-4o 料金 (暫定単価: 入力$5.00/1M, 出力$15.00/1M)
COST_GPT4O_INPUT_1M = 5.00
COST_GPT4O_OUTPUT_1M = 15.00

# --- UI設定 ---
st.set_page_config(page_title="データ照合 / OCRツール", layout="wide")
local_css(".streamlit/style.css")

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Noto+Sans+JP:wght@500;700&display=swap');

    .block-container {
        padding-top: 3.5rem !important; 
        padding-bottom: 2rem !important;
    }
    
    .main-title {
        font-family: 'Noto Sans JP', sans-serif;
        font-size: 2.2rem;
        font-weight: 700;
        color: #1f2937;
        margin-bottom: 0.2rem;
    }
    .main-caption {
        font-family: 'Noto Sans JP', sans-serif;
        font-size: 1.1rem;
        color: #6b7280;
        margin-bottom: 2rem;
    }

    .metric-card {
        background-color: #ffffff;
        border: 1px solid #e0e0e0;
        border-radius: 8px;
        padding: 20px;
        box-shadow: 2px 2px 10px rgba(0,0,0,0.03);
        min-height: 140px; 
    }
    .metric-title {
        font-size: 14px;
        color: #666;
        margin-bottom: 8px;
        font-weight: 500;
    }
    .metric-value {
        font-size: 24px;
        font-weight: bold;
        color: #333;
    }
    
    details.metric-details-expander {
        margin-top: 10px;
    }
    details.metric-details-expander summary {
        font-size: 13px;
        color: #3b82f6;
        cursor: pointer;
        font-weight: 500;
        outline: none;
    }
    details.metric-details-expander summary:hover {
        color: #2563eb;
    }
    .metric-details-content {
        font-size: 12px;
        color: #888;
        margin-top: 10px;
        line-height: 1.5;
        border-top: 1px dashed #eee;
        padding-top: 10px;
    }
</style>
""", unsafe_allow_html=True)


# ==========================================
# ログイン画面の表示
# ==========================================
if not st.user.get("is_logged_in", False):
    st.markdown("""
        <h1 style='font-size: 40px; text-align: center; margin-bottom: 30px; margin-top: 50px;'>
            📋 データ照合ツール
        </h1>
    """, unsafe_allow_html=True)

    # カラムを使って中央に配置
    _, form_col, _ = st.columns([3, 2, 3])
    with form_col:
        st.warning('Googleアカウントでログインしてください。')
        if st.button("Googleアカウントでログイン", icon=":material/login:", width='stretch'):
            st.login()

    st.stop()


# ==========================================
# ログイン成功後のメインレイアウト
# ==========================================

# タイトルの表示判定のために app_mode を先に取得
if "show_manual" not in st.session_state:
    st.session_state.show_manual = False
if "app_mode" not in st.session_state:
    st.session_state.app_mode = "データ照合"

def toggle_manual(state):
    st.session_state.show_manual = state

# --- ★メニュー部分（タイトルの前でapp_modeを確定させる） ---
with st.sidebar:
    st.subheader("🚀 メニュー")
    
    col_menu1, col_menu2 = st.columns([1.2, 1])
    with col_menu1:
        if st.button("📋 データ照合", use_container_width=True, type="primary" if st.session_state.app_mode == "データ照合" else "secondary"):
            st.session_state.app_mode = "データ照合"
            st.rerun()
    with col_menu2:
        if st.button("⚡️ OCR", use_container_width=True, type="primary" if st.session_state.app_mode == "OCR (文字抽出)" else "secondary"):
            st.session_state.app_mode = "OCR (文字抽出)"
            st.rerun()
            
    app_mode = st.session_state.app_mode
    st.divider()

col_title, col_logout = st.columns([4, 1.5], vertical_alignment="bottom")

with col_title:
    if app_mode == "データ照合":
        st.markdown('<div class="main-title">📋 データ照合ツール</div>', unsafe_allow_html=True)
        st.markdown('<div class="main-caption">文書整合性解析ダッシュボード</div>', unsafe_allow_html=True)
    elif app_mode == "OCR (文字抽出)":
        st.markdown('<div class="main-title">⚡️ OCR (文字抽出)ツール</div>', unsafe_allow_html=True)
        st.markdown('<div class="main-caption">スプレッドシート用 TSVデータの抽出（PDF・画像→TSV）</div>', unsafe_allow_html=True)

with col_logout:
    user_name = st.user.get("name", "ゲスト") if hasattr(st.user, "get") else "ゲスト"
    st.markdown(f"<div style='text-align: right; margin-bottom: 5px; color: #4b5563;'>ようこそ！ <strong>{user_name}</strong> さん</div>", unsafe_allow_html=True)
    
    if st.button("ログアウト", icon=":material/logout:", width='stretch', key="logout_button"):
        st.logout()

# --- ロジック関数 ---
def clean_text(text):
    if not isinstance(text, str): return ""
    return re.sub(r'\s+', '', text)

# コピペ度（文字列の一致割合）を計算するアルゴリズム
def get_ngram_similarity(text1, text2, n=3):
    if not text1 or not text2:
        return 0.0
    t1 = re.sub(r'\s+', '', text1)
    t2 = re.sub(r'\s+', '', text2)
    if len(t1) < n or len(t2) < n:
        return 1.0 if t1 == t2 else 0.0
        
    set1 = set([t1[i:i+n] for i in range(len(t1)-n+1)])
    set2 = set([t2[i:i+n] for i in range(len(t2)-n+1)])
    
    if not set1:
        return 0.0
    
    # 比較元の構成要素が、比較先にどれだけ含まれているかの割合を算出
    intersection = len(set1 & set2)
    return intersection / len(set1)

def get_embeddings_batch(client, texts, model="text-embedding-3-small", batch_size=100, max_workers=5):
    all_embeddings = [None] * len(texts)
    total_tokens = 0
    
    batches = []
    for i in range(0, len(texts), batch_size):
        batch_texts = [t if len(t) > 2 else "empty" for t in texts[i:i + batch_size]]
        batches.append((i, batch_texts))
        
    def fetch_embedding(batch_data):
        start_idx, b_texts = batch_data
        response = client.embeddings.create(input=b_texts, model=model)
        return start_idx, [data.embedding for data in response.data], response.usage.total_tokens

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [executor.submit(fetch_embedding, batch) for batch in batches]
        for future in concurrent.futures.as_completed(futures):
            start_idx, embeddings, tokens = future.result()
            for j, emb in enumerate(embeddings):
                if start_idx + j < len(all_embeddings):
                    all_embeddings[start_idx + j] = emb
            total_tokens += tokens
            
    return all_embeddings, total_tokens


# --- Gemini OCR用 非同期ロジック ---
async def process_pdf_async(gemini_client, pdf_file):
    model_id = "gemini-3-flash-preview"
    pdf_data = pdf_file.getvalue()
    
    # プロンプトをより「TSV強制」の内容に強化
    prompt = """
    添付されたPDFの表データを一字一句漏らさず抽出し、スプレッドシートにそのまま貼り付けられる【TSV（タブ区切り）形式】で出力してください。

    【重要：出力形式の厳守】
    - **絶対にJSON形式で出力しないでください。**
    - **Markdownのコードブロック（```tsv や ```json）で囲まないでください。**
    - 1行目のヘッダーから直接、タブ区切りのテキストを開始してください。

    【抽出の鉄則】
    1. **完全なる原文ママ**: PDF内の文字、記号、句読点を「見たまま」抽出。
       - 漢字の変換や補完、同義語への言い換え、住所の修正などは【絶対禁止】です。
    2. **要約・省略は絶対禁止**: 
       - 商品説明文などの長文も、一文字も省略せずに全て書き出してください。
    3. **TSV構造**: セル内の改行はダブルクォーテーションで囲んで1セルとして出力。
    """

    try:
        response = await gemini_client.aio.models.generate_content(
            model=model_id,
            contents=[
                types.Part.from_bytes(data=pdf_data, mime_type="application/pdf"),
                prompt
            ],
            config=types.GenerateContentConfig(
                temperature=0.0
            )
        )
        
        raw_text = response.text.strip()
        
        # --- セーフティネット：もしJSONが返ってきたら自動でTSVに変換する ---
        if raw_text.startswith('[') or raw_text.startswith('{'):
            try:
                # JSONとして読み込み
                import json
                json_data = json.loads(raw_text)
                # Pandasを経由してTSV文字列に変換
                df_temp = pd.DataFrame(json_data)
                output = io.StringIO()
                df_temp.to_csv(output, sep='\t', index=False, quoting=1) # クォーティングあり
                raw_text = output.getvalue()
            except:
                pass # 変換失敗時はそのまま返す

        # Markdownの装飾（```）が残っていたら除去
        raw_text = re.sub(r'^```[a-z]*\n', '', raw_text)
        raw_text = re.sub(r'\n```$', '', raw_text)

        usage = response.usage_metadata
        return {
            "filename": pdf_file.name, 
            "result": raw_text, 
            "success": True,
            "in_tokens": usage.prompt_token_count,
            "out_tokens": usage.candidates_token_count
        }
    except Exception as e:
        return {"filename": pdf_file.name, "result": str(e), "success": False, "in_tokens": 0, "out_tokens": 0}

async def run_ocr_tasks(gemini_client, files, progress_bar, status_text):
    total = len(files)
    
    # 完了順序がバラバラになっても元のファイル順を維持するためのラッパー
    async def wrapped_task(idx, f):
        res = await process_pdf_async(gemini_client, f)
        return idx, res

    tasks = [asyncio.create_task(wrapped_task(i, f)) for i, f in enumerate(files)]
    results_dict = {}
    completed = 0
    
    progress_bar.progress(0)
    status_text.markdown("**1. AIにデータを送信しています... (0%)**")
    
    # 完了したタスクから順次プログレスバーを更新
    for task in asyncio.as_completed(tasks):
        idx, res = await task
        results_dict[idx] = res
        completed += 1
        prog = int((completed / total) * 100)
        progress_bar.progress(prog)
        status_text.markdown(f"**2. AIがデータを抽出中... ({completed}/{total}件完了) - {prog}%**")
        
    # 元のアップロード順に戻してリスト化
    return [results_dict[i] for i in range(total)]


# --- OpenAI OCR用 非同期ロジック ---
async def extract_tsv_from_image_async(client, file):
    image_bytes = file.getvalue()
    mime_type = file.type
    file_name = file.name
    image_base64 = base64.b64encode(image_bytes).decode('utf-8')
    
    system_prompt = """あなたは視覚機能を持つ超高精度のデータ入力専門家AIです。
【最重要指令】
提供される画像の文字を一文字の漏れもなく、完璧に書き起こして出力してください。
画像に書かれている文字を「見たまま」忠実に抽出することがあなたの唯一の目的です。
勝手に文章を作ったり、文脈から推測して言葉を補ったり、言い換えたりすることは【絶対禁止】です。要約や省略も絶対に許されません。"""
    
    user_prompt = """
以下の画像の表（またはテキスト）を読み取り、TSV（タブ区切り）形式のテキストとして出力してください。

【表の構造と列の定義】
画像は縦の罫線で明確に区切られた、以下の8列で構成されています。（※もし1つのセルのテキストのみの画像が送られた場合は、そのテキストだけを忠実に抽出してください）
1. 通し番号
2. 管理コード
3. 事業者名
4. 返礼品名
5. サイト掲載状況
6. 2023年7月31日に発出したサイバーレコードが作成していた商品詳細文
7. 2024年07月30日時点返礼品データ（スチームシップが作成した説明文）
8. 2024年12月20日時点返礼品データ（サイバーレコードが作成した説明文）

【厳守事項 - フォーマット】
1. 出力は純粋なTSVテキストのみ（Markdownの```tsvブロックや説明文は一切不要）。
2. 列の区切りは「タブ(\t)」、行の区切りは「改行(\n)」です。
3. **【最重要：セル内の改行と空白行について】**
   同じセルの中にあるテキストの改行は、実際の改行を使わず「<br>」を出力してください。
   段落と段落の間に空白行（空行）がある場合は、「<br><br>」のように出力し、元のテキストの行間隔を完全に再現してください。
4. 空白のセルがある場合は、必ずタブを出力して列の位置をキープすること。

【厳守事項 - テキスト抽出（ハルシネーション対策）】
1. 画像に記載されているテキストは、記号や句読点を含め、一言一句正確に「原文ママ」で書き起こすこと。漢字の変換や同義語への言い換えは【絶対禁止】です。
2. 文脈から意味を推測して文章を綺麗に整えたり、画像に存在しない言葉を勝手に付け足したりしないでください。
3. 画像の文字が一部見えにくく、結果として文章が不自然・不完全な日本語になったとしても、絶対に推測で修正しないでください。「視覚的に確認できた文字だけ」をそのまま出力してください。
"""
    try:
        response = await client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{image_base64}", "detail": "high"}}
                    ]
                }
            ],
            temperature=0.0
        )
        raw_text = response.choices[0].message.content
        cleaned_text = raw_text.replace("```tsv\n", "").replace("```text\n", "").replace("```\n", "").replace("```", "").strip()
        
        output_io = io.StringIO()
        writer = csv.writer(output_io, delimiter='\t', quotechar='"', quoting=csv.QUOTE_MINIMAL)
        
        for line in cleaned_text.split('\n'):
            if not line.strip():
                continue
            
            columns = line.split('\t')
            processed_cols = []
            
            for col in columns:
                col = col.replace("<br>", "\n")
                processed_cols.append(col)
            
            writer.writerow(processed_cols)
            
        final_result = output_io.getvalue().strip()
        
        usage = response.usage
        return {
            "filename": file_name,
            "result": final_result,
            "success": True,
            "in_tokens": usage.prompt_tokens,
            "out_tokens": usage.completion_tokens
        }
        
    except Exception as e:
        return {"filename": file_name, "result": str(e), "success": False, "in_tokens": 0, "out_tokens": 0}
    
async def run_ocr_tasks_openai(openai_client, files, progress_bar, status_text):
    total = len(files)
    
    async def wrapped_task(idx, f):
        res = await extract_tsv_from_image_async(openai_client, f)
        return idx, res

    tasks = [asyncio.create_task(wrapped_task(i, f)) for i, f in enumerate(files)]
    results_dict = {}
    completed = 0
    
    progress_bar.progress(0)
    status_text.markdown("**1. AIに画像を送信しています... (0%)**")
    
    for task in asyncio.as_completed(tasks):
        idx, res = await task
        results_dict[idx] = res
        completed += 1
        prog = int((completed / total) * 100)
        progress_bar.progress(prog)
        status_text.markdown(f"**2. AIがデータを抽出中... ({completed}/{total}件完了) - {prog}%**")
        
    return [results_dict[i] for i in range(total)]


# --- サイドバー ---
with st.sidebar:
    # 機能切り替え (冒頭で定義済みのため、残りの設定を記述)
    st.subheader("⚙️ 解析設定")
    # APIキー設定
    api_key_openai = st.secrets.get("OPENAI_API_KEY") or (st.secrets["openai"].get("OPENAI_API_KEY") if "openai" in st.secrets else None)
    api_key_gemini = st.secrets["gemini"].get("api_key") if "gemini" in st.secrets else None
    
    if app_mode == "データ照合":
        if api_key_openai: st.success("OpenAI 接続完了")
        else: st.error("OpenAI APIキー未設定")

        with st.expander("🛠️ 判定しきい値", expanded=False):
            st.markdown("""
            以下の設定値以上のスコアが出たものを「要確認」として赤くハイライトします。
            """)
            threshold_ai = st.slider("AI類似度のしきい値", 0.0, 1.0, 0.70, 0.01)
            threshold_ngram = st.slider("コピペ度のしきい値", 0.0, 1.0, 0.30, 0.01)
        
        st.divider()
        st.subheader("📁 解析データの指定")
        
        # --- インポートエリアを上にまとめる ---
        uploaded_csv = st.file_uploader("比較元リスト (CSV)", type="csv")
        uploaded_pdfs = st.file_uploader("比較対象資料 (PDF / CSV) ※複数選択可", type=["pdf", "csv"], accept_multiple_files=True)
        
        target_column = None
        target_column_2 = None
        has_target_csv = any(f.name.lower().endswith('.csv') for f in uploaded_pdfs) if uploaded_pdfs else False
        
        # --- セレクトボックスエリアを下部にまとめる ---
        if uploaded_csv is not None or has_target_csv:
            st.markdown("<div style='margin-top: 10px; margin-bottom: 5px; font-weight: 500; font-size: 14px; color: #4b5563;'>🎯 照合対象列の選択</div>", unsafe_allow_html=True)
            
            if uploaded_csv is not None:
                df_cols = pd.read_csv(uploaded_csv, nrows=0).columns.tolist()
                uploaded_csv.seek(0)
                target_column = st.selectbox("比較元リスト", df_cols)
            
            if has_target_csv:
                target_csv_file = next(f for f in uploaded_pdfs if f.name.lower().endswith('.csv'))
                target_csv_file.seek(0)
                df_tgt_cols = pd.read_csv(target_csv_file, nrows=0).columns.tolist()
                target_csv_file.seek(0)
                target_column_2 = st.selectbox("比較対象資料 (CSV用)", df_tgt_cols)
                
            st.markdown("<div style='margin-bottom: 10px;'></div>", unsafe_allow_html=True)
        # ---------------------------------------------------

        # 実行可能条件の判定
        can_run = uploaded_csv and uploaded_pdfs and api_key_openai and (target_column is not None)
        if has_target_csv and (target_column_2 is None):
            can_run = False
            
        run_button = st.button("🔍 解析を実行する", type="primary", disabled=not can_run, width='stretch')
    
    else: # OCR
        ocr_api_choice = st.radio("使用するAPIを選択", ["Gemini (PDF用)", "OpenAI (画像用)"], horizontal=True)

        if ocr_api_choice == "Gemini (PDF用)":
            if api_key_gemini: st.success("Gemini 接続完了")
            else: st.error("Gemini APIキー未設定")

            st.subheader("📄 OCR資料の指定")
            uploaded_ocr_files = st.file_uploader("PDFファイルをアップロード (複数可)", type="pdf", accept_multiple_files=True)
            run_ocr_button = st.button("⚡️OCR開始", type="primary", disabled=not (uploaded_ocr_files and api_key_gemini), width='stretch')
        else:
            if api_key_openai: st.success("OpenAI 接続完了")
            else: st.error("OpenAI APIキー未設定")

            st.subheader("📄 OCR資料の指定")
            
            # --- セッション状態の初期化 ---
            if "pasted_images" not in st.session_state:
                st.session_state.pasted_images = []
            # ペーストボタンの記憶をリセットするためのカウンター
            if "paste_key_counter" not in st.session_state:
                st.session_state.paste_key_counter = 0

            # 既存のファイルアップローダー
            uploaded_ocr_files = st.file_uploader("画像ファイルをアップロード (複数可)", type=["png", "jpg", "jpeg"], accept_multiple_files=True)
            if uploaded_ocr_files is None:
                uploaded_ocr_files = []

            # --- クリップボード貼り付けボタン ---
            # ✨変更：keyにカウンターを含めることで、強制的に状態をリセットできるようにする
            paste_result = paste_image_button(
                label="📋 クリップボードから画像を追加",
                text_color="#ffffff",
                background_color="#3b82f6",
                hover_background_color="#2563eb",
                key=f"paste_button_{st.session_state.paste_key_counter}"
            )

            # 画像が貼り付けられた場合の処理
            if paste_result.image_data is not None:
                img_io = io.BytesIO()
                paste_result.image_data.save(img_io, format='PNG')
                img_bytes = img_io.getvalue()
                
                img_hash = hashlib.md5(img_bytes).hexdigest()
                
                already_exists = any(img.get("hash") == img_hash for img in st.session_state.pasted_images)
                if not already_exists:
                    st.session_state.pasted_images.append({
                        "hash": img_hash,
                        "bytes": img_bytes,
                        "name": f"貼り付け画像_{len(st.session_state.pasted_images) + 1}.png"
                    })

            # --- APIに渡すためのダミークラス ---
            class PastedFile:
                def __init__(self, img_bytes, name):
                    self._bytes = img_bytes
                    self.name = name
                    self.type = "image/png"
                def getvalue(self):
                    return self._bytes

            # 貼り付けられた画像のプレビュー表示
            if st.session_state.pasted_images:
                st.markdown("**📌 貼り付けた画像:**")
                
                img_to_delete = None # 削除対象のハッシュを一時保存する変数

                # ✨変更：画像をループで回し、横に❌ボタンを配置する
                for idx, pasted_img in enumerate(st.session_state.pasted_images):
                    # 画像とボタンを横並びにするレイアウト（下揃え）
                    col_img, col_btn = st.columns([3, 1], vertical_alignment="bottom")
                    
                    with col_img:
                        st.image(pasted_img["bytes"], caption=pasted_img["name"], width=150)
                    with col_btn:
                        if st.button("❌", key=f"del_btn_{pasted_img['hash']}_{idx}"):
                            img_to_delete = pasted_img["hash"]
                            
                    uploaded_ocr_files.append(PastedFile(pasted_img["bytes"], pasted_img["name"]))
                
                # 個別削除の実行
                if img_to_delete:
                    # 該当の画像だけリストから除外
                    st.session_state.pasted_images = [img for img in st.session_state.pasted_images if img["hash"] != img_to_delete]
                    # ボタンの記憶（古い画像のキャッシュ）を強制リセット
                    st.session_state.paste_key_counter += 1 
                    st.rerun()

                # 一括リセット用ボタン
                if st.button("🗑️ すべての貼り付け画像をクリア", width='stretch'):
                    st.session_state.pasted_images = []
                    # こちらも記憶を強制リセット
                    st.session_state.paste_key_counter += 1 
                    st.rerun()

            st.divider()
            
            # ファイルアップロードか画像貼り付け、どちらかがあればボタンを有効化
            run_ocr_button = st.button("⚡️OCR開始", type="primary", disabled=not (uploaded_ocr_files and api_key_openai), width='stretch')

    progress_bar = st.empty()
    status_text = st.empty()
    js_placeholder = st.empty()

    st.divider()
    if st.button("📖 マニュアルを開く", width='stretch'):
        toggle_manual(True)
        
    # スクロール用の目印（透明な箱）をサイドバー最下部に設置
    st.markdown('<div id="sidebar-bottom"></div>', unsafe_allow_html=True)

# --- 動的マニュアル表示 ---
if st.session_state.show_manual:
    st.markdown('<div class="custom-card">', unsafe_allow_html=True)
    if app_mode == "データ照合":
        st.markdown(f"""
        ### 📖 操作マニュアル (データ照合)
        
        **🔍 照合の仕組み**
        比較元のCSVデータの指定列と、比較先の資料（PDFの全ページ、またはCSVの指定行）を総当たりで比較し、2つの指標で類似度を検知します。
        
        **🧠 AI類似度とは？ (意味の類似度検知)**
        - **仕組み**: OpenAIの「`text-embedding-3-small`」モデルを使用し、文章の意味や文脈を数値化して比較します。
        - **特徴**: テキストや言い回しが違っても、内容が同じであれば高いスコアが出ます。高速かつ安価に長文を比較するのに最も適した最先端モデルであるため採用しています。
        - **しきい値の目安 (現在： {threshold_ai})**: **0.70〜0.80** を超えると、商品の特徴や構成が類似している可能性が高いです。（最大値：1.0）全く違う商品でもジャンルが同じだけで0.60程度になるため、高めの設定が推奨です。
        
        **📝 コピペ度とは？ (文字の類似度検知)**
        - **仕組み**: AIを使わず「N-gram」という数式で、文字列がどれだけ一致しているかを分析します。
        - **特徴**: AIが苦手な「意味は似ているが違う商品」を弾き、文字を入れ替えたリライト文章（コピペ）を正確に見抜きます。
        - **しきい値の目安 (現在： {threshold_ngram})**: **0.30〜0.40** を超えたら要注意です。（最大値：1.0）文章をリライトされると数学的な一致率は想像以上に下がるため、0.30という低めの設定が推奨です。
        """)
    else:
        st.markdown("""
        ### 📖 操作マニュアル (OCR)
        
        **⚡️ OCRの仕組み**
        アップロードされたPDFや画像から、表やテキストの構造を保ったまま文字を抽出し、スプレッドシートに貼り付けやすい「TSV（タブ区切り）形式」に変換します。
        
        **🤖 使用モデルについて**
        - **Gemini 3 Flash (PDF用)**: Googleの最新モデル。長文や複数ページのPDFを一瞬で読み取る処理速度の速さと、フォーマット保持能力の高さから採用しています。
        - **GPT-4o (画像用)**: OpenAIの最高精度モデル。画像内の見えにくい文字の認識や、複雑な表構造を正確にテキスト化する視覚（ビジョン）能力が圧倒的に高いため採用しています。
        """)
    st.button("マニュアルを閉じる", on_click=toggle_manual, args=(False,), width='stretch')
    st.markdown('</div>', unsafe_allow_html=True)


# ==========================================
# OCR モード 実行・表示処理
# ==========================================
if app_mode == "OCR (文字抽出)":
    if run_ocr_button:
        start_time = time.time()
        
        # 使用したAPIを記録
        st.session_state.ocr_api_choice = ocr_api_choice
        
        # OCR開始時にサイドバーを即座に一番下までスクロールさせる
        with js_placeholder:
                components.html(
                    """
                    <script>
                    setTimeout(() => {
                        const bottom = window.parent.document.getElementById('sidebar-bottom');
                        if(bottom) {
                            bottom.scrollIntoView({behavior: 'smooth', block: 'end'});
                        }
                    }, 100);
                    </script>
                    """,
                    height=0
                )
            
        if ocr_api_choice == "Gemini (PDF用)":
            gemini_client = genai.Client(api_key=api_key_gemini)
            with st.spinner("Geminiが全リクエストを並列処理中..."):
                ocr_results = asyncio.run(run_ocr_tasks(gemini_client, uploaded_ocr_files, progress_bar, status_text))
        else:
            async_openai_client = AsyncOpenAI(api_key=api_key_openai)
            with st.spinner("OpenAIが全リクエストを並列処理中..."):
                ocr_results = asyncio.run(run_ocr_tasks_openai(async_openai_client, uploaded_ocr_files, progress_bar, status_text))
            
        st.session_state.ocr_results = ocr_results
        st.session_state.ocr_elapsed_time = time.time() - start_time
        
        # 完了表示
        progress_bar.progress(100)
        status_text.markdown("✨ **OCR抽出が完了しました (100%)**")

    if "ocr_results" in st.session_state:
        used_api = st.session_state.get("ocr_api_choice", "Gemini (PDF用)")
        
        # コスト計算
        total_in = sum(r.get("in_tokens", 0) for r in st.session_state.ocr_results if r["success"])
        total_out = sum(r.get("out_tokens", 0) for r in st.session_state.ocr_results if r["success"])
        
        # APIごとの料金内訳計算
        if used_api == "Gemini (PDF用)":
            in_cost_jpy = (total_in / 1_000_000 * COST_GEMINI_INPUT_1M) * EXCHANGE_RATE_JPY
            out_cost_jpy = (total_out / 1_000_000 * COST_GEMINI_OUTPUT_1M) * EXCHANGE_RATE_JPY
            api_name = "Gemini API"
            model_name = "Gemini 3 Flash"
        else:
            in_cost_jpy = (total_in / 1_000_000 * COST_GPT4O_INPUT_1M) * EXCHANGE_RATE_JPY
            out_cost_jpy = (total_out / 1_000_000 * COST_GPT4O_OUTPUT_1M) * EXCHANGE_RATE_JPY
            api_name = "OpenAI API"
            model_name = "GPT-4o"
            
        ocr_cost_jpy = in_cost_jpy + out_cost_jpy

        st.markdown('<div class="custom-card">', unsafe_allow_html=True)
        col_m1, col_m2, col_m3 = st.columns(3)
        with col_m1:
            st.markdown(f'<div class="metric-card"><div class="metric-title">完了ファイル数</div><div class="metric-value">{len(st.session_state.ocr_results)} 件</div></div>', unsafe_allow_html=True)
        with col_m2:
            st.markdown(f"""
            <div class="metric-card">
                <div class="metric-title">API概算費用 ({api_name})</div>
                <div class="metric-value">約 {ocr_cost_jpy:.3f} 円</div>
                <details class="metric-details-expander">
                    <summary>内訳の詳細を見る</summary>
                    <div class="metric-details-content">
                        <b>【トークン使用内訳】</b><br>
                        📥 入力: {total_in:,} tokens (約{in_cost_jpy:.4f}円)<br>
                        📤 出力: {total_out:,} tokens (約{out_cost_jpy:.4f}円)<br>
                        ※{model_name} 料金モデルを適用
                    </div>
                </details>
            </div>
            """, unsafe_allow_html=True)
        with col_m3:
            elapsed_time_str = format_time(st.session_state.get('ocr_elapsed_time', 0))
            st.markdown(f"""
            <div class="metric-card">
                <div class="metric-title">処理時間</div>
                <div class="metric-value">{elapsed_time_str}</div>
            </div>
            """, unsafe_allow_html=True)
        st.divider()

        for res in st.session_state.ocr_results:
            with st.expander(f"📄 {res['filename']}", expanded=res['success']):
                if res['success']:
                    # ブラウザ制限を回避するカスタムコピーボタン
                    # st.copy_to_clipboard がエラーになる古いバージョンのためのJS実装
                    safe_tsv = res['result'].replace("`", "\\`").replace("$", "\\$")
                    components.html(f"""
                        <button id="copy-btn" style="
                            width: 100%; height: 40px; 
                            background-color: #3b82f6; color: white; 
                            border: none; border-radius: 5px; 
                            cursor: pointer; font-family: sans-serif;
                            font-weight: bold; font-size: 14px;
                            display: flex; align-items: center; justify-content: center;
                        ">📋 スプレッドシートに貼り付け</button>
                        <script>
                        document.getElementById('copy-btn').onclick = function() {{
                            const text = `{safe_tsv}`;
                            navigator.clipboard.writeText(text).then(function() {{
                                const btn = document.getElementById('copy-btn');
                                btn.innerText = "✅ コピー完了！";
                                btn.style.backgroundColor = "#10b981";
                                setTimeout(() => {{
                                    btn.innerText = "📋 スプレッドシートに貼り付け";
                                    btn.style.backgroundColor = "#3b82f6";
                                }}, 2000);
                            }});
                        }};
                        </script>
                    """, height=45)
                    
                    st.text_area("TSVデータ (プレビュー)", value=res['result'], height=300, key=f"text_{res['filename']}_{st.session_state.get('ocr_elapsed_time', 0)}")
                    try:
                        df_preview = pd.read_csv(io.StringIO(res['result']), sep='\t')
                        st.dataframe(df_preview, width='stretch')
                    except:
                        st.info("※ 表形式のプレビューは表示できませんでしたが、抽出データは正常に取得できています。")
                else:
                    st.error(f"エラー: {res['result']}")
        st.markdown('</div>', unsafe_allow_html=True)


# ==========================================
# データ照合 ページ ロジック
# ==========================================
elif app_mode == "データ照合":
    # --- 実行フェーズ ---
    if run_button:
        start_time = time.time()
        csv_name = uploaded_csv.name
        client = OpenAI(api_key=api_key_openai)
        
        try:
            # サイドバーを即座に一番下までスクロールさせる
            with js_placeholder:
                components.html(
                    """
                    <script>
                    setTimeout(() => {
                        const bottom = window.parent.document.getElementById('sidebar-bottom');
                        if(bottom) {
                            bottom.scrollIntoView({behavior: 'smooth', block: 'end'});
                        }
                    }, 100);
                    </script>
                    """,
                    height=0
                )

            progress_bar.progress(0)
            status_text.markdown("**1. 比較対象資料を読み込んでいます... (10%)**")
            
            all_pdf_pages = []
            pdf_files_dict = {} 
            target_is_csv_dict = {} # プレビュー時のCSV判定用フラグ
            
            for target_file in uploaded_pdfs:
                file_bytes = target_file.read()
                pdf_files_dict[target_file.name] = file_bytes
                
                # 拡張子でCSVとPDFの読み込みを分岐
                if target_file.name.lower().endswith('.csv'):
                    target_is_csv_dict[target_file.name] = True
                    target_file.seek(0)
                    df_tgt = pd.read_csv(target_file)
                    for row_idx, row_data in df_tgt.iterrows():
                        text_val = str(row_data[target_column_2]) if target_column_2 in df_tgt.columns else ""
                        all_pdf_pages.append({
                            'pdf_name': target_file.name,
                            'page_num': row_idx + 1,
                            'text': clean_text(text_val)
                        })
                else:
                    target_is_csv_dict[target_file.name] = False
                    doc = fitz.open(stream=file_bytes, filetype="pdf")
                    for page_idx, page in enumerate(doc):
                        all_pdf_pages.append({
                            'pdf_name': target_file.name,
                            'page_num': page_idx + 1,
                            'text': clean_text(page.get_text())
                        })
            
            if not all_pdf_pages:
                st.error("比較対象資料からテキストを抽出できませんでした。")
                st.stop()
                
            st.session_state.pdf_files = pdf_files_dict
            st.session_state.target_is_csv_dict = target_is_csv_dict

            progress_bar.progress(30)
            status_text.markdown("**2. AIが比較できる形式にデータを変換しています... (30%)**")
            
            pdf_texts = [p['text'] for p in all_pdf_pages]
            pdf_embeddings, pdf_tokens = get_embeddings_batch(client, pdf_texts)
            
            progress_bar.progress(50)
            status_text.markdown("**2. AIが比較できる形式にデータを変換しています... (50%)**")

            # --- 選択された列を使用してデータを読み込み ---
            uploaded_csv.seek(0)
            df_origin = pd.read_csv(uploaded_csv)
            desc_texts = [clean_text(t) for t in df_origin[target_column].fillna('').tolist()]
            desc_embeddings, desc_tokens = get_embeddings_batch(client, desc_texts)
            # ----------------------------------------------------------
            
            progress_bar.progress(70)
            status_text.markdown("**3. 全データを横断して照合中です... (70%)**")
            
            sim_scores = cosine_similarity(np.array(desc_embeddings), np.array(pdf_embeddings))
            
            results = []
            total_rows = len(df_origin)
            for i, row in df_origin.iterrows():
                # --- ターゲット列からテキストを取得 ---
                target_desc = clean_text(row[target_column])
                q = target_desc
                
                # --- PDFファイルを横断してすべての候補を収集 ---
                # matches_by_pdf: { 'ファイル名': { 'indices': [index_list], 'has_exact': bool } }
                matches_by_pdf = {}

                # まず、グローバルにしきい値超えまたは完全一致のページを探す
                for idx, p_info in enumerate(all_pdf_pages):
                    score = float(sim_scores[i][idx])
                    ngram_score = get_ngram_similarity(q, p_info['text'])
                    is_exact = bool(q and len(q) > 2 and q in p_info['text'])
                    
                    # ★改修：AIスコア、またはコピペ度のどちらかがそれぞれのしきい値を超えたら拾う
                    if is_exact or score >= threshold_ai or ngram_score >= threshold_ngram:
                        pdf_name = p_info['pdf_name']
                        if pdf_name not in matches_by_pdf:
                            matches_by_pdf[pdf_name] = {'indices': [], 'has_exact': False, 'ngrams': []}
                        
                        matches_by_pdf[pdf_name]['indices'].append(idx)
                        matches_by_pdf[pdf_name]['ngrams'].append(ngram_score) # 記録
                        if is_exact:
                            matches_by_pdf[pdf_name]['has_exact'] = True

                # 1つも基準に届かなかった場合のみ、最高スコアのPDFを1つ救い出す
                if not matches_by_pdf:
                    best_idx = sim_scores[i].argmax()
                    best_pdf = all_pdf_pages[best_idx]['pdf_name']
                    best_ngram = get_ngram_similarity(q, all_pdf_pages[best_idx]['text'])
                    matches_by_pdf[best_pdf] = {'indices': [best_idx], 'has_exact': False, 'ngrams': [best_ngram]}

                # 各PDFごとに精度維持ロジックを適用して行を追加
                for pdf_name, data in matches_by_pdf.items():
                    pdf_indices = data['indices']
                    pdf_ngrams = data['ngrams'] # N-gramリスト
                    has_exact_in_pdf = data['has_exact']
                    
                    # そのPDFファイル内での最大スコアを算出
                    max_score_in_pdf = max([sim_scores[i][idx] for idx in pdf_indices])
                    max_ngram_in_pdf = max(pdf_ngrams)
                    
                    matching_pages = []
                    
                    if has_exact_in_pdf:
                        # そのPDF内に完全一致があれば、完全一致するページだけを表示（ノイズ排除）
                        for idx in pdf_indices:
                            if q and q in all_pdf_pages[idx]['text']:
                                matching_pages.append(all_pdf_pages[idx]['page_num'])
                    else:
                        # 完全一致がない場合、そのPDF内のトップから-0.02以内の僅差ページを抽出
                        for idx in pdf_indices:
                            if sim_scores[i][idx] >= max_score_in_pdf - 0.02:
                                matching_pages.append(all_pdf_pages[idx]['page_num'])

                    # ページ番号をソート
                    matching_pages = sorted(list(set(matching_pages)))
                    
                    res_row = row.to_dict()
                    res_row['対象ファイル'] = pdf_name
                    res_row['対象箇所'] = ", ".join(map(str, matching_pages))
                    res_row['AI類似スコア'] = round(float(max_score_in_pdf), 3)
                    res_row['コピペ度'] = round(float(max_ngram_in_pdf), 3) 
                    res_row['完全一致'] = "★あり" if has_exact_in_pdf else ""
                    # ★改修：要確認の判定基準にそれぞれのしきい値を適用
                    res_row['要確認'] = True if (has_exact_in_pdf or max_score_in_pdf >= threshold_ai or max_ngram_in_pdf >= threshold_ngram) else False
                    
                    results.append(res_row)
                    # --------------------------------------------------------
                
                if i % max(1, total_rows // 10) == 0:
                    current_prog = 70 + int((i / total_rows) * 29)
                    progress_bar.progress(current_prog)
                    status_text.markdown(f"**3. 全データを横断して照合中です... ({current_prog}%)**")
            
            df_res = pd.DataFrame(results)
            
            st.session_state.df_res = df_res
            st.session_state.csv_name = csv_name
            st.session_state.total_tokens = pdf_tokens + desc_tokens
            
            st.session_state.pdf_tokens = pdf_tokens
            st.session_state.desc_tokens = desc_tokens
            
            st.session_state.current_page = 1
            st.session_state.match_elapsed_time = time.time() - start_time
            
            progress_bar.progress(100)
            status_text.markdown("✨ **解析が完了しました (100%)**")

        except Exception as e:
            st.error(f"エラーが発生しました: {e}")

    # --- 結果表示・フィルターセクション ---
    if "df_res" in st.session_state:
        df_res = st.session_state.df_res
        csv_name = st.session_state.csv_name
        total_tokens = st.session_state.total_tokens
        
        pdf_tokens = st.session_state.get('pdf_tokens', 0)
        desc_tokens = st.session_state.get('desc_tokens', 0)
        
        st.markdown('<div class="custom-card">', unsafe_allow_html=True)
        st.subheader("📊 解析サマリー")
        
        cost_jpy = (total_tokens / 1_000_000) * COST_PER_1M_TOKENS_USD * EXCHANGE_RATE_JPY
        pdf_cost_jpy = (pdf_tokens / 1_000_000) * COST_PER_1M_TOKENS_USD * EXCHANGE_RATE_JPY
        desc_cost_jpy = (desc_tokens / 1_000_000) * COST_PER_1M_TOKENS_USD * EXCHANGE_RATE_JPY
        
        col1, col2, col3, col4 = st.columns(4)

        with col1:
            st.markdown(f"""
            <div class="metric-card">
                <div class="metric-title">対象リスト件数</div>
                <div class="metric-value">{len(df_res)}件</div>
            </div>
            """, unsafe_allow_html=True)

        with col2:
            st.markdown(f"""
            <div class="metric-card">
                <div class="metric-title">フラグ検知</div>
                <div class="metric-value" style="color: #dc2626;">{df_res['要確認'].sum()}件</div>
            </div>
            """, unsafe_allow_html=True)

        with col3:
            st.markdown(f"""
            <div class="metric-card">
                <div class="metric-title">API概算費用（OpenAI API）</div>
                <div class="metric-value">約 {cost_jpy:.3f} 円</div>
                <details class="metric-details-expander">
                    <summary>内訳の詳細を見る</summary>
                    <div class="metric-details-content">
                        <b>【トークン使用内訳】</b><br>
                        📄 PDF読込: {pdf_tokens:,} tokens (約{pdf_cost_jpy:.4f}円)<br>
                        📊 CSV読込: {desc_tokens:,} tokens (約{desc_cost_jpy:.4f}円)<br>
                        ※読込専用モデルのため入力トークンのみ消費
                    </div>
                </details>
            </div>
            """, unsafe_allow_html=True)

        with col4:
            elapsed_time_str = format_time(st.session_state.get('match_elapsed_time', 0))
            st.markdown(f"""
            <div class="metric-card">
                <div class="metric-title">処理時間</div>
                <div class="metric-value">{elapsed_time_str}</div>
            </div>
            """, unsafe_allow_html=True)

        st.divider()
        
        st.subheader("🔍 結果の絞り込み")
        filter_col1, filter_col2 = st.columns(2)
        with filter_col1:
            search_query = st.text_input("全文検索 (ファイル名、商品名、説明文などで検索)", "")
        with filter_col2:
            filter_flag = st.selectbox("ステータス表示", ["すべて表示", "要確認のみ表示", "問題なし（要確認以外）"])
            
        filtered_df = df_res.copy()
        
        if search_query:
            mask = filtered_df.astype(str).apply(lambda x: x.str.contains(search_query, case=False, na=False)).any(axis=1)
            filtered_df = filtered_df[mask]
            
        if filter_flag == "要確認のみ表示":
            filtered_df = filtered_df[filtered_df['要確認'] == True]
        elif filter_flag == "問題なし（要確認以外）":
            filtered_df = filtered_df[filtered_df['要確認'] == False]

        items_per_page = 100
        total_pages = math.ceil(len(filtered_df) / items_per_page) if len(filtered_df) > 0 else 1
        
        def highlight_flagged_rows(row):
            return ['background-color: #FFE4E6; color: #111827;' if row['要確認'] else '' for _ in row]

        # --- 保存ボタンとキャプションのエリア ---
        top_bar_container = st.container()
        
        # 選択状態を監視
        selected_indices = []
        if "result_table" in st.session_state and st.session_state.result_table:
            selected_indices = st.session_state.result_table.get("selection", {}).get("rows", [])

        current_page = st.session_state.get("current_page_val", 1)
        if current_page > total_pages: current_page = 1
        
        start_idx = (current_page - 1) * items_per_page
        end_idx = start_idx + items_per_page
        display_df = filtered_df.iloc[start_idx:end_idx]

        with top_bar_container:
            styled_filtered_df = filtered_df.style.apply(highlight_flagged_rows, axis=1)
            output_excel = io.BytesIO()
            with pd.ExcelWriter(output_excel, engine='openpyxl') as writer:
                styled_filtered_df.to_excel(writer, index=False, sheet_name='解析レポート')
            
            csv_data = filtered_df.to_csv(index=False, encoding='utf-8-sig').encode('utf-8-sig')
            dl_filename_base = f"Report_{csv_name.split('.')[0]}"
            
            top_col1, top_col2, top_col3 = st.columns([6, 2, 2])
            with top_col1:
                st.markdown("<div style='padding-top: 15px;'></div>", unsafe_allow_html=True)
                disp_start = start_idx + 1 if len(filtered_df) > 0 else 0
                disp_end = min(end_idx, len(filtered_df))
                st.caption(f"現在の表示: {disp_start} 〜 {disp_end} 件 / 全{len(df_res)}件")
            with top_col2:
                st.download_button(label="Excel保存", data=output_excel.getvalue(), file_name=f"{dl_filename_base}.xlsx", width='stretch')
            with top_col3:
                st.download_button(label="CSV保存", data=csv_data, file_name=f"{dl_filename_base}.csv", mime="text/csv", width='stretch')

        # 案内テキストを配置
        st.markdown("<div style='margin-bottom: 10px;'><span style='color: #4b5563; font-size: 0.9rem;'>💡 <b>プレビュー:</b> 行をクリックすると右側にPDFが表示されます。</span></div>", unsafe_allow_html=True)

        # 横並びレイアウトの制御
        if selected_indices:
            col_table, col_preview = st.columns([1.2, 1])
        else:
            col_table = st.container()
            col_preview = None

        # --- 結果の表を描画 ---
        with col_table:
            # プレビューが出ている時だけ、表の開始位置を少し下げて高さを揃える
            if col_preview:
                st.markdown("<div style='margin-top: 15px;'></div>", unsafe_allow_html=True)
                
            styled_display_df = display_df.style.apply(highlight_flagged_rows, axis=1)
            
            selection_event = st.dataframe(
                styled_display_df, 
                width='stretch', 
                height=600, 
                hide_index=True,
                on_select="rerun",
                selection_mode="single-row",
                key="result_table"
            )

        # ページネーション（ st.number_input ）を表示
        st.markdown("<br>", unsafe_allow_html=True)
        page_col1, page_col2, page_col3 = st.columns([3, 2, 3])
        with page_col2:
            new_page_val = st.number_input("ページ", min_value=1, max_value=total_pages, value=current_page, key="current_page_val")

        # --- 右側のPDFプレビュー画面を描画 ---
        if col_preview:
            with col_preview:
                # プレビュー位置を上に調整
                st.markdown('<div class="custom-card" style="height: 100%; margin-top: 0px; padding: 0px;">', unsafe_allow_html=True)
                
                with st.container(height=600):
                    selected_idx = selected_indices[0]
                    if selected_idx < len(display_df):
                        target_row = display_df.iloc[selected_idx]
                        # 変更したカラム名で取得
                        pdf_name = target_row.get('対象ファイル', '')
                        pages_str = str(target_row.get('対象箇所', ''))
                        page_nums = [int(p.strip()) for p in pages_str.split(',') if p.strip().isdigit()]
                        
                        if "pdf_files" in st.session_state and pdf_name in st.session_state.pdf_files:
                            try:
                                file_bytes = st.session_state.pdf_files[pdf_name]
                                is_csv = st.session_state.target_is_csv_dict.get(pdf_name, False)
                                
                                if is_csv:
                                    # CSV用のプレビュー表示
                                    df_tgt_preview = pd.read_csv(io.BytesIO(file_bytes))
                                    for row_num in page_nums:
                                        if 1 <= row_num <= len(df_tgt_preview):
                                            st.markdown(f"**📄 {pdf_name} ( {row_num}行目 )**")
                                            st.dataframe(df_tgt_preview.iloc[[row_num - 1]], width='stretch')
                                            st.markdown("<hr style='margin: 15px 0;'>", unsafe_allow_html=True)
                                        else:
                                            st.warning(f"{row_num}行目は存在しません。")
                                else:
                                    # 従来のPDF用プレビュー表示
                                    doc = fitz.open(stream=file_bytes, filetype="pdf")
                                    
                                    for page_num in page_nums:
                                        if 1 <= page_num <= len(doc):
                                            page = doc[page_num - 1] 
                                            mat = fitz.Matrix(2.0, 2.0)
                                            pix = page.get_pixmap(matrix=mat)
                                            img_bytes = pix.tobytes("png")
                                            
                                            st.markdown(f"**📄 {pdf_name} ( {page_num}ページ )**")
                                            st.image(img_bytes, width='stretch')
                                            st.markdown("<hr style='margin: 15px 0;'>", unsafe_allow_html=True)
                                        else:
                                            st.warning(f"{page_num}ページ目は存在しません。")
                            except Exception as e:
                                st.error(f"プレビューの表示中にエラーが発生しました: {e}")
                        else:
                            st.warning("対象データが見つかりません。")
                st.markdown('</div>', unsafe_allow_html=True)

        st.markdown('</div>', unsafe_allow_html=True)

st.markdown("<br><br>", unsafe_allow_html=True)