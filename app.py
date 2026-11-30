import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import io
import re
import json
import time
import hmac
import hashlib
import secrets
import sqlite3
import requests
import unicodedata
from google import genai

# ================= CẤU HÌNH TRANG WEB APP =================
st.set_page_config(
    page_title="Phantom Cost Hunter - AI Unit Economics Audit",
    page_icon="🕵️‍♂️",
    layout="wide"
)

# Tinh chỉnh cỡ chữ Metric & tắt mũi tên ↑ mặc định của Streamlit
st.markdown(
    """
    <style>
    [data-testid="stMetricValue"] {
        font-size: 1.62rem !important;
    }
    [data-testid="stMetricDelta"] svg {
        display: none !important;
    }
    </style>
    """,
    unsafe_allow_html=True
)

# ================= HÀM ĐỌC CẤU HÌNH BÍ MẬT AN TOÀN (ST.SECRETS) =================
def get_secret(key: str, default=None):
    try:
        return st.secrets[key]
    except Exception:
        return default


def get_server_gemini_keys():
    """Lấy danh sách API Key tích hợp sẵn từ st.secrets (hỗ trợ 1 key hoặc pool nhiều key xoay vòng)."""
    keys = []
    raw_list = get_secret("GEMINI_API_KEYS", None)
    if isinstance(raw_list, (list, tuple)):
        keys.extend([str(k).strip() for k in raw_list if str(k).strip()])
    elif isinstance(raw_list, str) and raw_list.strip():
        keys.extend([k.strip() for k in raw_list.split(",") if k.strip()])

    single_key = get_secret("GEMINI_API_KEY", None)
    if isinstance(single_key, str) and single_key.strip() and single_key.strip() not in keys:
        keys.append(single_key.strip())
    return keys


# ================= HỆ THỐNG ĐĂNG NHẬP / ĐĂNG KÝ ONLINE (SUPABASE CLOUD + DỰ PHÒNG SQLITE) =================
def normalize_phone(phone_raw: str) -> str:
    p = re.sub(r"[\s\-\.\(\)]", "", str(phone_raw).strip())
    if p.startswith("+84"):
        p = "0" + p[3:]
    elif p.startswith("84") and len(p) == 11:
        p = "0" + p[2:]
    return p


def is_valid_vn_phone(phone: str) -> bool:
    return bool(re.fullmatch(r"0\d{9}", phone))


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, hex_dk = stored_hash.split("$", 1)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
        return hmac.compare_digest(dk.hex(), hex_dk)
    except Exception:
        return False


def get_supabase_config():
    url = get_secret("SUPABASE_URL", "")
    key = get_secret("SUPABASE_KEY", "")
    if url and key:
        return str(url).rstrip("/"), str(key).strip()
    return None, None


def init_local_sqlite():
    conn = sqlite3.connect("users_local.db")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            phone TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


def register_user_account(full_name: str, phone_raw: str, password: str):
    """Đăng ký tài khoản mới. Mỗi số điện thoại chỉ được đăng ký 1 lần duy nhất."""
    full_name = full_name.strip()
    phone = normalize_phone(phone_raw)

    if len(full_name) < 2:
        return False, "Vui lòng nhập Họ và tên hợp lệ (tối thiểu 2 ký tự)."
    if not is_valid_vn_phone(phone):
        return False, "Số điện thoại không hợp lệ! Vui lòng nhập đủ 10 chữ số bắt đầu bằng số 0 (VD: 0912345678)."
    if len(password) < 6:
        return False, "Mật khẩu cần có ít nhất 6 ký tự để đảm bảo an toàn."

    pwd_hash = hash_password(password)
    sb_url, sb_key = get_supabase_config()

    if sb_url and sb_key:
        headers = {
            "apikey": sb_key,
            "Authorization": f"Bearer {sb_key}",
            "Content-Type": "application/json",
            "Prefer": "return=minimal"
        }
        try:
            check_res = requests.get(
                f"{sb_url}/rest/v1/users",
                headers=headers,
                params={"phone": f"eq.{phone}", "select": "id"},
                timeout=10
            )
            if check_res.status_code == 200 and len(check_res.json()) > 0:
                return False, "Số điện thoại này đã được đăng ký! Vui lòng chuyển sang tab Đăng nhập hoặc dùng số khác."

            ins_res = requests.post(
                f"{sb_url}/rest/v1/users",
                headers=headers,
                json={"full_name": full_name, "phone": phone, "password_hash": pwd_hash},
                timeout=10
            )
            if ins_res.status_code in (200, 201, 204):
                return True, "Đăng ký tài khoản thành công trên hệ thống Cloud! Bạn có thể đăng nhập ngay trên mọi thiết bị."
            if ins_res.status_code == 409 or "duplicate" in ins_res.text.lower():
                return False, "Số điện thoại này đã được đăng ký! Vui lòng chuyển sang tab Đăng nhập."
            return False, f"Lỗi máy chủ Cloud Database ({ins_res.status_code}): {ins_res.text}"
        except Exception as e:
            return False, f"Không thể kết nối Cloud Database: {e}"

    init_local_sqlite()
    conn = sqlite3.connect("users_local.db")
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM users WHERE phone = ?", (phone,))
        if cur.fetchone():
            return False, "Số điện thoại này đã được đăng ký! Vui lòng chuyển sang tab Đăng nhập hoặc dùng số khác."
        cur.execute(
            "INSERT INTO users (full_name, phone, password_hash) VALUES (?, ?, ?)",
            (full_name, phone, pwd_hash)
        )
        conn.commit()
        return True, "Đăng ký tài khoản thành công! Bạn có thể chuyển sang tab Đăng nhập ngay."
    except sqlite3.IntegrityError:
        return False, "Số điện thoại này đã được đăng ký!"
    finally:
        conn.close()


def login_user_account(phone_raw: str, password: str):
    """Kiểm tra đăng nhập bằng Số điện thoại & Mật khẩu."""
    phone = normalize_phone(phone_raw)
    if not is_valid_vn_phone(phone):
        return False, "Số điện thoại không hợp lệ (cần 10 chữ số bắt đầu bằng 0)."
    if not password:
        return False, "Vui lòng nhập mật khẩu."

    sb_url, sb_key = get_supabase_config()

    if sb_url and sb_key:
        headers = {
            "apikey": sb_key,
            "Authorization": f"Bearer {sb_key}",
        }
        try:
            res = requests.get(
                f"{sb_url}/rest/v1/users",
                headers=headers,
                params={"phone": f"eq.{phone}", "select": "full_name,phone,password_hash"},
                timeout=10
            )
            if res.status_code != 200:
                return False, f"Lỗi kết nối Cloud Database ({res.status_code})."
            rows = res.json()
            if not rows:
                return False, "Số điện thoại này chưa được đăng ký tài khoản!"
            user = rows[0]
            if verify_password(password, user["password_hash"]):
                return True, {"full_name": user["full_name"], "phone": user["phone"]}
            return False, "Mật khẩu không chính xác! Vui lòng kiểm tra lại."
        except Exception as e:
            return False, f"Lỗi kết nối Cloud Database: {e}"

    init_local_sqlite()
    conn = sqlite3.connect("users_local.db")
    try:
        cur = conn.cursor()
        cur.execute("SELECT full_name, phone, password_hash FROM users WHERE phone = ?", (phone,))
        row = cur.fetchone()
        if not row:
            return False, "Số điện thoại này chưa được đăng ký tài khoản!"
        if verify_password(password, row[2]):
            return True, {"full_name": row[0], "phone": row[1]}
        return False, "Mật khẩu không chính xác! Vui lòng kiểm tra lại."
    finally:
        conn.close()


# ================= KHỞI TẠO SESSION STATE =================
default_states = {
    "current_user": None,
    "demo_mode": None,
    "last_uploaded_sig": None,
    "sku_overrides": {},
    "last_data_sig": None,
    "form_reset_ver": 0,
    "selected_sku_4a": None,
    "ai_cfo_report": None,
    "ai_cfo_report_source": None,
    "ai_chat_history": [],
    "ai_col_mapping": {},
    "ai_col_mapping_sig": None,
}
for k, v in default_states.items():
    if k not in st.session_state:
        st.session_state[k] = v


# ================= CỔNG ĐĂNG NHẬP / ĐĂNG KÝ =================
if st.session_state["current_user"] is None:
    st.markdown("<h1 style='text-align: center;'>🕵️‍♂️ PHANTOM COST HUNTER</h1>", unsafe_allow_html=True)
    st.markdown(
        "<p style='text-align: center; font-size: 1.05rem;'>Hệ thống Kiểm toán Kinh tế Đơn vị (Unit Economics) & Cố vấn AI CFO cho Nhà bán hàng TMĐT</p>",
        unsafe_allow_html=True
    )

    _, mid_col, _ = st.columns([1.0, 1.35, 1.0])
    with mid_col:

        sb_url_chk, sb_key_chk = get_supabase_config()
        if sb_url_chk and sb_key_chk:
            st.success("☁️ **Hệ thống Tài khoản Cloud Online đang hoạt động** (Đăng ký trên 1 máy — đăng nhập đồng bộ trên mọi thiết bị).")
        else:
            st.info("💻 **Đang chạy lưu tài khoản cục bộ (`users_local.db`).** Gắn `SUPABASE_URL` & `SUPABASE_KEY` (`service_role`) vào `.streamlit/secrets.toml` để đồng bộ Online bảo mật RLS.")

        auth_tab_login, auth_tab_reg = st.tabs(["🔐 Đăng nhập", "📝 Đăng ký tài khoản mới"])

        with auth_tab_login:
            with st.form("login_form"):
                login_phone = st.text_input("📱 Số điện thoại:", placeholder="VD: 0912345678")
                login_pwd = st.text_input("🔒 Mật khẩu:", type="password", placeholder="Nhập mật khẩu của bạn...")
                btn_login = st.form_submit_button("🚀 Đăng nhập vào Hệ thống", use_container_width=True)

            if btn_login:
                ok, result = login_user_account(login_phone, login_pwd)
                if ok:
                    st.session_state["current_user"] = result
                    st.rerun()
                else:
                    st.error(f"❌ {result}")

        with auth_tab_reg:
            with st.form("register_form"):
                reg_name = st.text_input("👤 Họ và tên:", placeholder="VD: Nguyễn Văn A")
                reg_phone = st.text_input("📱 Số điện thoại (Mỗi SĐT chỉ đăng ký 1 lần):", placeholder="VD: 0912345678")
                reg_pwd = st.text_input("🔒 Mật khẩu (tối thiểu 6 ký tự):", type="password", placeholder="Tạo mật khẩu...")
                reg_pwd2 = st.text_input("🔒 Nhập lại mật khẩu:", type="password", placeholder="Xác nhận lại mật khẩu...")
                btn_reg = st.form_submit_button("✅ Tạo tài khoản mới", use_container_width=True)

            if btn_reg:
                if reg_pwd != reg_pwd2:
                    st.error("❌ Mật khẩu nhập lại không khớp!")
                else:
                    ok, msg = register_user_account(reg_name, reg_phone, reg_pwd)
                    if ok:
                        st.success(f"🎉 {msg}")
                    else:
                        st.error(f"❌ {msg}")

        st.caption("🔒 Cam kết bảo mật: Mật khẩu mã hóa một chiều (PBKDF2-SHA256), khóa truy cập công khai bằng RLS trên máy chủ.")
    st.stop()


# ================= TIÊU ĐỀ CHÍNH SAU KHI VÀO HỆ THỐNG =================
current_user = st.session_state["current_user"]
st.title("🕵️‍♂️ PHANTOM COST HUNTER – HỆ THỐNG KIỂM TOÁN KINH TẾ ĐƠN VỊ & AI CFO")
st.markdown("**Giải phẫu 'Chi phí Ma', Phân tích Điểm hòa vốn ($d_{max}, Q_{BE}$), Định giá ngược ($P_{min}$) & Kiểm toán Nhanh Khuyến Mãi**")
st.caption("Dự án dự thi AI IN ECONOMICS 2026 - Khoa Kinh tế, Trường Đại học Công nghệ Kỹ thuật TP.HCM | Đội thi: CostTech AI")
st.divider()


# ================= HÀM GỌI GEMINI API TỐI ƯU (CACHE MODEL LIST 1 GIỜ + CHUYỂN KEY NGAY KHI 429) =================
class QuotaOrAuthKeyError(Exception):
    """Báo hiệu API Key hiện tại đã hết quota (429) hoặc không hợp lệ -> lập tức xoay sang Key tiếp theo."""


@st.cache_data(ttl=3600, show_spinner=False)
def discover_gemini_models_cached(key_fingerprint: str, _api_key: str):
    """
    Cache danh sách model khả dụng của từng API Key trong 3600 giây (1 giờ)
    để không phải gọi lại client.models.list() ở mỗi lượt tạo báo cáo / chat / map cột.
    """
    fallback_models = [
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-3-flash-preview",
        "gemini-3.1-flash-lite-preview",
        "gemini-3.1-pro-preview",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
    ]
    excluded_keywords = (
        "embedding", "imagen", "veo", "tts", "audio", "live",
        "aqa", "robotics", "computer-use", "deep-research", "vision"
    )

    final_model_list = []
    try:
        client = genai.Client(api_key=_api_key)
        available_from_api = []
        for m in client.models.list():
            m_name = getattr(m, "name", "")
            if m_name.startswith("models/"):
                m_name = m_name.replace("models/", "")

            m_lower = m_name.lower()
            if "gemini" not in m_lower:
                continue
            if any(bad in m_lower for bad in excluded_keywords):
                continue

            supported_actions = getattr(m, "supported_actions", None)
            if supported_actions and "generateContent" not in supported_actions:
                continue

            available_from_api.append(m_name)

        flash_first = [x for x in available_from_api if "flash" in x.lower() or "lite" in x.lower()]
        others = [x for x in available_from_api if x not in flash_first]

        flash_sorted = sorted(
            flash_first,
            key=lambda x: (
                0 if ("2.5" in x or "3." in x or "3-" in x) else 1,
                0 if "preview" not in x.lower() else 1,
                x
            )
        )
        final_model_list = flash_sorted + others
    except Exception:
        final_model_list = []

    for c in fallback_models:
        if c not in final_model_list:
            final_model_list.append(c)

    return final_model_list[:6]


def call_gemini_single_key(api_key: str, prompt: str, has_backup_keys: bool = False):
    clean_key = api_key.strip()
    key_fp = hashlib.sha256(clean_key.encode("utf-8")).hexdigest()[:16]
    model_list = discover_gemini_models_cached(key_fp, clean_key)
    client = genai.Client(api_key=clean_key)

    last_err = None
    quota_hits = 0
    for model_name in model_list:
        for attempt in range(2):
            try:
                res = client.models.generate_content(
                    model=model_name,
                    contents=prompt
                )
                if res and getattr(res, "text", None):
                    return res.text, model_name
            except Exception as e:
                err_str = str(e)
                last_err = f"[{model_name}] {err_str}"
                if "API_KEY_INVALID" in err_str or "401" in err_str:
                    raise QuotaOrAuthKeyError("API Key không hợp lệ.")
                # Nếu gặp lỗi 429 (hết quota) và có nhiều Key dự phòng -> nhảy ngay sang Key kế tiếp!
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str or "QUOTA" in err_str.upper():
                    quota_hits += 1
                    if has_backup_keys or quota_hits >= 2:
                        raise QuotaOrAuthKeyError(f"Hết hạn mức tạm thời (429) trên {model_name}.")
                    break
                if "503" in err_str or "UNAVAILABLE" in err_str:
                    time.sleep(0.8)
                    continue
                break

    raise RuntimeError(f"Không kết nối được model khả dụng ({last_err})")


def call_gemini_smart(api_keys, prompt: str):
    """Tự động xoay vòng qua danh sách nhiều API Key tích hợp sẵn (nếu Key 1 gặp 429 -> lập tức chuyển Key 2, Key 3)."""
    if isinstance(api_keys, str):
        key_list = [api_keys.strip()] if api_keys.strip() else []
    else:
        key_list = [str(k).strip() for k in api_keys if str(k).strip()]

    if not key_list:
        raise RuntimeError("Chưa có Gemini API Key được cấu hình.")

    last_err = None
    total_keys = len(key_list)
    for idx, key in enumerate(key_list):
        try:
            return call_gemini_single_key(key, prompt, has_backup_keys=(idx < total_keys - 1))
        except Exception as e:
            last_err = f"Key #{idx + 1}: {e}"
            continue

    raise RuntimeError(f"Tất cả các khóa AI hiện đang bận hoặc hết hạn mức tạm thời. Chi tiết: {last_err}")


# ================= BỘ CÔNG CỤ AUTO-ETL: TỰ LÀM SẠCH & TỰ GHÉP CỘT CHO MỌI FILE SÀN TMĐT =================
def normalize_text(text: str) -> str:
    s = str(text).strip().lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.replace("đ", "d")
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def clean_numeric_series(series: pd.Series, default: float = 0.0) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce").fillna(default)

    def _parse_val(x):
        if pd.isna(x):
            return np.nan
        s = str(x).strip()
        if s == "" or s.lower() in ["-", "—", "nan", "none", "null", "n/a"]:
            return np.nan
        s = re.sub(r"[₫đĐ%\s]|vnđ|vnd", "", s, flags=re.IGNORECASE)
        if re.fullmatch(r"-?\d{1,3}(\.\d{3})+", s):
            s = s.replace(".", "")
        elif re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", s):
            s = s.replace(",", "")
        elif "," in s and "." not in s:
            s = s.replace(",", ".")
        elif "." in s and "," in s and s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        try:
            return float(s)
        except ValueError:
            return np.nan

    return series.map(_parse_val).fillna(default)


def clean_percent_series(series: pd.Series, default: float = 0.0) -> pd.Series:
    """
    Chuẩn hóa cột tỷ lệ phần trăm về thang 0 - 100.
    Chỉ tự nhân 100 cho ô định dạng Percentage Excel dạng thập phân thực sự (< 1.0, không phải toàn số nguyên
    và không chứa ký tự '%'): VD 0.15 -> 15.0%, tuyệt đối không nhân nhầm 1% thành 100%.
    """
    is_numeric_col = pd.api.types.is_numeric_dtype(series)
    has_pct_symbol = (not is_numeric_col) and series.astype(str).str.contains("%", na=False).any()
    vals = clean_numeric_series(series, default=np.nan)
    pos = vals.dropna()
    pos = pos[pos > 0]
    if len(pos) > 0 and not has_pct_symbol:
        all_integers = bool(np.all(np.isclose(pos, np.round(pos))))
        if (pos.max() < 1.0) and (not all_integers):
            vals = vals * 100.0
    return vals.fillna(default)


def drop_summary_total_rows(df_in: pd.DataFrame):
    """
    Loại bỏ dòng 'Tổng cộng / Tổng hợp / Total' bằng 2 lớp kiểm chứng (Ngữ nghĩa + Toán học)
    để TUYỆT ĐỐI KHÔNG xóa nhầm sản phẩm thật (VD: 'SKU16 - Tổng hợp 10 mặt nạ' vẫn được giữ 100%).
    """
    if df_in is None or len(df_in) <= 1:
        return df_in, 0

    total_prefixes = (
        "tong cong", "tong hop", "tong so", "tong toan bo",
        "grand total", "sub total", "subtotal"
    )
    exact_totals = {"tong", "total", "cong", "sum", "tong cong", "tong hop"}

    first_col = df_in.columns[0]
    first_norm = df_in[first_col].fillna("").astype(str).map(normalize_text)

    numeric_check_cols = []
    for c in df_in.columns:
        nc = normalize_text(c)
        if any(k in nc for k in ["tong don", "so don", "thanh cong", "doanh thu", "gmv", "so luong"]):
            vals = clean_numeric_series(df_in[c], default=0.0)
            if vals.sum() > 0:
                numeric_check_cols.append(vals)

    keep_mask = pd.Series(True, index=df_in.index)
    edge_indices = {df_in.index[0], df_in.index[-1]}

    for idx in df_in.index:
        row_has_total_text = False
        for col in list(df_in.columns[:4]):
            s = normalize_text(df_in.at[idx, col]) if pd.notna(df_in.at[idx, col]) else ""
            if (s in exact_totals) or any(s.startswith(p) for p in total_prefixes):
                row_has_total_text = True
                break

        if not row_has_total_text:
            continue

        c0 = first_norm.loc[idx]
        col0_is_total_or_blank = (c0 == "") or (c0 in exact_totals) or any(c0.startswith(p) for p in total_prefixes)
        if col0_is_total_or_blank:
            keep_mask.loc[idx] = False
            continue

        if len(df_in) >= 3 and idx in edge_indices:
            math_is_sum = False
            for num_series in numeric_check_cols:
                row_val = num_series.loc[idx]
                others_sum = num_series.sum() - row_val
                if others_sum > 0 and (0.90 * others_sum <= row_val <= 1.10 * others_sum):
                    math_is_sum = True
                    break
            if math_is_sum:
                keep_mask.loc[idx] = False

    dropped = int((~keep_mask).sum())
    return df_in[keep_mask].reset_index(drop=True), dropped


def detect_standard_pair_sheets(sheet_names):
    log_sheet = None
    int_sheet = None
    for s in sheet_names:
        ns = normalize_text(s)
        if ("log" in ns or "don hang" in ns or "order" in ns) and ("tong hop" not in ns) and ("gia von" not in ns):
            if log_sheet is None:
                log_sheet = s
        if "gia von" in ns or "noi bo" in ns or "cogs" in ns or "internal" in ns:
            if int_sheet is None:
                int_sheet = s
    return log_sheet, int_sheet


FIELD_KEYWORDS = {
    "sku": [
        "ma sku", "seller sku", "sku reference", "sku phan loai", "sku",
        "ma san pham", "ma sp", "ma hang", "product id", "item id", "variation sku"
    ],
    "name": [
        "ten san pham", "product name", "ten hang", "item name", "ten sp",
        "san pham", "product", "item", "mo ta san pham"
    ],
    "status": [
        "trang thai don hang", "order status", "trang thai", "tinh trang don",
        "status", "order substatus", "tinh trang"
    ],
    "date": [
        "ngay dat hang", "order creation date", "created time", "ngay tao don",
        "order date", "ngay tao", "thoi gian dat", "ngay", "date"
    ],
    "qty": ["so luong", "quantity", "qty", "sl ban", "sl"],
    "price": [
        "gia niem yet", "gia goc", "original price", "sku original price",
        "gia ban goc", "p i", "don gia", "unit price", "gia ban", "price"
    ],
    "net_price": [
        "gia ban thuc thu", "deal price", "sku subtotal after discount",
        "gia sau giam", "gia uu dai", "gia thuc thu", "discounted price",
        "net price", "thanh tien", "tong tien hang", "doanh thu"
    ],
    "discount": ["ty le giam gia", "chiet khau", "giam gia", "discount", "d i", "khuyen mai"],
    "cogs": ["gia von hang ban", "gia von", "cogs", "c i", "gia nhap", "cost", "gia mua"],
    "ads": ["chi phi ads", "c ads", "ads", "quang cao", "marketing", "ad spend", "cpa"],
    "pack": ["chi phi dong goi", "c pack", "dong goi", "bao bi", "packaging", "vat tu"],
    "total_orders": ["tong don phat sinh", "tong don", "tong so don", "total orders"],
    "success_orders": ["so don thanh cong", "don thanh cong", "completed orders", "success orders", "da giao thanh cong"],
    "return_orders": ["so don hoan", "don hoan", "bom hang", "return orders", "failed orders", "hoan bom"],
    "return_rate": ["ty le hoan hang", "ty le hoan", "return rate", "r i"],
}


def auto_map_columns(columns):
    norm_cols = {col: normalize_text(col) for col in columns}
    candidates = []

    for field, keywords in FIELD_KEYWORDS.items():
        for col, n_col in norm_cols.items():
            best_score = 0
            for idx, kw in enumerate(keywords):
                if n_col == kw:
                    score = 100 - idx
                elif kw in n_col:
                    score = 60 - idx
                elif n_col in kw and len(n_col) >= 3:
                    score = 35 - idx
                else:
                    score = 0
                if score > best_score:
                    best_score = score
            if best_score > 0:
                candidates.append((best_score, field, col))

    candidates.sort(key=lambda x: x[0], reverse=True)
    mapping = {f: None for f in FIELD_KEYWORDS}
    used_cols = set()

    for score, field, col in candidates:
        if mapping[field] is None and col not in used_cols:
            mapping[field] = col
            used_cols.add(col)

    return mapping


def ai_map_columns_with_gemini(api_keys, df_preview: pd.DataFrame):
    cols = list(df_preview.columns)
    sample_rows = df_preview.head(3).astype(str).to_dict(orient="records")
    prompt = f"""
Bạn là chuyên gia ETL dữ liệu Thương mại điện tử Việt Nam (Shopee, TikTok Shop, Lazada).
Hãy ánh xạ (map) các cột của bảng dữ liệu người dùng tải lên về danh sách các trường chuẩn sau.
Danh sách cột thực tế trong file: {cols}
3 dòng dữ liệu mẫu: {sample_rows}

Hãy trả về DUY NHẤT một đối tượng JSON hợp lệ (không thêm giải thích bên ngoài) với đúng các key sau (giá trị là TÊN CỘT CHÍNH XÁC trong file, hoặc null nếu file không có cột đó):
{{
  "data_mode": "raw_orders hoặc sku_summary",
  "sku": "...",
  "name": "...",
  "status": "...",
  "date": "...",
  "qty": "...",
  "price": "...",
  "net_price": "...",
  "discount": "...",
  "cogs": "...",
  "ads": "...",
  "pack": "...",
  "total_orders": "...",
  "success_orders": "...",
  "return_orders": "...",
  "return_rate": "..."
}}
"""
    raw_text, model_used = call_gemini_smart(api_keys, prompt)
    cleaned = re.sub(r"^```(?:json)?|```$", "", raw_text.strip(), flags=re.MULTILINE).strip()
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not match:
        raise ValueError("AI không trả về định dạng JSON hợp lệ.")
    parsed = json.loads(match.group(0))

    valid_cols = set(cols)
    safe_map = {}
    for field in FIELD_KEYWORDS:
        val = parsed.get(field)
        safe_map[field] = val if val in valid_cols else None
    safe_mode = parsed.get("data_mode") if parsed.get("data_mode") in ["raw_orders", "sku_summary"] else None
    return safe_map, safe_mode, model_used


def classify_order_status(status_val) -> str:
    s = normalize_text(status_val)
    if any(k in s for k in ["bom", "that bai", "failed", "delivery failed", "khong thanh cong", "tu choi"]):
        return "Giao thất bại / Bom hàng"
    if any(k in s for k in ["hoan tien", "tra hang", "hoan hang", "return", "refund", "khieu nai"]):
        return "Trả hàng / Hoàn tiền"
    if any(k in s for k in ["da huy", "huy don", "cancel", "huy"]):
        return "Đã hủy trước khi giao"
    if any(k in s for k in ["dang giao", "cho lay", "cho xac nhan", "unpaid", "shipping", "to ship", "processing", "pending"]):
        return "Đang xử lý / Đang giao"
    if any(k in s for k in ["thanh cong", "hoan thanh", "da giao", "completed", "delivered", "success", "da nhan"]):
        return "Đã giao thành công"
    return "Đã giao thành công"


def build_standard_df_from_mapped(
    df_in: pd.DataFrame,
    col_map: dict,
    data_mode: str,
    default_cogs_pct: float,
    default_ads_vnd: float,
    default_pack_vnd: float
):
    work, dropped_totals = drop_summary_total_rows(df_in.copy())
    info = {
        "missing_costs": [],
        "cancelled_filtered": 0,
        "pending_filtered": 0,
        "dropped_totals": dropped_totals,
        "mode": data_mode,
    }

    sku_col = col_map.get("sku")
    name_col = col_map.get("name")

    if not sku_col and not name_col:
        return None, None, {"error": "Cần ghép ít nhất 1 trong 2 cột: **Mã SKU** hoặc **Tên Sản Phẩm** để hệ thống gom nhóm phân tích."}

    if sku_col and name_col:
        work["_sku"] = work[sku_col].astype(str).str.strip().replace("", np.nan)
        work["_name"] = work[name_col].astype(str).str.strip().replace("", np.nan)
        work["_sku"] = work["_sku"].fillna(work["_name"]).fillna("SKU_KHONG_TEN")
        work["_name"] = work["_name"].fillna(work["_sku"])
    elif sku_col:
        work["_sku"] = work[sku_col].astype(str).str.strip().replace("", "SKU_KHONG_TEN")
        work["_name"] = work["_sku"]
    else:
        work["_name"] = work[name_col].astype(str).str.strip().replace("", "Sản phẩm chưa đặt tên")
        unique_names = work["_name"].unique()
        name_to_sku = {nm: f"SKU{idx + 1:02d}" for idx, nm in enumerate(unique_names)}
        work["_sku"] = work["_name"].map(name_to_sku)

    has_price = col_map.get("price") is not None
    has_net = col_map.get("net_price") is not None
    has_disc = col_map.get("discount") is not None

    if not has_price and not has_net:
        return None, None, {"error": "File cần có ít nhất 1 cột về giá (**Giá Niêm Yết / Giá Gốc** hoặc **Giá Bán Thực Thu / Deal Price**)."}

    # Đọc trước cột Quantity để xử lý chính xác đơn giá khi Quantity > 1 ở file xuất thô từ sàn
    if data_mode == "raw_orders" and col_map.get("qty"):
        work["_qty"] = clean_numeric_series(work[col_map["qty"]], default=1.0).clip(lower=1.0).round().astype(int)
    else:
        work["_qty"] = 1

    if has_price:
        work["_price"] = clean_numeric_series(work[col_map["price"]], default=0.0)
    if has_net:
        raw_net = clean_numeric_series(work[col_map["net_price"]], default=0.0)
        # Xử lý trường hợp cột Thực thu / Subtotal là tổng tiền của nhiều sản phẩm (Quantity > 1)
        net_col_norm = normalize_text(col_map["net_price"])
        is_subtotal_col = any(k in net_col_norm for k in ["subtotal", "thanh tien", "tong tien", "doanh thu"])
        if data_mode == "raw_orders":
            if has_price:
                need_div_qty = (work["_qty"] > 1) & (is_subtotal_col | (raw_net > work["_price"] * 1.01))
                work["_net_price"] = np.where(need_div_qty, raw_net / work["_qty"], raw_net)
            else:
                work["_net_price"] = np.where((work["_qty"] > 1) & is_subtotal_col, raw_net / work["_qty"], raw_net)
        else:
            work["_net_price"] = raw_net

    if not has_price and has_net:
        work["_price"] = work["_net_price"]

    if has_disc:
        # Dùng clean_percent_series tự chuyển đổi 0.15 -> 15.0% khi đọc ô Percentage Excel
        work["_discount"] = clean_percent_series(work[col_map["discount"]], default=0.0).clip(0.0, 99.0)
    elif has_price and has_net:
        work["_discount"] = np.where(
            (work["_price"] > 0) & (work["_net_price"] > 0) & (work["_net_price"] <= work["_price"]),
            ((1.0 - (work["_net_price"] / work["_price"])) * 100.0),
            0.0
        )
        work["_discount"] = np.clip(work["_discount"], 0.0, 99.0)
    else:
        work["_discount"] = 0.0

    if col_map.get("cogs"):
        work["_cogs"] = clean_numeric_series(work[col_map["cogs"]], default=0.0)
    else:
        work["_cogs"] = (work["_price"] * (default_cogs_pct / 100.0)).round(-2)
        info["missing_costs"].append("Giá Vốn Hàng Bán C_i (VNĐ)")

    if col_map.get("ads"):
        work["_ads"] = clean_numeric_series(work[col_map["ads"]], default=0.0)
    else:
        work["_ads"] = float(default_ads_vnd)
        info["missing_costs"].append("Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)")

    if col_map.get("pack"):
        work["_pack"] = clean_numeric_series(work[col_map["pack"]], default=0.0)
    else:
        work["_pack"] = float(default_pack_vnd)
        info["missing_costs"].append("Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)")

    if data_mode == "raw_orders":
        if col_map.get("status"):
            work["_std_status"] = work[col_map["status"]].map(classify_order_status)
        else:
            work["_std_status"] = "Đã giao thành công"

        if col_map.get("date"):
            parsed_dates = pd.to_datetime(work[col_map["date"]], errors="coerce")
            work["_date"] = parsed_dates.dt.strftime("%Y-%m-%d").fillna(work[col_map["date"]].astype(str).str.slice(0, 10))
        else:
            work["_date"] = "Không rõ ngày"

        cancelled_mask = work["_std_status"] == "Đã hủy trước khi giao"
        pending_mask = work["_std_status"] == "Đang xử lý / Đang giao"
        info["cancelled_filtered"] = int(cancelled_mask.sum())
        info["pending_filtered"] = int(pending_mask.sum())

        valid_orders = work[~(cancelled_mask | pending_mask)].copy()
        if len(valid_orders) == 0:
            return None, None, {"error": "Tất cả các dòng trong file đều là đơn Đã hủy hoặc Đang giao, không có đơn hoàn thành/hoàn hàng để kiểm toán."}

        std_raw = pd.DataFrame({
            "Ngày Đặt Hàng": valid_orders["_date"],
            "Mã SKU": valid_orders["_sku"],
            "Tên Sản Phẩm": valid_orders["_name"],
            "Trạng Thái Đơn Hàng": valid_orders["_std_status"],
            "Số Lượng": valid_orders["_qty"],
            "Giá Niêm Yết P_i (VNĐ)": valid_orders["_price"],
            "Tỷ lệ Giảm giá d_i (%)": valid_orders["_discount"],
            "Giá Bán Thực Thu (VNĐ)": np.where(
                valid_orders["_std_status"] == "Đã giao thành công",
                valid_orders["_price"] * (1.0 - valid_orders["_discount"] / 100.0),
                0.0
            )
        })

        valid_orders["_is_success"] = valid_orders["_std_status"] == "Đã giao thành công"
        valid_orders["_success_qty"] = np.where(valid_orders["_is_success"], valid_orders["_qty"], 0)
        valid_orders["_return_qty"] = np.where(~valid_orders["_is_success"], valid_orders["_qty"], 0)

        grouped = valid_orders.groupby("_sku", as_index=False).agg(
            **{
                "Tên Sản Phẩm": ("_name", "first"),
                "Giá Niêm Yết P_i (VNĐ)": ("_price", "median"),
                "Tỷ lệ Giảm giá d_i (%)": ("_discount", "mean"),
                "Giá Vốn Hàng Bán C_i (VNĐ)": ("_cogs", "median"),
                "Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)": ("_ads", "mean"),
                "Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)": ("_pack", "mean"),
                "Tổng Đơn Phát Sinh (N)": ("_qty", "sum"),
                "Số Đơn Thành Công": ("_success_qty", "sum"),
                "Số Đơn Hoàn / Bom": ("_return_qty", "sum"),
            }
        ).rename(columns={"_sku": "Mã SKU"})

        grouped["Tỷ Lệ Hoàn Hàng R_i (%)"] = np.where(
            grouped["Tổng Đơn Phát Sinh (N)"] > 0,
            (grouped["Số Đơn Hoàn / Bom"] / grouped["Tổng Đơn Phát Sinh (N)"]) * 100.0,
            0.0
        )
        if "Giá Vốn Hàng Bán C_i (VNĐ)" in info["missing_costs"]:
            grouped["Giá Vốn Hàng Bán C_i (VNĐ)"] = (grouped["Giá Niêm Yết P_i (VNĐ)"] * (default_cogs_pct / 100.0)).round(-2)

        return grouped, std_raw, info

    else:
        has_succ = col_map.get("success_orders") is not None
        has_tot = col_map.get("total_orders") is not None
        has_ret = col_map.get("return_orders") is not None
        has_rr = col_map.get("return_rate") is not None
        has_qty = col_map.get("qty") is not None

        if has_succ:
            succ = clean_numeric_series(work[col_map["success_orders"]], default=0.0).round().astype(int)
        elif has_qty:
            succ = clean_numeric_series(work[col_map["qty"]], default=0.0).round().astype(int)
        elif has_tot and has_ret:
            tot_tmp = clean_numeric_series(work[col_map["total_orders"]], default=0.0).round().astype(int)
            ret_tmp = clean_numeric_series(work[col_map["return_orders"]], default=0.0).round().astype(int)
            succ = np.maximum(0, tot_tmp - ret_tmp)
        elif has_tot:
            succ = clean_numeric_series(work[col_map["total_orders"]], default=0.0).round().astype(int)
        else:
            return None, None, {
                "error": (
                    "Bảng/Sheet bạn chọn chỉ chứa thông tin danh mục hoặc giá vốn nội bộ, "
                    "**không có cột số lượng đơn hàng / sản lượng bán** (`Số Đơn Thành Công`, `Tổng Đơn`, `Quantity`...). "
                    "Vui lòng chọn đúng Sheet chứa đơn hàng bán ra để tính doanh thu!"
                )
            }

        if has_ret:
            ret = clean_numeric_series(work[col_map["return_orders"]], default=0.0).round().astype(int)
            tot = succ + ret
            rr = np.where(tot > 0, (ret / tot) * 100.0, 0.0)
        elif has_tot:
            tot = clean_numeric_series(work[col_map["total_orders"]], default=0.0).round().astype(int)
            tot = np.maximum(tot, succ)
            ret = tot - succ
            rr = np.where(tot > 0, (ret / tot) * 100.0, 0.0)
        elif has_rr:
            # Dùng clean_percent_series tự nhận diện Percentage Excel (0.12 -> 12.0%)
            rr = clean_percent_series(work[col_map["return_rate"]], default=0.0).clip(0.0, 99.0)
            tot = np.where(rr < 100.0, np.round(succ / (1.0 - rr / 100.0)), succ).astype(int)
            ret = np.maximum(0, tot - succ)
        else:
            ret = pd.Series(0, index=work.index, dtype=int)
            tot = succ.copy()
            rr = pd.Series(0.0, index=work.index, dtype=float)

        summary = pd.DataFrame({
            "Mã SKU": work["_sku"],
            "Tên Sản Phẩm": work["_name"],
            "Giá Niêm Yết P_i (VNĐ)": work["_price"],
            "Tỷ lệ Giảm giá d_i (%)": work["_discount"],
            "Giá Vốn Hàng Bán C_i (VNĐ)": work["_cogs"],
            "Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)": work["_ads"],
            "Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)": work["_pack"],
            "Tổng Đơn Phát Sinh (N)": tot,
            "Số Đơn Thành Công": succ,
            "Số Đơn Hoàn / Bom": ret,
            "Tỷ Lệ Hoàn Hàng R_i (%)": rr,
        })
        return summary, None, info


# ================= HÀM SINH DỮ LIỆU ĐỐI SOÁT MẪU (ĐA SHEET + FILE THÔ TỪ SÀN) =================
@st.cache_data
def generate_large_ecommerce_dataset():
    np.random.seed(2026)

    sku_catalog = [
        {"Mã SKU": "SKU01", "Tên Sản Phẩm": "Áo Thun Unisex Cotton 2 Chiều", "P_i": 185000, "d_i": 12.0, "C_i": 82000, "C_ads": 11000, "C_pack": 3500, "Success_Orders": 410, "Return_Orders": 35},
        {"Mã SKU": "SKU02", "Tên Sản Phẩm": "Áo Sơ Mi Oxford Trắng (Mồi câu)", "P_i": 150000, "d_i": 25.0, "C_i": 78000, "C_ads": 15000, "C_pack": 3500, "Success_Orders": 450, "Return_Orders": 89},
        {"Mã SKU": "SKU03", "Tên Sản Phẩm": "Quần Jeans Ống Suông Denim", "P_i": 340000, "d_i": 10.0, "C_i": 155000, "C_ads": 20000, "C_pack": 5000, "Success_Orders": 220, "Return_Orders": 18},
        {"Mã SKU": "SKU04", "Tên Sản Phẩm": "Áo Khoác Cardigan Len Hàn Quốc", "P_i": 260000, "d_i": 15.0, "C_i": 118000, "C_ads": 16000, "C_pack": 4500, "Success_Orders": 240, "Return_Orders": 28},
        {"Mã SKU": "SKU05", "Tên Sản Phẩm": "Chân Váy Tennis Xếp Ly Có Bảo Hộ", "P_i": 145000, "d_i": 10.0, "C_i": 62000, "C_ads": 8500, "C_pack": 3000, "Success_Orders": 310, "Return_Orders": 24},
        {"Mã SKU": "SKU06", "Tên Sản Phẩm": "Set Đồ Bộ Mặc Nhà Cotton (Flash Sale)", "P_i": 210000, "d_i": 30.0, "C_i": 108000, "C_ads": 18000, "C_pack": 4000, "Success_Orders": 380, "Return_Orders": 83},
        {"Mã SKU": "SKU07", "Tên Sản Phẩm": "Áo Blazer Nữ Công Sở 2 Lớp", "P_i": 420000, "d_i": 12.0, "C_i": 195000, "C_ads": 25000, "C_pack": 6000, "Success_Orders": 150, "Return_Orders": 14},
        {"Mã SKU": "SKU08", "Tên Sản Phẩm": "Quần Tây Nam Âu Phom Slimfit", "P_i": 290000, "d_i": 15.0, "C_i": 132000, "C_ads": 17000, "C_pack": 4500, "Success_Orders": 230, "Return_Orders": 22},
        {"Mã SKU": "SKU09", "Tên Sản Phẩm": "Áo Polo Nam Cá Sấu (Xả Kho)", "P_i": 135000, "d_i": 28.0, "C_i": 68000, "C_ads": 14000, "C_pack": 3000, "Success_Orders": 390, "Return_Orders": 76},
        {"Mã SKU": "SKU10", "Tên Sản Phẩm": "Áo Hoodie Nỉ Bông Form Rộng", "P_i": 280000, "d_i": 14.0, "C_i": 125000, "C_ads": 16000, "C_pack": 5000, "Success_Orders": 210, "Return_Orders": 20},
        {"Mã SKU": "SKU11", "Tên Sản Phẩm": "Túi Đeo Chéo Canvas Sinh Viên", "P_i": 120000, "d_i": 10.0, "C_i": 48000, "C_ads": 7000, "C_pack": 3000, "Success_Orders": 260, "Return_Orders": 15},
        {"Mã SKU": "SKU12", "Tên Sản Phẩm": "Quần Short Kaki Nam (Trợ Giá Sâu)", "P_i": 140000, "d_i": 26.0, "C_i": 72000, "C_ads": 13500, "C_pack": 3500, "Success_Orders": 250, "Return_Orders": 55},
        {"Mã SKU": "SKU13", "Tên Sản Phẩm": "Áo Croptop Nữ Tay Dài Ôm Body", "P_i": 130000, "d_i": 12.0, "C_i": 54000, "C_ads": 8000, "C_pack": 3000, "Success_Orders": 110, "Return_Orders": 9},
        {"Mã SKU": "SKU14", "Tên Sản Phẩm": "Set Tất Vớ Cổ Cao (Combo 5 Đôi)", "P_i": 95000, "d_i": 8.0, "C_i": 38000, "C_ads": 5000, "C_pack": 2500, "Success_Orders": 60, "Return_Orders": 4},
        {"Mã SKU": "SKU15", "Tên Sản Phẩm": "Đầm Nữ Dự Tiệc Thiết Kế (Hoàn Cao)", "P_i": 360000, "d_i": 25.0, "C_i": 185000, "C_ads": 28000, "C_pack": 5500, "Success_Orders": 90, "Return_Orders": 68}
    ]

    raw_orders = []
    order_counter = 100001
    dates = pd.date_range("2026-10-01", "2026-10-31", freq="D")

    for item in sku_catalog:
        for _ in range(item["Success_Orders"]):
            raw_orders.append({
                "Mã Vận Đơn": f"SPXVN2026{order_counter}",
                "Ngày Đặt Hàng": pd.Timestamp(np.random.choice(dates)).strftime("%Y-%m-%d"),
                "Mã SKU": item["Mã SKU"],
                "Tên Sản Phẩm": item["Tên Sản Phẩm"],
                "Trạng Thái Đơn Hàng": "Đã giao thành công",
                "Giá Niêm Yết P_i (VNĐ)": item["P_i"],
                "Tỷ lệ Giảm giá d_i (%)": item["d_i"],
                "Giá Bán Thực Thu (VNĐ)": item["P_i"] * (1 - item["d_i"] / 100.0)
            })
            order_counter += 1

        for _ in range(item["Return_Orders"]):
            status = np.random.choice(["Giao thất bại / Bom hàng", "Trả hàng / Hoàn tiền"], p=[0.65, 0.35])
            raw_orders.append({
                "Mã Vận Đơn": f"SPXVN2026{order_counter}",
                "Ngày Đặt Hàng": pd.Timestamp(np.random.choice(dates)).strftime("%Y-%m-%d"),
                "Mã SKU": item["Mã SKU"],
                "Tên Sản Phẩm": item["Tên Sản Phẩm"],
                "Trạng Thái Đơn Hàng": status,
                "Giá Niêm Yết P_i (VNĐ)": item["P_i"],
                "Tỷ lệ Giảm giá d_i (%)": item["d_i"],
                "Giá Bán Thực Thu (VNĐ)": 0
            })
            order_counter += 1

    df_raw_orders = pd.DataFrame(raw_orders).sample(frac=1.0, random_state=42).reset_index(drop=True)
    df_internal = pd.DataFrame(sku_catalog)[["Mã SKU", "Tên Sản Phẩm", "P_i", "d_i", "C_i", "C_ads", "C_pack"]].rename(columns={
        "P_i": "Giá Niêm Yết P_i (VNĐ)",
        "d_i": "Tỷ lệ Giảm giá d_i (%)",
        "C_i": "Giá Vốn Hàng Bán C_i (VNĐ)",
        "C_ads": "Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)",
        "C_pack": "Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"
    })
    return df_raw_orders, df_internal


@st.cache_data
def generate_second_ecommerce_dataset():
    np.random.seed(9999)
    sku_catalog_2 = [
        {"Mã SKU": "SKU01", "Tên Sản Phẩm": "Nước Tẩy Trang Micellar 400ml (Mồi câu)", "P_i": 165000, "d_i": 28.0, "C_i": 88000, "C_ads": 16000, "C_pack": 4500, "Success_Orders": 620, "Return_Orders": 95},
        {"Mã SKU": "SKU02", "Tên Sản Phẩm": "Sữa Rửa Mặt Dịu Nhẹ pH 5.5", "P_i": 195000, "d_i": 12.0, "C_i": 85000, "C_ads": 14000, "C_pack": 4000, "Success_Orders": 540, "Return_Orders": 30},
        {"Mã SKU": "SKU03", "Tên Sản Phẩm": "Serum Vitamin C Sáng Da Mờ Thâm", "P_i": 380000, "d_i": 15.0, "C_i": 160000, "C_ads": 28000, "C_pack": 5500, "Success_Orders": 390, "Return_Orders": 25},
        {"Mã SKU": "SKU04", "Tên Sản Phẩm": "Kem Chống Nắng Phổ Rộng SPF50+", "P_i": 310000, "d_i": 10.0, "C_i": 135000, "C_ads": 22000, "C_pack": 4500, "Success_Orders": 480, "Return_Orders": 28},
        {"Mã SKU": "SKU05", "Tên Sản Phẩm": "Combo 10 Mặt Nạ Cấp Ẩm HA (Flash Sale)", "P_i": 120000, "d_i": 30.0, "C_i": 62000, "C_ads": 12000, "C_pack": 3500, "Success_Orders": 710, "Return_Orders": 110},
        {"Mã SKU": "SKU06", "Tên Sản Phẩm": "Son Kem Lì Nhung Mịn Hàn Quốc", "P_i": 180000, "d_i": 25.0, "C_i": 92000, "C_ads": 17000, "C_pack": 3500, "Success_Orders": 430, "Return_Orders": 85},
        {"Mã SKU": "SKU07", "Tên Sản Phẩm": "Toner Hoa Cúc Cân Bằng Da 250ml", "P_i": 240000, "d_i": 12.0, "C_i": 105000, "C_ads": 15000, "C_pack": 4500, "Success_Orders": 310, "Return_Orders": 22},
        {"Mã SKU": "SKU08", "Tên Sản Phẩm": "Kem Dưỡng Ẩm Phục Hồi B5", "P_i": 350000, "d_i": 14.0, "C_i": 150000, "C_ads": 24000, "C_pack": 5000, "Success_Orders": 290, "Return_Orders": 19},
        {"Mã SKU": "SKU09", "Tên Sản Phẩm": "Tẩy Tế Bào Chết Toàn Thân Cà Phê", "P_i": 145000, "d_i": 10.0, "C_i": 64000, "C_ads": 9000, "C_pack": 4500, "Success_Orders": 340, "Return_Orders": 20},
        {"Mã SKU": "SKU10", "Tên Sản Phẩm": "Bông Tẩy Trang 222 Miếng (Trợ Giá Lỗ)", "P_i": 65000, "d_i": 25.0, "C_i": 34000, "C_ads": 7000, "C_pack": 3000, "Success_Orders": 520, "Return_Orders": 64},
        {"Mã SKU": "SKU11", "Tên Sản Phẩm": "Xịt Khoáng Cấp Ẩm Tức Thì 150ml", "P_i": 210000, "d_i": 10.0, "C_i": 95000, "C_ads": 13000, "C_pack": 4000, "Success_Orders": 220, "Return_Orders": 14},
        {"Mã SKU": "SKU12", "Tên Sản Phẩm": "Bộ Gội Xả Tinh Dầu Bưởi 500ml", "P_i": 280000, "d_i": 26.0, "C_i": 145000, "C_ads": 22000, "C_pack": 6500, "Success_Orders": 180, "Return_Orders": 58},
        {"Mã SKU": "SKU13", "Tên Sản Phẩm": "Sữa Tắm Trắng Da Hương Nước Hoa", "P_i": 220000, "d_i": 12.0, "C_i": 98000, "C_ads": 14000, "C_pack": 4500, "Success_Orders": 260, "Return_Orders": 18},
        {"Mã SKU": "SKU14", "Tên Sản Phẩm": "Kem Dưỡng Da Tay Mềm Mịn", "P_i": 85000, "d_i": 10.0, "C_i": 35000, "C_ads": 6000, "C_pack": 2500, "Success_Orders": 190, "Return_Orders": 12},
        {"Mã SKU": "SKU15", "Tên Sản Phẩm": "Tinh Chất Tràm Trà Giảm Mụn (Hoàn Cao)", "P_i": 290000, "d_i": 27.0, "C_i": 148000, "C_ads": 25000, "C_pack": 5000, "Success_Orders": 150, "Return_Orders": 72}
    ]

    raw_orders = []
    order_counter = 200001
    dates = pd.date_range("2026-10-01", "2026-10-31", freq="D")

    for item in sku_catalog_2:
        for _ in range(item["Success_Orders"]):
            raw_orders.append({
                "Mã Vận Đơn": f"TIKTOK2026{order_counter}",
                "Ngày Đặt Hàng": pd.Timestamp(np.random.choice(dates)).strftime("%Y-%m-%d"),
                "Mã SKU": item["Mã SKU"],
                "Tên Sản Phẩm": item["Tên Sản Phẩm"],
                "Trạng Thái Đơn Hàng": "Đã giao thành công",
                "Giá Niêm Yết P_i (VNĐ)": item["P_i"],
                "Tỷ lệ Giảm giá d_i (%)": item["d_i"],
                "Giá Bán Thực Thu (VNĐ)": item["P_i"] * (1 - item["d_i"] / 100.0)
            })
            order_counter += 1

        for _ in range(item["Return_Orders"]):
            status = np.random.choice(["Giao thất bại / Bom hàng", "Trả hàng / Hoàn tiền"], p=[0.65, 0.35])
            raw_orders.append({
                "Mã Vận Đơn": f"TIKTOK2026{order_counter}",
                "Ngày Đặt Hàng": pd.Timestamp(np.random.choice(dates)).strftime("%Y-%m-%d"),
                "Mã SKU": item["Mã SKU"],
                "Tên Sản Phẩm": item["Tên Sản Phẩm"],
                "Trạng Thái Đơn Hàng": status,
                "Giá Niêm Yết P_i (VNĐ)": item["P_i"],
                "Tỷ lệ Giảm giá d_i (%)": item["d_i"],
                "Giá Bán Thực Thu (VNĐ)": 0
            })
            order_counter += 1

    df_raw_orders = pd.DataFrame(raw_orders).sample(frac=1.0, random_state=42).reset_index(drop=True)
    df_internal = pd.DataFrame(sku_catalog_2)[["Mã SKU", "Tên Sản Phẩm", "P_i", "d_i", "C_i", "C_ads", "C_pack"]].rename(columns={
        "P_i": "Giá Niêm Yết P_i (VNĐ)",
        "d_i": "Tỷ lệ Giảm giá d_i (%)",
        "C_i": "Giá Vốn Hàng Bán C_i (VNĐ)",
        "C_ads": "Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)",
        "C_pack": "Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"
    })
    return df_raw_orders, df_internal


@st.cache_data
def generate_messy_platform_export_sample():
    np.random.seed(777)
    products = [
        ("SP-THUN-01", "Áo Thun Form Rộng Streetwear", 199000, 169000, 120, 12, 8),
        ("SP-SOMI-02", "Áo Sơ Mi Lụa Công Sở (Flash Sale)", 160000, 115000, 140, 32, 10),
        ("SP-JEAN-03", "Quần Jeans Ống Rộng Cạp Cao", 320000, 288000, 80, 6, 5),
        ("SP-POLO-04", "Áo Polo Thể Thao Khô Thoáng", 145000, 102000, 110, 26, 7),
        ("SP-VAY-05", "Đầm Maxi Đi Biển Thiết Kế", 350000, 265000, 55, 24, 6),
    ]
    dates = pd.date_range("2026-10-01", "2026-10-31", freq="D")
    rows = []
    oid = 500001
    for sku, name, orig_p, deal_p, n_ok, n_ret, n_cancel in products:
        for _ in range(n_ok):
            qty = int(np.random.choice([1, 2], p=[0.85, 0.15]))
            rows.append({
                "Order ID": f"2610{oid}",
                "Order Creation Date": pd.Timestamp(np.random.choice(dates)).strftime("%Y-%m-%d"),
                "Seller SKU": sku,
                "Product Name": name,
                "Order Status": "Hoàn thành",
                "Original Price": f"{orig_p:,.0f} đ".replace(",", "."),
                "SKU Subtotal After Discount": f"{deal_p * qty:,.0f} đ".replace(",", "."),
                "Quantity": qty,
            })
            oid += 1
        for _ in range(n_ret):
            st_lbl = np.random.choice(["Giao hàng thất bại", "Trả hàng/Hoàn tiền"], p=[0.6, 0.4])
            rows.append({
                "Order ID": f"2610{oid}",
                "Order Creation Date": pd.Timestamp(np.random.choice(dates)).strftime("%Y-%m-%d"),
                "Seller SKU": sku,
                "Product Name": name,
                "Order Status": st_lbl,
                "Original Price": f"{orig_p:,.0f} đ".replace(",", "."),
                "SKU Subtotal After Discount": f"{deal_p:,.0f} đ".replace(",", "."),
                "Quantity": 1,
            })
            oid += 1
        for _ in range(n_cancel):
            rows.append({
                "Order ID": f"2610{oid}",
                "Order Creation Date": pd.Timestamp(np.random.choice(dates)).strftime("%Y-%m-%d"),
                "Seller SKU": sku,
                "Product Name": name,
                "Order Status": "Đã hủy",
                "Original Price": f"{orig_p:,.0f} đ".replace(",", "."),
                "SKU Subtotal After Discount": f"{deal_p:,.0f} đ".replace(",", "."),
                "Quantity": 1,
            })
            oid += 1

    df_messy = pd.DataFrame(rows).sample(frac=1.0, random_state=77).reset_index(drop=True)
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df_messy.to_excel(writer, index=False, sheet_name="orders")
    return out.getvalue()


def process_raw_to_sku_summary(df_raw, df_internal):
    """Gom nhóm Sheet Log + ghép Bảng Giá Vốn Nội Bộ, hỗ trợ cộng đúng cột Số lượng (Quantity > 1) & Percentage Excel."""
    raw_clean, _ = drop_summary_total_rows(df_raw.copy())
    int_clean, _ = drop_summary_total_rows(df_internal.copy())

    raw_map = auto_map_columns(raw_clean.columns)
    int_map = auto_map_columns(int_clean.columns)

    raw_sku_col = raw_map.get("sku") or "Mã SKU"
    raw_status_col = raw_map.get("status") or "Trạng Thái Đơn Hàng"
    raw_qty_col = raw_map.get("qty")
    int_sku_col = int_map.get("sku") or "Mã SKU"

    raw_clean["_sku_key"] = raw_clean[raw_sku_col].astype(str).str.strip()
    int_clean["_sku_key"] = int_clean[int_sku_col].astype(str).str.strip()

    raw_clean["Trạng Thái Đơn Hàng"] = raw_clean[raw_status_col].map(classify_order_status)
    valid_raw = raw_clean[~raw_clean["Trạng Thái Đơn Hàng"].isin(["Đã hủy trước khi giao", "Đang xử lý / Đang giao"])].copy()

    if raw_qty_col and raw_qty_col in valid_raw.columns:
        valid_raw["_qty"] = clean_numeric_series(valid_raw[raw_qty_col], default=1.0).clip(lower=1.0).round().astype(int)
    else:
        valid_raw["_qty"] = 1

    valid_raw["_succ_qty"] = np.where(valid_raw["Trạng Thái Đơn Hàng"] == "Đã giao thành công", valid_raw["_qty"], 0)

    total_counts = valid_raw.groupby("_sku_key")["_qty"].sum().reset_index(name="Tổng Đơn Phát Sinh (N)")
    success_counts = valid_raw.groupby("_sku_key")["_succ_qty"].sum().reset_index(name="Số Đơn Thành Công")

    std_internal = pd.DataFrame({
        "_sku_key": int_clean["_sku_key"],
        "Mã SKU": int_clean["_sku_key"],
        "Tên Sản Phẩm": int_clean[int_map["name"]].astype(str).str.strip() if int_map.get("name") else int_clean["_sku_key"],
        "Giá Niêm Yết P_i (VNĐ)": clean_numeric_series(int_clean[int_map["price"]], 0.0) if int_map.get("price") else 0.0,
        "Tỷ lệ Giảm giá d_i (%)": clean_percent_series(int_clean[int_map["discount"]], 0.0) if int_map.get("discount") else 0.0,
        "Giá Vốn Hàng Bán C_i (VNĐ)": clean_numeric_series(int_clean[int_map["cogs"]], 0.0) if int_map.get("cogs") else 0.0,
        "Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)": clean_numeric_series(int_clean[int_map["ads"]], 0.0) if int_map.get("ads") else 0.0,
        "Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)": clean_numeric_series(int_clean[int_map["pack"]], 0.0) if int_map.get("pack") else 0.0,
    })

    merged = pd.merge(std_internal, total_counts, on="_sku_key", how="left")
    merged = pd.merge(merged, success_counts, on="_sku_key", how="left")
    merged = merged.drop(columns=["_sku_key"])

    merged["Tổng Đơn Phát Sinh (N)"] = merged["Tổng Đơn Phát Sinh (N)"].fillna(0).astype(int)
    merged["Số Đơn Thành Công"] = merged["Số Đơn Thành Công"].fillna(0).astype(int)
    merged["Số Đơn Hoàn / Bom"] = merged["Tổng Đơn Phát Sinh (N)"] - merged["Số Đơn Thành Công"]
    merged["Tỷ Lệ Hoàn Hàng R_i (%)"] = np.where(
        merged["Tổng Đơn Phát Sinh (N)"] > 0,
        (merged["Số Đơn Hoàn / Bom"] / merged["Tổng Đơn Phát Sinh (N)"]) * 100.0,
        0.0
    )
    return merged


@st.cache_data
def export_multi_sheet_excel(df_raw, df_internal, df_summary):
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df_summary.to_excel(writer, index=False, sheet_name="1_Tong_Hop_SKU")
        df_raw.to_excel(writer, index=False, sheet_name="2_Log_Don_Hang_Chi_Tiet")
        df_internal.to_excel(writer, index=False, sheet_name="3_Bang_Gia_Von_Noi_Bo")
    return output.getvalue()


def export_audit_report_excel(summary_rows: list, df_unit_econ: pd.DataFrame, df_action_plan: pd.DataFrame, ai_report_text: str):
    out = io.BytesIO()
    df_overview = pd.DataFrame(summary_rows)
    df_ai_notes = pd.DataFrame([
        {"Mục": "Báo Cáo Tư Vấn Chiến Lược AI CFO", "Nội Dung": ai_report_text or "Chưa kích hoạt báo cáo tạo sinh AI CFO trước khi xuất file."}
    ])
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        df_overview.to_excel(writer, index=False, sheet_name="1_Tong_Quan_Tai_Chinh")
        df_unit_econ.to_excel(writer, index=False, sheet_name="2_Giai_Phau_Unit_Economics")
        df_action_plan.to_excel(writer, index=False, sheet_name="3_Ke_Hoach_Hanh_Dong_SKU")
        df_ai_notes.to_excel(writer, index=False, sheet_name="4_Tu_Van_AI_CFO")
    return out.getvalue()


# ================= HÀM MÔ PHỎNG TÁI CẤU TRÚC TUẦN TỰ (KHỬ TRÙNG BƯỚC 2 & BƯỚC 3 CHẶT CHẼ) =================
def simulate_restructuring_plan(df_in, rate_san_thue, f_dichvu, f_hatang, fixed_cost_fc, target_return_pct=8.0):
    """
    Mô phỏng tuần tự 3 bước can thiệp (Telescoping Sum - tuyệt đối không tính trùng):
      - Bước 1: Tắt gói dịch vụ thừa F_dịch_vụ trên toàn gian hàng (giả định ceteris paribus - giữ nguyên sản lượng).
      - Bước 2: Với các SKU VẪN CÒN LỖ sau Bước 1, tính lại d_max mới:
          + Nếu d_max_1 > 0: Hạ chiết khấu d_i về đúng ngưỡng hòa vốn d_max_1 (giữ bán, π -> 0, giả định giữ nguyên sản lượng).
          + Nếu d_max_1 <= 0: Kể cả giảm 0% vẫn lỗ -> giả định DỪNG BÁN (sản lượng về 0 đơn, cắt sạch lỗ).
      - Bước 3: Kéo tỷ lệ hoàn hàng > 12% về 8.0% CHỈ áp dụng cho các SKU CÒN TIẾP TỤC BÁN (loại trừ các SKU đã dừng bán ở Bước 2!).
    """
    sim = df_in.copy()
    base_order_profit = sim["Tổng Lợi Nhuận Ròng SKU (VNĐ)"].sum()

    # --- BƯỚC 1: Tắt gói dịch vụ F_dịch_vụ ---
    new_rate_step1 = max(0.0, rate_san_thue - (f_dichvu / 100.0))
    new_platform_tax_1 = sim["Giá Bán Thực Thu (VNĐ)"] * new_rate_step1 + f_hatang
    other_costs = (
        sim["Giá Vốn Hàng Bán C_i (VNĐ)"]
        + sim["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"]
        + sim["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"]
        + sim["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
    )
    pi_after_step1 = sim["Giá Bán Thực Thu (VNĐ)"] - new_platform_tax_1 - other_costs
    total_profit_step1 = (pi_after_step1 * sim["Số Đơn Thành Công"]).sum()
    save_step1 = total_profit_step1 - base_order_profit

    # Tính lại d_max sau khi tắt gói dịch vụ để phân tách nhóm "Hạ chiết khấu về hòa vốn" vs "Dừng bán"
    tu_so_1 = other_costs + f_hatang
    mau_so_1 = sim["Giá Niêm Yết P_i (VNĐ)"] * (1.0 - new_rate_step1)
    d_max_after_step1 = np.where(mau_so_1 > 0, (1.0 - tu_so_1 / mau_so_1) * 100.0, -999.0)

    # --- BƯỚC 2: Xử lý các SKU VẪN CÒN LỖ sau Bước 1 ---
    still_losing_mask = pi_after_step1 < 0
    stopped_mask = still_losing_mask & (d_max_after_step1 <= 0)
    repriced_mask = still_losing_mask & (d_max_after_step1 > 0)

    pi_after_step2 = np.where(still_losing_mask, 0.0, pi_after_step1)
    effective_orders_step2 = np.where(stopped_mask, 0, sim["Số Đơn Thành Công"])
    total_profit_step2 = (pi_after_step2 * sim["Số Đơn Thành Công"]).sum()
    save_step2 = total_profit_step2 - total_profit_step1

    # --- BƯỚC 3: Kéo tỷ lệ hoàn > 12% về 8.0% CHỈ trên các mã CÒN BÁN (không tính cho mã đã dừng bán ở Bước 2) ---
    high_return_eligible_mask = (sim["Tỷ Lệ Hoàn Hàng R_i (%)"] > 12.0) & (~stopped_mask)
    target_r = target_return_pct / 100.0
    target_factor = target_r / (1.0 - target_r)

    new_return_alloc = np.where(
        high_return_eligible_mask,
        target_factor * sim["Tổn Thất 1 Đơn Hoàn L_hoàn,i (VNĐ)"],
        sim["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
    )
    return_saving_per_unit = np.where(
        high_return_eligible_mask,
        np.maximum(0.0, sim["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"] - new_return_alloc),
        0.0
    )
    pi_after_step3 = pi_after_step2 + return_saving_per_unit
    total_profit_step3 = (pi_after_step3 * effective_orders_step2).sum()
    save_step3 = total_profit_step3 - total_profit_step2

    return {
        "base_order_profit": base_order_profit,
        "save_step1": save_step1,
        "save_step2": save_step2,
        "save_step3": save_step3,
        "projected_order_profit": total_profit_step3,
        "projected_after_fc": total_profit_step3 - fixed_cost_fc,
        "still_losing_after_step1": sim[still_losing_mask].copy(),
        "stopped_skus": sim[stopped_mask].copy(),
        "repriced_skus": sim[repriced_mask].copy(),
        "high_return_eligible_df": sim[high_return_eligible_mask].copy(),
    }


# Khởi tạo các file dữ liệu mẫu
df_raw_default, df_internal_default = generate_large_ecommerce_dataset()
df_summary_default = process_raw_to_sku_summary(df_raw_default, df_internal_default)
excel_file_bytes = export_multi_sheet_excel(df_raw_default, df_internal_default, df_summary_default)

df_raw_2, df_internal_2 = generate_second_ecommerce_dataset()
df_summary_2 = process_raw_to_sku_summary(df_raw_2, df_internal_2)
excel_file_bytes_2 = export_multi_sheet_excel(df_raw_2, df_internal_2, df_summary_2)

messy_platform_bytes = generate_messy_platform_export_sample()

# ================= THANH BÊN (SIDEBAR): TÀI KHOẢN + THAM SỐ MÔ HÌNH + TÍCH HỢP SẴN API KEY =================
server_gemini_keys = get_server_gemini_keys()

with st.sidebar:
    st.success(f"👤 **{current_user['full_name']}**\n\n📱 SĐT: `{current_user['phone']}`")
    if st.button("🚪 Đăng xuất", use_container_width=True):
        for k in ["current_user", "demo_mode", "ai_cfo_report", "ai_cfo_report_source", "last_data_sig", "last_uploaded_sig", "selected_sku_4a"]:
            st.session_state[k] = None
        st.session_state["sku_overrides"] = {}
        st.session_state["ai_chat_history"] = []
        st.rerun()

    st.divider()
    st.header("⚙️ Tham số Mô hình Toán")
    platform = st.selectbox("Nền tảng Sàn TMĐT:", ["Shopee (Biểu phí 2026)", "TikTok Shop (Biểu phí 2026)"])

    if "Shopee" in platform:
        def_codinh, def_thanhtoan, def_dichvu, def_ship_hoan = 14.5, 6.0, 5.5, 25000
    else:
        def_codinh, def_thanhtoan, def_dichvu, def_ship_hoan = 12.0, 5.0, 4.5, 22000

    st.markdown("**1. Cấu phần Biến phí Sàn ($F_{sàn}$) & Thuế ($T$)**")
    f_codinh = st.slider("Phí cố định/Hoa hồng ngành hàng (%)", 1.0, 18.0, def_codinh, 0.5)
    f_thanhtoan = st.slider("Phí thanh toán/Giao dịch (%)", 1.0, 10.0, def_thanhtoan, 0.5)
    f_dichvu = st.slider("Phí gói dịch vụ Voucher/Freeship Xtra (%)", 0.0, 12.0, def_dichvu, 0.5)
    tax_t = st.number_input("Thuế TMĐT khấu trừ tại nguồn T (%)", min_value=0.0, max_value=50.0, value=1.5, step=0.5)
    f_hatang = st.number_input("Phí hạ tầng cố định F_hạ_tầng (VNĐ/đơn)", min_value=0, value=3000, step=500)

    f_san_total = f_codinh + f_thanhtoan + f_dichvu
    rate_san_thue = (f_san_total + tax_t) / 100.0
    st.caption(f"👉 Tổng $F_{{sàn}} = {f_san_total:.1f}\\%$ | Tổng $(F_{{sàn}} + T) = {f_san_total + tax_t:.1f}\\%$")

    st.markdown("**2. Tham số Mô hình Đơn hoàn**")
    f_ship_hoan = st.number_input("Phí ship chiều hoàn về F_ship_hoàn (VNĐ)", min_value=0, value=def_ship_hoan, step=2000)
    alpha_decay = st.slider("Hệ số khấu hao hàng hoàn α (%)", 0.0, 50.0, 10.0, 1.0)

    st.markdown("**3. Chi phí Cố định Gian hàng ($FC$)**")
    fixed_cost_fc = st.number_input("Định phí tháng FC: Kho bãi, Nhân sự (VNĐ)", min_value=0, value=15000000, step=1000000)

    st.divider()
    if server_gemini_keys:
        active_gemini_keys = server_gemini_keys
        st.success(f"🤖 **AI CFO đã tích hợp sẵn!**\n\nDùng ngay không cần nhập API Key (Đang kích hoạt xoay vòng `{len(server_gemini_keys)}` khóa bảo mật).")
    else:
        manual_key = st.text_input("🔑 Gemini API Key (Chỉ hiện khi Server chưa gắn secrets.toml):", type="password")
        active_gemini_keys = [manual_key.strip()] if manual_key.strip() else []
        if active_gemini_keys:
            st.caption("✅ Đã nhận API Key! Danh sách Model Gemini được cache tự động trong 1 giờ.")
        else:
            st.caption("💡 Gắn `GEMINI_API_KEYS` vào `.streamlit/secrets.toml` để tích hợp sẵn AI cho khách hàng.")

# ================= HƯỚNG DẪN SỬ DỤNG & QUY CHUẨN FILE DỮ LIỆU =================
with st.expander("📖 HƯỚNG DẪN SỬ DỤNG & QUY CHUẨN FILE TẢI LÊN (Dành cho Chủ Shop & Giám khảo)", expanded=False):
    g_col1, g_col2 = st.columns([1.15, 1.0])
    with g_col1:
        st.markdown("""
### 🚀 Quy trình 4 bước kiểm toán lợi nhuận thực
1. **Bước 1 – Chọn Sàn & Biểu phí (Thanh bên trái):** Chọn *Shopee* hoặc *TikTok Shop*, kiểm tra % phí sàn, phí ship hoàn và định phí kho bãi/nhân sự ($FC$).
2. **Bước 2 – Dùng thử 1-Click hoặc Tải File dữ liệu lên (`.xlsx` / `.csv`):** Bấm nút **⚡ Dùng thử ngay** để xem demo tức thì, hoặc tải trực tiếp **file xuất đơn hàng từ Shopee/TikTok Seller Center** lên.
3. **Bước 3 – Hệ thống tự động lọc & làm sạch dữ liệu:**
   * Tự động ghép cặp Sheet Log đơn hàng + Sheet Giá vốn nội bộ; tự nhận diện chuẩn định dạng phần trăm Excel (`0.15` $\rightarrow$ `15%`) và xử lý đúng đơn có `Quantity > 1`.
   * Tự động loại bỏ dòng `"Tổng cộng / Tổng hợp"` (2 lớp kiểm chứng chống xóa nhầm sản phẩm thật), lọc bỏ đơn **`Đã hủy`** / **`Đang giao`**, làm sạch tiền tệ dính chữ (`"185.000 đ"`).
   * Nếu file tải từ sàn **thiếu Giá vốn ($C_i$), Chi phí Ads, Đóng gói**, web **vẫn chạy phân tích ngay** bằng mức ước tính chuẩn và mở bảng cho bạn gõ sửa trực tiếp từng mã SKU!
4. **Bước 4 – Khai thác 4 Phân hệ & Xuất Báo Cáo Excel:** Xem *Giải phẫu Chi phí Ma & Lãi sau định phí FC* (Tab 1) $\rightarrow$ *Điểm hòa vốn & Định giá ngược* (Tab 2) $\rightarrow$ *Kiểm toán nhanh Flash Sale* (Tab 3) $\rightarrow$ *AI CFO & Tải Báo cáo Kiểm toán (.xlsx)* (Tab 4).
        """)
    with g_col2:
        st.markdown("""
### 📋 File của bạn cần có những cột gì?
| Nhóm cột | Tên cột gợi ý (Sàn Shopee / TikTok / Nội bộ) | Bắt buộc? |
| :--- | :--- | :---: |
| **Định danh sản phẩm** | `Mã SKU`, `Seller SKU`, `Tên Sản Phẩm`, `Product Name` | ✅ Có ít nhất 1 |
| **Giá bán / Giảm giá** | `Giá Niêm Yết`, `Original Price`, `Deal Price`, `SKU Subtotal After Discount`, `Giảm giá (%)` | ✅ Có ít nhất 1 |
| **Sản lượng / Trạng thái** | *File thô từ sàn:* `Order Status` + `Quantity`<br>*File tổng hợp:* `Số Đơn Thành Công`, `Số Đơn Hoàn` / `Tỷ Lệ Hoàn (%)` | ✅ Cần có để tính doanh thu |
| **Chi phí nội bộ** | `Giá Vốn (COGS)`, `Chi Phí Ads`, `Chi Phí Đóng Gói` | 🟢 Không bắt buộc *(thiếu sẽ tự ước tính & cho sửa trực tiếp)* |
        """)
        st.info("🧪 **Muốn test khả năng tự lọc file thô từ sàn (thiếu Giá vốn/Ads/Đóng gói, có `Quantity > 1` & đơn Hủy)?** Tải file test mẫu dưới đây:")
        st.download_button(
            label="📥 Tải File Xuất Thô Shopee (Thiếu Cột Nội Bộ & Quantity > 1)",
            data=messy_platform_bytes,
            file_name="Shopee_Raw_Export_Missing_COGS_Test.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )

# ================= THANH DÙNG THỬ NGAY 1-CLICK =================
st.markdown("#### ⚡ Trải nghiệm nhanh bằng 1 Click (Không cần tải file về máy):")
d_col1, d_col2, d_col3 = st.columns([1.2, 1.2, 0.8])
with d_col1:
    if st.button("⚡ Dùng thử ngay: Shop Thời trang (4.320 đơn - 15 SKU)", use_container_width=True):
        st.session_state["demo_mode"] = "fashion_4320"
        st.rerun()
with d_col2:
    if st.button("⚡ Dùng thử ngay: Shop Mỹ phẩm (6.302 đơn - 15 SKU)", use_container_width=True):
        st.session_state["demo_mode"] = "cosmetics_6302"
        st.rerun()
with d_col3:
    if st.session_state["demo_mode"] is not None:
        if st.button("❌ Thoát chế độ dùng thử", use_container_width=True):
            st.session_state["demo_mode"] = None
            st.rerun()

# ================= KHU VỰC TẢI 2 FILE EXCEL ĐA SHEET & UPLOAD =================
col_dl1, col_dl2, col_ul = st.columns([1.0, 1.0, 1.6])
with col_dl1:
    st.info("📦 **File Dữ liệu 1 (Ngành Thời trang - 4.320 đơn - 15 SKU):**")
    st.download_button(
        label="📥 Tải File Shopee_Full_Audit_4320_Orders.xlsx",
        data=excel_file_bytes,
        file_name="Shopee_Full_Audit_4320_Orders_2026.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

with col_dl2:
    st.info("📦 **File Dữ liệu 2 Mới (Ngành Mỹ phẩm - 6.302 đơn - 15 SKU):**")
    st.download_button(
        label="📥 Tải File TikTok_Cosmetics_Audit_New.xlsx",
        data=excel_file_bytes_2,
        file_name="TikTok_Cosmetics_Audit_New_2026.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

with col_ul:
    uploaded_file = st.file_uploader(
        "📂 Hoặc Tải lên MỌI File Đối soát / File Xuất từ Sàn (.xlsx / .csv) của shop bạn:",
        type=["xlsx", "csv"]
    )

new_up_sig = f"{uploaded_file.name}_{uploaded_file.size}" if uploaded_file is not None else None
if new_up_sig != st.session_state["last_uploaded_sig"]:
    if new_up_sig is not None:
        st.session_state["demo_mode"] = None
    st.session_state["last_uploaded_sig"] = new_up_sig

if st.session_state["demo_mode"] is not None:
    current_data_sig = f"demo_{st.session_state['demo_mode']}"
elif uploaded_file is not None:
    current_data_sig = f"file_{uploaded_file.name}_{uploaded_file.size}"
else:
    current_data_sig = None

if current_data_sig != st.session_state["last_data_sig"]:
    st.session_state["sku_overrides"] = {}
    st.session_state["selected_sku_4a"] = None
    st.session_state["form_reset_ver"] += 1
    st.session_state["ai_cfo_report"] = None
    st.session_state["ai_cfo_report_source"] = None
    st.session_state["ai_chat_history"] = []
    st.session_state["ai_col_mapping"] = {}
    st.session_state["ai_col_mapping_sig"] = None
    st.session_state["last_data_sig"] = current_data_sig

# ================= XỬ LÝ NẠP DỮ LIỆU =================
df = None
raw_df = None
etl_info = {}
active_dataset_label = ""

if st.session_state["demo_mode"] == "fashion_4320":
    df = df_summary_default.copy()
    raw_df = df_raw_default.copy()
    active_dataset_label = "Demo_ThoiTrang_4320_Don"
    st.success(f"⚡ **Đang chạy chế độ Dùng thử 1-Click: Shop Thời trang ({len(raw_df):,} đơn hàng - {len(df)} SKU)** | Biểu phí áp dụng: **{platform}**")
elif st.session_state["demo_mode"] == "cosmetics_6302":
    df = df_summary_2.copy()
    raw_df = df_raw_2.copy()
    active_dataset_label = "Demo_MyPham_6302_Don"
    st.success(f"⚡ **Đang chạy chế độ Dùng thử 1-Click: Shop Mỹ phẩm ({len(raw_df):,} đơn hàng - {len(df)} SKU)** | Biểu phí áp dụng: **{platform}**")
elif uploaded_file is not None:
    active_dataset_label = re.sub(r"[^a-zA-Z0-9_\-]", "_", uploaded_file.name.rsplit(".", 1)[0])
    try:
        is_standard_pair = False
        raw_input_df = None
        selected_sheet = None
        extra_sheet_choices = None

        if uploaded_file.name.lower().endswith(".xlsx"):
            xl = pd.ExcelFile(uploaded_file)
            log_sheet, int_sheet = detect_standard_pair_sheets(xl.sheet_names)
            if log_sheet and int_sheet:
                is_standard_pair = True
                raw_df = xl.parse(log_sheet)
                int_df = xl.parse(int_sheet)
                df = process_raw_to_sku_summary(raw_df, int_df)
                st.success(
                    f"✅ Đã tự động nhận diện & gộp dữ liệu từ **`{log_sheet}` ({len(raw_df):,} dòng đơn hàng)** "
                    f"cùng bảng giá vốn **`{int_sheet}`** thành **{len(df)} mã SKU** toàn gian hàng ({platform})!"
                )
            else:
                extra_sheet_choices = xl.sheet_names
                default_sheet_idx = 0
                for idx_s, s_name in enumerate(xl.sheet_names):
                    ns = normalize_text(s_name)
                    if "log" in ns or "order" in ns or "don hang" in ns or "tong hop" in ns:
                        default_sheet_idx = idx_s
                        break
                selected_sheet = xl.sheet_names[default_sheet_idx]
                raw_input_df = xl.parse(selected_sheet)
        else:
            try:
                raw_input_df = pd.read_csv(uploaded_file)
            except UnicodeDecodeError:
                uploaded_file.seek(0)
                raw_input_df = pd.read_csv(uploaded_file, encoding="latin1")

        if not is_standard_pair and raw_input_df is not None:
            raw_input_df = raw_input_df.dropna(how="all").reset_index(drop=True)
            if len(raw_input_df) == 0:
                st.error("❌ File tải lên không có dòng dữ liệu nào.")
            else:
                auto_map = auto_map_columns(raw_input_df.columns)
                if st.session_state["ai_col_mapping_sig"] == f"{current_data_sig}_{selected_sheet}" and st.session_state["ai_col_mapping"]:
                    active_map = st.session_state["ai_col_mapping"].copy()
                else:
                    active_map = auto_map.copy()

                guess_sku_col = active_map.get("sku") or active_map.get("name")
                is_likely_raw = False
                if active_map.get("status") is not None:
                    is_likely_raw = True
                elif guess_sku_col and active_map.get("success_orders") is None and len(raw_input_df) > raw_input_df[guess_sku_col].nunique() * 1.3:
                    is_likely_raw = True

                default_mode_idx = 0 if is_likely_raw else 1

                need_attention = (active_map.get("sku") is None and active_map.get("name") is None) or (
                    active_map.get("price") is None and active_map.get("net_price") is None
                )
                with st.expander("🛠️ BỘ LỌC & TỰ ĐỘNG GHÉP CỘT THÔNG MINH (AUTO-ETL) — Bấm để xem hoặc chỉnh lại cột", expanded=need_attention):
                    if extra_sheet_choices and len(extra_sheet_choices) > 1:
                        picked_sheet = st.selectbox(
                            "📑 Chọn Sheet nguồn (nếu file có nhiều Sheet):",
                            extra_sheet_choices,
                            index=extra_sheet_choices.index(selected_sheet),
                            key=f"pick_sheet_{current_data_sig}"
                        )
                        if picked_sheet != selected_sheet:
                            selected_sheet = picked_sheet
                            raw_input_df = xl.parse(selected_sheet).dropna(how="all").reset_index(drop=True)
                            active_map = auto_map_columns(raw_input_df.columns)

                    top_m1, top_m2 = st.columns([1.4, 1.0])
                    with top_m1:
                        mode_choice = st.radio(
                            "Loại dữ liệu hệ thống tự nhận diện:",
                            ["Nhật ký đơn hàng từ Sàn (nhiều dòng đơn/SKU)", "Bảng tổng hợp theo từng SKU (1 dòng/SKU)"],
                            index=default_mode_idx,
                            horizontal=True,
                            key=f"etl_mode_{current_data_sig}_{selected_sheet}"
                        )
                        data_mode = "raw_orders" if "Nhật ký" in mode_choice else "sku_summary"
                    with top_m2:
                        if st.button("🤖 Dùng Gemini AI tự nhận diện lại cột (Cho file cấu trúc lạ)", use_container_width=True):
                            if not active_gemini_keys:
                                st.warning("⚠️ Hệ thống chưa có Gemini API Key. Hãy cấu hình `GEMINI_API_KEYS` trong secrets.toml hoặc nhập ở Sidebar.")
                            else:
                                with st.spinner("🤖 Gemini AI đang đọc cấu trúc file của bạn..."):
                                    try:
                                        ai_map, ai_mode, m_used = ai_map_columns_with_gemini(active_gemini_keys, raw_input_df)
                                        st.session_state["ai_col_mapping"] = ai_map
                                        st.session_state["ai_col_mapping_sig"] = f"{current_data_sig}_{selected_sheet}"
                                        st.success(f"✅ Gemini (`{m_used}`) đã tự động ghép cột thành công!")
                                        st.rerun()
                                    except Exception as e:
                                        st.error(f"Lỗi AI nhận diện cột: {e}")

                    col_choices = ["(Không có trong file)"] + list(raw_input_df.columns)

                    def _pick_col(label, field_key, key_suffix):
                        cur = active_map.get(field_key)
                        idx = col_choices.index(cur) if cur in col_choices else 0
                        picked = st.selectbox(label, col_choices, index=idx, key=f"map_{field_key}_{current_data_sig}_{selected_sheet}_{key_suffix}")
                        return None if picked == "(Không có trong file)" else picked

                    ai_sig_tag = "ai" if st.session_state["ai_col_mapping_sig"] == f"{current_data_sig}_{selected_sheet}" else "auto"
                    mc1, mc2, mc3 = st.columns(3)
                    with mc1:
                        st.markdown("**Nhóm định danh & giá:**")
                        final_map = {}
                        final_map["sku"] = _pick_col("Mã SKU / Seller SKU", "sku", ai_sig_tag)
                        final_map["name"] = _pick_col("Tên Sản Phẩm / Product Name", "name", ai_sig_tag)
                        final_map["price"] = _pick_col("Giá Niêm Yết / Original Price", "price", ai_sig_tag)
                        final_map["net_price"] = _pick_col("Giá Thực Thu / Subtotal / Deal Price", "net_price", ai_sig_tag)
                        final_map["discount"] = _pick_col("Tỷ lệ Giảm giá (%)", "discount", ai_sig_tag)
                    with mc2:
                        st.markdown("**Nhóm đơn hàng & trạng thái:**")
                        if data_mode == "raw_orders":
                            final_map["status"] = _pick_col("Trạng Thái Đơn / Order Status", "status", ai_sig_tag)
                            final_map["date"] = _pick_col("Ngày Đặt Hàng / Creation Date", "date", ai_sig_tag)
                            final_map["qty"] = _pick_col("Số Lượng / Quantity", "qty", ai_sig_tag)
                        else:
                            final_map["success_orders"] = _pick_col("Số Đơn Thành Công", "success_orders", ai_sig_tag)
                            final_map["total_orders"] = _pick_col("Tổng Đơn Phát Sinh", "total_orders", ai_sig_tag)
                            final_map["return_orders"] = _pick_col("Số Đơn Hoàn / Bom", "return_orders", ai_sig_tag)
                            final_map["return_rate"] = _pick_col("Tỷ Lệ Hoàn Hàng (%)", "return_rate", ai_sig_tag)
                            final_map["qty"] = _pick_col("Số Lượng Bán (nếu thiếu cột Đơn)", "qty", ai_sig_tag)
                    with mc3:
                        st.markdown("**Nhóm chi phí nội bộ (thiếu vẫn chạy được):**")
                        final_map["cogs"] = _pick_col("Giá Vốn Hàng Bán C_i", "cogs", ai_sig_tag)
                        final_map["ads"] = _pick_col("Chi Phí Ads C_ads", "ads", ai_sig_tag)
                        final_map["pack"] = _pick_col("Chi Phí Đóng Gói C_pack", "pack", ai_sig_tag)

                missing_internal_preview = [
                    lbl for k_f, lbl in [("cogs", "Giá vốn"), ("ads", "Chi phí Ads"), ("pack", "Đóng gói")]
                    if final_map.get(k_f) is None
                ]
                default_cogs_pct, default_ads_vnd, default_pack_vnd = 45.0, 12000, 3500
                if missing_internal_preview:
                    st.warning(
                        f"📝 **File tải lên chưa có cột nội bộ ({', '.join(missing_internal_preview)}):** "
                        "Hệ thống đã tự ước tính tạm để dựng bảng phân tích ngay! Bạn có thể chỉnh tỷ lệ ước tính nhanh hoặc gõ lại giá vốn từng SKU ở khung bên dưới:"
                    )
                    est1, est2, est3 = st.columns(3)
                    with est1:
                        default_cogs_pct = st.slider("Ước tính Giá vốn (% theo Giá niêm yết):", 10.0, 80.0, 45.0, 1.0, key=f"est_cogs_{current_data_sig}")
                    with est2:
                        default_ads_vnd = st.number_input("Ước tính Chi phí Ads (VNĐ/đơn):", min_value=0, value=12000, step=1000, key=f"est_ads_{current_data_sig}")
                    with est3:
                        default_pack_vnd = st.number_input("Ước tính Chi phí Đóng gói (VNĐ/đơn):", min_value=0, value=3500, step=500, key=f"est_pack_{current_data_sig}")

                df_built, std_raw_built, etl_info = build_standard_df_from_mapped(
                    raw_input_df, final_map, data_mode, default_cogs_pct, default_ads_vnd, default_pack_vnd
                )

                if "error" in etl_info:
                    st.error(f"❌ {etl_info['error']} Hãy mở mục **🛠️ Bộ Lọc & Tự Động Ghép Cột** ở trên để kiểm tra lại cột/sheet.")
                else:
                    df = df_built
                    raw_df = std_raw_built

                    if etl_info.get("missing_costs"):
                        with st.expander("✏️ Bảng Bổ Sung / Chỉnh Sửa Nhanh Giá Vốn, Ads, Đóng Gói Cho Từng SKU (Chỉnh trực tiếp trên web)", expanded=False):
                            st.caption("Gõ đè số trực tiếp vào các ô bên dưới — toàn bộ 4 phân hệ & AI CFO sẽ tự động tính lại ngay lập tức!")
                            edit_cols = [
                                "Mã SKU", "Tên Sản Phẩm", "Giá Niêm Yết P_i (VNĐ)", "Tỷ lệ Giảm giá d_i (%)",
                                "Giá Vốn Hàng Bán C_i (VNĐ)", "Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)", "Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"
                            ]
                            edited_costs = st.data_editor(
                                df[edit_cols],
                                disabled=["Mã SKU", "Tên Sản Phẩm"],
                                use_container_width=True,
                                hide_index=True,
                                key=f"cost_editor_{current_data_sig}_{selected_sheet}_{default_cogs_pct}_{default_ads_vnd}_{default_pack_vnd}"
                            )
                            for c_upd in [
                                "Giá Niêm Yết P_i (VNĐ)", "Tỷ lệ Giảm giá d_i (%)",
                                "Giá Vốn Hàng Bán C_i (VNĐ)", "Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)", "Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"
                            ]:
                                df[c_upd] = pd.to_numeric(edited_costs[c_upd], errors="coerce").fillna(0.0)

                    notes = []
                    if etl_info.get("dropped_totals", 0) > 0:
                        notes.append(f"tự loại bỏ **{etl_info['dropped_totals']} dòng Tổng cộng** tránh cộng trùng x2")
                    if etl_info.get("cancelled_filtered", 0) > 0:
                        notes.append(f"lọc bỏ **{etl_info['cancelled_filtered']:,} đơn Đã hủy**")
                    if etl_info.get("pending_filtered", 0) > 0:
                        notes.append(f"lọc bỏ **{etl_info['pending_filtered']:,} đơn Đang giao**")
                    note_str = f" ({' | '.join(notes)})" if notes else ""

                    st.success(
                        f"✅ Auto-ETL đã tự động lọc & chuẩn hóa file `{uploaded_file.name}` thành **{len(df)} mã SKU** "
                        f"sẵn sàng kiểm toán ({platform}){note_str}!"
                    )

    except Exception as e:
        st.error(f"❌ Không thể đọc file tải lên. Chi tiết lỗi: `{e}`")
        df = None
        raw_df = None

# ================= GIAO DIỆN 4 PHÂN HỆ CỐT LÕI =================
tab1, tab2, tab3, tab4 = st.tabs([
    "📊 Phân hệ 1 & 2: Giải phẫu Đơn hàng & Dòng tiền",
    "🎯 Phân hệ 3: Điểm Hòa Vốn (Q_BE, d_max) & Định Giá Ngược (P_min)",
    "⚡ Phân hệ 4A: Kiểm toán Nhanh Khuyến Mãi (Chọn SKU / Nhập Thủ Công)",
    "🤖 Phân hệ 4B: Phác đồ Cố vấn AI CFO & Xuất Báo Cáo"
])

if df is None:
    with tab1:
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("💰 Tổng Doanh Thu Thực Thu (GMV)", "0 đ", "0 thành công / 0 đơn", delta_color="off")
        k2.metric("📦 Tổng Giá Vốn Hàng Bán (COGS)", "0 đ", "Lãi gộp: 0 đ (0.0%)", delta_color="off")
        k3.metric("👻 Tổng 'Chi Phí Ma' Bị Khấu Trừ", "0 đ", "Chiếm 0.0% GMV (0 đơn hoàn)", delta_color="off")
        k4.metric("📊 Lãi Ròng Đơn Hàng (∑Π_i - Trước FC)", "0 đ", "Biên đảm phí: 0.00%", delta_color="off")
        st.info("⏳ Dữ liệu hiện đang ở trạng thái 0. Hãy bấm nút **⚡ Dùng thử ngay** hoặc tải File Đối soát (.xlsx / .csv) lên ở phía trên để bắt đầu phân tích.")
    with tab2:
        st.info("⏳ Dữ liệu hiện đang ở trạng thái 0. Hãy bấm **⚡ Dùng thử ngay** hoặc tải File dữ liệu lên để phân tích Điểm Hòa Vốn & Định Giá Ngược.")
    with tab4:
        st.info("⏳ Dữ liệu hiện đang ở trạng thái 0. Hãy bấm **⚡ Dùng thử ngay** hoặc tải File dữ liệu lên để xuất Phác Đồ Cố Vấn AI CFO & Báo Cáo Excel.")
else:
    # ================= ĐỒNG BỘ ĐẦY ĐỦ 5 THÔNG SỐ ĐÃ LƯU TỪ PHÂN HỆ 4A VÀO BẢNG CHÍNH =================
    if st.session_state["sku_overrides"]:
        for override_sku, vals in st.session_state["sku_overrides"].items():
            mask = df["Mã SKU"] == override_sku
            if mask.any():
                df.loc[mask, "Giá Niêm Yết P_i (VNĐ)"] = vals["P_i"]
                df.loc[mask, "Tỷ lệ Giảm giá d_i (%)"] = vals["d_i"]
                df.loc[mask, "Giá Vốn Hàng Bán C_i (VNĐ)"] = vals["C_i"]
                if "C_ads" in vals:
                    df.loc[mask, "Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"] = vals["C_ads"]
                if "C_pack" in vals:
                    df.loc[mask, "Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"] = vals["C_pack"]
        st.info(
            f"🔄 **Đang áp dụng thông số tinh chỉnh từ Phân hệ 4A cho {len(st.session_state['sku_overrides'])} mã SKU:** "
            f"`{', '.join(st.session_state['sku_overrides'].keys())}`. Toàn bộ biểu đồ, Điểm hòa vốn và AI CFO đã được đồng bộ!"
        )

    # ================= THỰC THI MÔ HÌNH TOÁN KINH TẾ ĐƠN VỊ (KHỚP 100% FILE WORD) =================
    df["Giá Bán Thực Thu (VNĐ)"] = df["Giá Niêm Yết P_i (VNĐ)"] * (1.0 - df["Tỷ lệ Giảm giá d_i (%)"] / 100.0)
    df["Doanh Thu Thực Thu GMV (VNĐ)"] = df["Giá Bán Thực Thu (VNĐ)"] * df["Số Đơn Thành Công"]
    df["Phí Sàn & Thuế / Đơn (VNĐ)"] = df["Giá Bán Thực Thu (VNĐ)"] * rate_san_thue + f_hatang

    df["Tổn Thất 1 Đơn Hoàn L_hoàn,i (VNĐ)"] = (
        f_ship_hoan
        + f_hatang
        + df["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"]
        + (alpha_decay / 100.0) * df["Giá Vốn Hàng Bán C_i (VNĐ)"]
    )

    r_i = df["Tỷ Lệ Hoàn Hàng R_i (%)"] / 100.0
    if (r_i >= 1.0).any():
        st.warning("⚠️ Phát hiện có mã SKU bị hoàn 100% đơn (0 đơn thành công). Hệ thống giới hạn hệ số phân bổ để tránh lỗi chia cho 0.")
    r_i_safe = np.clip(r_i, 0.0, 0.9999)
    df["Hệ Số Phân Bổ R_i/(1-R_i)"] = np.where(r_i < 1.0, r_i_safe / (1.0 - r_i_safe), 0.0)
    df["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"] = df["Hệ Số Phân Bổ R_i/(1-R_i)"] * df["Tổn Thất 1 Đơn Hoàn L_hoàn,i (VNĐ)"]

    df["Tổng Chi Phí Ma / Đơn (VNĐ)"] = (
        df["Phí Sàn & Thuế / Đơn (VNĐ)"]
        + df["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"]
        + df["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"]
        + df["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
    )

    df["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"] = (
        df["Giá Bán Thực Thu (VNĐ)"]
        - df["Giá Vốn Hàng Bán C_i (VNĐ)"]
        - df["Tổng Chi Phí Ma / Đơn (VNĐ)"]
    )
    df["Tổng Lợi Nhuận Ròng SKU (VNĐ)"] = df["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"] * df["Số Đơn Thành Công"]

    tu_so_hoa_von = (
        df["Giá Vốn Hàng Bán C_i (VNĐ)"]
        + f_hatang
        + df["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"]
        + df["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"]
        + df["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
    )
    mau_so_hoa_von = df["Giá Niêm Yết P_i (VNĐ)"] * (1.0 - rate_san_thue)
    df["Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)"] = np.where(
        mau_so_hoa_von > 0,
        (1.0 - (tu_so_hoa_von / mau_so_hoa_von)) * 100.0,
        np.nan
    )

    df["Trạng Thái Cảnh Báo"] = np.where(
        df["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"] < 0,
        "🚨 BÁN CÀNG NHIỀU CÀNG LỖ (π_i < 0)",
        "✅ Kinh Doanh Có Lãi (π_i ≥ 0)"
    )

    # Tính trước toàn bộ chỉ số tổng hợp dùng chung (tách bạch Trước FC vs Sau FC theo chuẩn CVP)
    total_orders_all = int(df["Tổng Đơn Phát Sinh (N)"].sum())
    total_success = int(df["Số Đơn Thành Công"].sum())
    total_returns = int(df["Số Đơn Hoàn / Bom"].sum())

    total_gmv = df["Doanh Thu Thực Thu GMV (VNĐ)"].sum()
    total_cogs = (df["Giá Vốn Hàng Bán C_i (VNĐ)"] * df["Số Đơn Thành Công"]).sum()
    total_phantom = (df["Tổng Chi Phí Ma / Đơn (VNĐ)"] * df["Số Đơn Thành Công"]).sum()

    # ∑Π_i = Tổng Lãi Ròng Đơn Hàng / Số Dư Đảm Phí Ròng (Trước Định Phí FC)
    total_order_profit = df["Tổng Lợi Nhuận Ròng SKU (VNĐ)"].sum()
    # Lợi Nhuận Ròng Toàn Gian Hàng Sau Định Phí = ∑Π_i - FC
    net_profit_after_fc = total_order_profit - fixed_cost_fc

    cost_platform_tax = (df["Phí Sàn & Thuế / Đơn (VNĐ)"] * df["Số Đơn Thành Công"]).sum()
    cost_ads = (df["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"] * df["Số Đơn Thành Công"]).sum()
    cost_pack = (df["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"] * df["Số Đơn Thành Công"]).sum()
    cost_return_alloc = (df["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"] * df["Số Đơn Thành Công"]).sum()

    cogs_gmv_pct = (total_cogs / total_gmv * 100.0) if total_gmv > 0 else 0.0
    gross_profit = total_gmv - total_cogs
    phantom_gmv_pct = (total_phantom / total_gmv * 100.0) if total_gmv > 0 else 0.0
    order_margin_pct = (total_order_profit / total_gmv * 100.0) if total_gmv > 0 else 0.0
    after_fc_margin_pct = (net_profit_after_fc / total_gmv * 100.0) if total_gmv > 0 else 0.0

    # Tính trước Mô phỏng Tái cấu trúc tuần tự & Action Plan
    sim_res = simulate_restructuring_plan(df, rate_san_thue, f_dichvu, f_hatang, fixed_cost_fc, target_return_pct=8.0)
    save_step1 = sim_res["save_step1"]
    save_step2 = sim_res["save_step2"]
    save_step3 = sim_res["save_step3"]
    projected_order_profit = sim_res["projected_order_profit"]
    projected_after_fc = sim_res["projected_after_fc"]
    still_losing_df = sim_res["still_losing_after_step1"]
    stopped_df = sim_res["stopped_skus"]
    repriced_df = sim_res["repriced_skus"]
    high_return_eligible_df = sim_res["high_return_eligible_df"]
    losing_df_initial = df[df["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"] < 0]

    action_rows = []
    for _, r in df.iterrows():
        sku_code = r["Mã SKU"]
        sku_name = r["Tên Sản Phẩm"]
        p_cur = r["Giá Niêm Yết P_i (VNĐ)"]
        d_cur = r["Tỷ lệ Giảm giá d_i (%)"]
        d_max = r["Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)"]
        pi_unit = r["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"]
        ret_rate = r["Tỷ Lệ Hoàn Hàng R_i (%)"]
        ads_cost = r["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"]
        net_price = r["Giá Bán Thực Thu (VNĐ)"]

        target_m = 0.10
        deduct_all = rate_san_thue + target_m
        fixed_costs_sku = (
            r["Giá Vốn Hàng Bán C_i (VNĐ)"]
            + f_hatang
            + ads_cost
            + r["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"]
            + r["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
        )
        denom_pmin = (1.0 - d_cur / 100.0) * (1.0 - deduct_all)
        p_min_10pct = (fixed_costs_sku / denom_pmin) if denom_pmin > 0 else p_cur * 1.5

        reasons = []
        actions = []

        if pi_unit < 0:
            if pd.isna(d_max) or d_max <= 0:
                decision = "🔴 CẤP BÁO: TĂNG GIÁ GỐC HOẶC DỪNG BÁN"
                reasons.append(f"Giá niêm yết ({p_cur:,.0f}đ) quá thấp, kể cả giảm 0% vẫn lỗ (d_max = {d_max:.1f}%)")
                actions.append(f"1. Bắt buộc nâng Giá niêm yết từ {p_cur:,.0f}đ lên tối thiểu {p_min_10pct:,.0f}đ (hoặc Dừng bán)")
            else:
                decision = "🟠 CẮT LỖ: HẠ VOUCHER & SỬA GIÁ NGAY"
                reasons.append(f"Đang giảm giá {d_cur:.0f}% vượt quá trần hòa vốn (d_max = {d_max:.1f}%)")
                actions.append(f"1. Hạ ngay tỷ lệ giảm giá từ {d_cur:.0f}% xuống dưới {max(0.0, d_max - 2.0):.1f}%")

            if f_dichvu > 0:
                actions.append(f"2. Xem xét TẮT gói Voucher/Freeship Xtra ({f_dichvu:.1f}%)")

            if net_price > 0 and (ads_cost / net_price > 0.10):
                reasons.append(f"Chi phí Ads quá đắt ({ads_cost:,.0f}đ)")
                actions.append("3. TẮT QUẢNG CÁO hoặc tối ưu lại tệp Ads")

            if ret_rate > 12.0:
                reasons.append(f"Tỷ lệ bom/hoàn hàng quá cao ({ret_rate:.1f}%)")
                actions.append("4. Chuẩn hóa Bảng Size/mô tả & siết lọc đơn COD")
        else:
            margin_pct = (pi_unit / net_price * 100.0) if net_price > 0 else 0.0
            if margin_pct < 8.0:
                decision = "🟡 CẢNH BÁO: LÃI MỎNG - CẦN TỐI ƯU PHÍ"
                reasons.append(f"Biên ròng mỏng ({margin_pct:.1f}%)")
                actions.append(f"1. Không giảm giá quá {d_max:.1f}%; Bán combo để chia sẻ phí hạ tầng/đóng gói.")
            else:
                decision = "🟢 CHỦ LỰC: GIỮ NGUYÊN & ĐẨY MẠNH BÁN"
                reasons.append(f"Kinh tế đơn vị rất tốt: Lãi ròng +{pi_unit:,.0f}đ/đơn ({margin_pct:.1f}%)")
                actions.append("1. Giữ nguyên cấu hình; Dồn ngân sách Ads đẩy mạnh doanh số.")

        action_rows.append({
            "Mã SKU": sku_code,
            "Tên Sản Phẩm": sku_name,
            "Trạng Thái Hiện Tại": f"Lỗ {pi_unit:,.0f}đ/đơn" if pi_unit < 0 else f"Lãi +{pi_unit:,.0f}đ/đơn",
            "Quyết Định Cho Chủ Shop": decision,
            "Nguyên Nhân Gốc Rễ (AI Chẩn Đoán)": " | ".join(reasons),
            "Chỉ Lệnh Hành Động Cụ Thể": " ⚡ ".join(actions)
        })

    df_action_plan = pd.DataFrame(action_rows)

    display_cols = [
        "Mã SKU", "Tên Sản Phẩm", "Số Đơn Thành Công", "Số Đơn Hoàn / Bom", "Tỷ Lệ Hoàn Hàng R_i (%)",
        "Giá Niêm Yết P_i (VNĐ)", "Tỷ lệ Giảm giá d_i (%)", "Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)",
        "Giá Bán Thực Thu (VNĐ)", "Giá Vốn Hàng Bán C_i (VNĐ)", "Phí Sàn & Thuế / Đơn (VNĐ)",
        "Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)", "Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)",
        "Tổng Lợi Nhuận Ròng SKU (VNĐ)", "Trạng Thái Cảnh Báo"
    ]

    avg_cm_all = (total_order_profit / total_success) if total_success > 0 else 0.0
    q_be_summary = f"{fixed_cost_fc / avg_cm_all:,.0f} đơn/tháng" if avg_cm_all > 0 else "Chưa đạt hòa vốn (CM âm)"
    report_overview_rows = [
        {"Chỉ Tiêu Tài Chính": "Tài khoản xuất báo cáo", "Giá Trị": f"{current_user['full_name']} ({current_user['phone']})"},
        {"Chỉ Tiêu Tài Chính": "Biểu phí Sàn áp dụng", "Giá Trị": f"{platform} (F_sàn + T = {f_san_total + tax_t:.1f}%)"},
        {"Chỉ Tiêu Tài Chính": "Tổng Đơn Phát Sinh / Thành Công / Hoàn", "Giá Trị": f"{total_orders_all:,} / {total_success:,} / {total_returns:,}"},
        {"Chỉ Tiêu Tài Chính": "Tổng Doanh Thu Thực Thu (GMV)", "Giá Trị": f"{total_gmv:,.0f} VNĐ"},
        {"Chỉ Tiêu Tài Chính": "Tổng Giá Vốn Hàng Bán (COGS)", "Giá Trị": f"{total_cogs:,.0f} VNĐ ({cogs_gmv_pct:.1f}% GMV)"},
        {"Chỉ Tiêu Tài Chính": "Lãi Gộp (GMV - COGS)", "Giá Trị": f"{gross_profit:,.0f} VNĐ"},
        {"Chỉ Tiêu Tài Chính": "Tổng 'Chi Phí Ma' (Phí sàn + Ads + Đóng gói + Đơn hoàn)", "Giá Trị": f"-{total_phantom:,.0f} VNĐ ({phantom_gmv_pct:.1f}% GMV)"},
        {"Chỉ Tiêu Tài Chính": "Lãi Ròng Đơn Hàng / Số Dư Đảm Phí Ròng (∑Π_i - Trước FC)", "Giá Trị": f"{total_order_profit:,.0f} VNĐ (Biên đảm phí: {order_margin_pct:.2f}%)"},
        {"Chỉ Tiêu Tài Chính": "Chi Phí Cố Định Gian Hàng Hàng Tháng (FC)", "Giá Trị": f"-{fixed_cost_fc:,.0f} VNĐ"},
        {"Chỉ Tiêu Tài Chính": "LỢI NHUẬN RÒNG TOÀN GIAN HÀNG SAU ĐỊNH PHÍ (∑Π_i - FC)", "Giá Trị": f"{net_profit_after_fc:,.0f} VNĐ (Biên ròng sau FC: {after_fc_margin_pct:.2f}%)"},
        {"Chỉ Tiêu Tài Chính": "Điểm Hòa Vốn Gian Hàng (Q_BE)", "Giá Trị": q_be_summary},
        {"Chỉ Tiêu Tài Chính": "Dự phóng Bước 1 (Tắt phí dịch vụ sàn)", "Giá Trị": f"+{save_step1:,.0f} VNĐ"},
        {"Chỉ Tiêu Tài Chính": "Dự phóng Bước 2 (Cắt lỗ các SKU còn âm)", "Giá Trị": f"+{save_step2:,.0f} VNĐ"},
        {"Chỉ Tiêu Tài Chính": "Dự phóng Bước 3 (Kéo hoàn >12% về 8% trên SKU còn bán)", "Giá Trị": f"+{save_step3:,.0f} VNĐ"},
        {"Chỉ Tiêu Tài Chính": "LÃI RÒNG ĐƠN HÀNG DỰ PHÓNG (Trước FC)", "Giá Trị": f"{projected_order_profit:,.0f} VNĐ/tháng"},
        {"Chỉ Tiêu Tài Chính": "LỢI NHUẬN RÒNG DỰ PHÓNG SAU ĐỊNH PHÍ (Sau FC)", "Giá Trị": f"{projected_after_fc:,.0f} VNĐ/tháng"},
    ]

    # ================= TAB 1: PHÂN HỆ 1 & 2 =================
    with tab1:
        k1, k2, k3, k4 = st.columns(4)
        k1.metric(
            "💰 Tổng Doanh Thu Thực Thu (GMV)",
            f"{total_gmv:,.0f} đ",
            f"{total_success:,} thành công / {total_orders_all:,} đơn",
            delta_color="off"
        )
        k2.metric(
            "📦 Tổng Giá Vốn Hàng Bán (COGS)",
            f"{total_cogs:,.0f} đ",
            f"Lãi gộp: {gross_profit:,.0f} đ ({cogs_gmv_pct:.1f}%)",
            delta_color="off"
        )
        k3.metric(
            "👻 Tổng 'Chi Phí Ma' Bị Khấu Trừ",
            f"-{total_phantom:,.0f} đ",
            f"Chiếm {phantom_gmv_pct:.1f}% GMV ({total_returns:,} đơn hoàn)",
            delta_color="inverse"
        )
        k4.metric(
            "📊 Lãi Ròng Đơn Hàng (∑Π_i - Trước FC)",
            f"{total_order_profit:,.0f} đ",
            f"Biên đảm phí: {order_margin_pct:.2f}%",
            delta_color="normal" if total_order_profit >= 0 else "inverse"
        )

        # Hiển thị minh bạch Lợi Nhuận Ròng Sau Định Phí (∑Π_i - FC) khớp 100% với phân tích CVP ở Tab 2
        if net_profit_after_fc < 0:
            st.error(
                f"📉 **LỢI NHUẬN RÒNG TOÀN GIAN HÀNG SAU ĐỊNH PHÍ ($\\sum \\Pi_i - FC$): {net_profit_after_fc:,.0f} đ** "
                f"(= Lãi ròng đơn hàng `{total_order_profit:,.0f} đ` − Định phí tháng `FC = {fixed_cost_fc:,.0f} đ` | "
                f"Biên ròng thực sau FC: **{after_fc_margin_pct:.2f}%**)"
            )
        else:
            st.success(
                f"🏆 **LỢI NHUẬN RÒNG TOÀN GIAN HÀNG SAU ĐỊNH PHÍ ($\\sum \\Pi_i - FC$): +{net_profit_after_fc:,.0f} đ** "
                f"(= Lãi ròng đơn hàng `{total_order_profit:,.0f} đ` − Định phí tháng `FC = {fixed_cost_fc:,.0f} đ` | "
                f"Biên ròng thực sau FC: **{after_fc_margin_pct:.2f}%**)"
            )

        st.divider()
        col_w, col_b = st.columns([1.15, 1.0])

        with col_w:
            st.subheader("📉 Biểu đồ Thác nước (Waterfall): Giải phẫu 5 tầng 'Chi phí Ma'")
            wf_values = [
                total_gmv, -total_cogs, -cost_platform_tax,
                -cost_ads, -cost_pack, -cost_return_alloc, total_order_profit
            ]
            fig_wf = go.Figure(go.Waterfall(
                orientation="v",
                measure=["relative", "relative", "relative", "relative", "relative", "relative", "total"],
                x=[
                    "Doanh thu Thực thu", "Giá vốn (COGS)", "Phí Sàn + Thuế + Hạ tầng",
                    "Chi phí Ads", "Vật tư Đóng gói", "Lỗ chìm Đơn hoàn (hoàn_i)", "LÃI RÒNG ĐƠN HÀNG (∑Π_i)"
                ],
                y=wf_values,
                text=[f"{v / 1e6:,.1f}M" for v in wf_values],
                textposition="outside",
                connector={"line": {"color": "rgb(63, 63, 63)"}}
            ))
            fig_wf.update_layout(height=460, margin=dict(t=30, b=20))
            st.plotly_chart(fig_wf, use_container_width=True)

        with col_b:
            st.subheader("🚨 Biểu đồ Phân cực: Chỉ điểm các SKU 'Bán càng nhiều càng lỗ'")
            df_sorted = df.sort_values(by="Tổng Lợi Nhuận Ròng SKU (VNĐ)", ascending=True)
            fig_bar = px.bar(
                df_sorted,
                x="Tổng Lợi Nhuận Ròng SKU (VNĐ)",
                y="Tên Sản Phẩm",
                orientation="h",
                color="Trạng Thái Cảnh Báo",
                color_discrete_map={
                    "🚨 BÁN CÀNG NHIỀU CÀNG LỖ (π_i < 0)": "#EF553B",
                    "✅ Kinh Doanh Có Lãi (π_i ≥ 0)": "#00CC96"
                },
                text_auto=".3s"
            )
            fig_bar.update_layout(height=460, showlegend=True, margin=dict(t=30, b=20))
            st.plotly_chart(fig_bar, use_container_width=True)

        if raw_df is not None and {"Ngày Đặt Hàng", "Trạng Thái Đơn Hàng"}.issubset(raw_df.columns):
            st.divider()
            st.subheader("📅 Phân tích Nhật ký Đơn hàng: Xu hướng theo Ngày & Cơ cấu Nguyên nhân Hoàn")
            col_t1, col_t2 = st.columns([1.4, 1.0])

            raw_plot = raw_df.copy()
            raw_plot["Trạng Thái Chuẩn"] = raw_plot["Trạng Thái Đơn Hàng"].map(classify_order_status)
            raw_plot = raw_plot[~raw_plot["Trạng Thái Chuẩn"].isin(["Đã hủy trước khi giao", "Đang xử lý / Đang giao"])]

            # Cộng tổng cột Số Lượng (Quantity) nếu có để khớp 100% với tổng đơn/sản lượng trên Thẻ KPI
            raw_qty_col = auto_map_columns(raw_plot.columns).get("qty")
            if raw_qty_col and raw_qty_col in raw_plot.columns:
                raw_plot["_plot_qty"] = clean_numeric_series(raw_plot[raw_qty_col], default=1.0).clip(lower=1.0).round().astype(int)
            else:
                raw_plot["_plot_qty"] = 1

            with col_t1:
                daily = (
                    raw_plot.groupby(["Ngày Đặt Hàng", "Trạng Thái Chuẩn"], as_index=False)["_plot_qty"]
                    .sum()
                    .rename(columns={"_plot_qty": "Số Lượng"})
                )
                fig_daily = px.bar(
                    daily,
                    x="Ngày Đặt Hàng",
                    y="Số Lượng",
                    color="Trạng Thái Chuẩn",
                    barmode="stack",
                    color_discrete_map={
                        "Đã giao thành công": "#00CC96",
                        "Giao thất bại / Bom hàng": "#EF553B",
                        "Trả hàng / Hoàn tiền": "#FFA15A"
                    },
                    title="Biến động Thành công vs Bom hàng / Trả hàng theo ngày (theo Số lượng)"
                )
                fig_daily.update_layout(height=360, margin=dict(t=40, b=20))
                st.plotly_chart(fig_daily, use_container_width=True)

            with col_t2:
                return_only = raw_plot[raw_plot["Trạng Thái Chuẩn"] != "Đã giao thành công"]
                if len(return_only) > 0:
                    reason_counts = return_only.groupby("Trạng Thái Chuẩn", as_index=False)["_plot_qty"].sum()
                    reason_counts.columns = ["Nguyên Nhân", "Số Lượng"]
                    total_ret_qty = int(reason_counts["Số Lượng"].sum())
                    fig_pie = px.pie(
                        reason_counts,
                        names="Nguyên Nhân",
                        values="Số Lượng",
                        hole=0.45,
                        color="Nguyên Nhân",
                        color_discrete_map={
                            "Giao thất bại / Bom hàng": "#EF553B",
                            "Trả hàng / Hoàn tiền": "#FFA15A"
                        },
                        title=f"Cơ cấu {total_ret_qty:,} Đơn / SP Hoàn (Bom hàng vs Trả hàng)"
                    )
                    fig_pie.update_layout(height=360, margin=dict(t=40, b=20))
                    st.plotly_chart(fig_pie, use_container_width=True)

        st.subheader(f"📋 Bảng Giải phẫu Kinh tế Đơn vị (Unit Economics) trên {len(df)} Mã SKU")
        st.dataframe(
            df[display_cols].style.format({
                "Tỷ Lệ Hoàn Hàng R_i (%)": "{:.1f}%",
                "Giá Niêm Yết P_i (VNĐ)": "{:,.0f} đ",
                "Tỷ lệ Giảm giá d_i (%)": "{:.1f}%",
                "Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)": "{:.1f}%",
                "Giá Bán Thực Thu (VNĐ)": "{:,.0f} đ",
                "Giá Vốn Hàng Bán C_i (VNĐ)": "{:,.0f} đ",
                "Phí Sàn & Thuế / Đơn (VNĐ)": "{:,.0f} đ",
                "Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)": "{:,.0f} đ",
                "Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)": "{:,.0f} đ",
                "Tổng Lợi Nhuận Ròng SKU (VNĐ)": "{:,.0f} đ"
            }),
            use_container_width=True
        )

    # ================= TAB 2: PHÂN HỆ 3 =================
    with tab2:
        st.subheader("🎯 Phân tích Điểm Hòa Vốn ($Q_{BE}, d_{max, i}$) & Định Giá Ngược Trước Mega Sale ($P_{min, i}$)")

        col_be1, col_be2 = st.columns(2)
        with col_be1:
            st.markdown("#### 1. Điểm Hòa Vốn Toàn Gian Hàng ($Q_{BE} = \\frac{FC}{\\overline{CM}}$)")
            st.caption("Cho biết shop cần bán tối thiểu bao nhiêu đơn hàng thành công để tổng lãi ròng đơn hàng bù đắp đủ chi phí cố định (kho bãi, nhân sự) hàng tháng.")

            profitable_df = df[df["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"] > 0]
            prof_success_sum = profitable_df["Số Đơn Thành Công"].sum()
            avg_cm_profitable = (
                profitable_df["Tổng Lợi Nhuận Ròng SKU (VNĐ)"].sum() / prof_success_sum
                if prof_success_sum > 0 else 0.0
            )

            st.write(f"- Tổng Chi phí cố định định kỳ ($FC$): **{fixed_cost_fc:,.0f} VNĐ/tháng**")
            st.write(f"- Số dư đảm phí ròng bình quân hiện tại ($\\overline{{CM}}$): **{avg_cm_all:,.0f} VNĐ/đơn**")
            st.write(f"- Lợi nhuận ròng hiện tại sau khi trừ định phí ($\\sum \\Pi_i - FC$): **{net_profit_after_fc:,.0f} VNĐ/tháng**")

            if avg_cm_all <= 0:
                st.error(f"🚨 **Cảnh báo CVP:** Bình quân mỗi đơn bán ra đang LỖ **{avg_cm_all:,.0f} đ/đơn**! Gian hàng không thể hòa vốn định phí nếu chưa cắt các SKU lỗ ở Phân hệ 1.")
                if avg_cm_profitable > 0:
                    q_be_after_cut = fixed_cost_fc / avg_cm_profitable
                    st.info(
                        f"💡 **Giải pháp Hòa vốn từ AI:** Nếu cắt lỗ các mã âm vốn và chỉ giữ lại **{len(profitable_df)} mã có lãi**, "
                        f"lãi ròng bình quân sẽ tăng lên **+{avg_cm_profitable:,.0f} đ/đơn**. "
                        f"Khi đó bạn chỉ cần bán **{q_be_after_cut:,.0f} đơn/tháng** là đạt Điểm Hòa Vốn ($Q_{{BE}}$)!"
                    )
            else:
                q_be = fixed_cost_fc / avg_cm_all
                if total_success >= q_be:
                    st.success(f"✅ **Đã vượt Điểm Hòa Vốn ($Q_{{BE}}$ = {q_be:,.0f} đơn/tháng):** Hiện tại shop đạt **{total_success:,} đơn thành công**, dư **{total_success - q_be:,.0f} đơn** tạo lợi nhuận ròng sau định phí **+{net_profit_after_fc:,.0f} đ**.")
                else:
                    st.warning(f"⚠️ **Chưa đạt Điểm Hòa Vốn ($Q_{{BE}}$ = {q_be:,.0f} đơn/tháng):** Hiện tại mới đạt **{total_success:,} đơn thành công** (thiếu **{q_be - total_success:,.0f} đơn** nữa mới đủ bù định phí $FC = {fixed_cost_fc:,.0f}$đ).")

        with col_be2:
            st.markdown("#### 2. Mô phỏng Định Giá Ngược Đơn Vị ($P_{min, i}$)")
            selected_sku = st.selectbox("Chọn Mã SKU cần thiết lập giá Mega Sale (11/11 - 12/12):", df["Tên Sản Phẩm"])
            row = df[df["Tên Sản Phẩm"] == selected_sku].iloc[0]

            sim_d = st.slider(
                "Tỷ lệ giảm giá chiến dịch dự kiến d_i (%):",
                0.0, 90.0,
                float(min(90.0, max(0.0, row["Tỷ lệ Giảm giá d_i (%)"]))),
                1.0
            )
            sim_m_star = st.slider("Biên lợi nhuận ròng mục tiêu mong muốn m* (%):", 0.0, 35.0, 15.0, 1.0)

            total_deduct_ratio = rate_san_thue + (sim_m_star / 100.0)
            if total_deduct_ratio >= 1.0 or sim_d >= 100.0:
                st.error(
                    "🚨 **VI PHẠM ĐIỀU KIỆN BIÊN KINH TẾ:** Tổng $(F_{sàn} + T + m^*) \\ge 100\\%$ hoặc $d_i \\ge 100\\%$! "
                    "Mẫu số tiến về âm, bài toán không khả thi. Vui lòng hạ $m^*$ hoặc tắt gói dịch vụ sàn!"
                )
            else:
                tu_so_pmin = (
                    row["Giá Vốn Hàng Bán C_i (VNĐ)"]
                    + f_hatang
                    + row["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"]
                    + row["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"]
                    + row["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
                )
                mau_so_pmin = (1.0 - sim_d / 100.0) * (1.0 - total_deduct_ratio)
                p_min_val = tu_so_pmin / mau_so_pmin

                st.metric(
                    label=f"Giá Niêm Yết Tối Thiểu Bắt Buộc (P_min) cho {row['Mã SKU']}:",
                    value=f"{p_min_val:,.0f} VNĐ",
                    delta=f"Chênh lệch so với giá hiện tại: {p_min_val - row['Giá Niêm Yết P_i (VNĐ)']:+,.0f} VNĐ",
                    delta_color="off"
                )
                st.info(
                    f"📌 **Kết luận Toán Kinh tế:** Với giá niêm yết hiện tại ({row['Giá Niêm Yết P_i (VNĐ)']:,.0f}đ), "
                    f"ngưỡng chiết khấu hòa vốn tối đa ($d_{{max}}$) chỉ là **{row['Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)']:.1f}%**. "
                    f"Để giảm giá **{sim_d:.0f}%** mà vẫn đạt biên lãi ròng **{sim_m_star:.0f}%**, chủ shop bắt buộc phải nâng giá niêm yết lên **{p_min_val:,.0f} VNĐ**."
                )

    # ================= TAB 4: PHÂN HỆ 4B (AI CFO + CHAT ĐA LƯỢT + XUẤT BÁO CÁO EXCEL) =================
    with tab4:
        st.subheader("🤖 Phân hệ 4B: Đường ống Cố vấn Chiến lược Tự động (AI CFO) & Xuất Báo Cáo Kiểm Toán")

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Bước 1: Tắt phí dịch vụ sàn", f"+{save_step1:,.0f} đ", f"Giảm {f_dichvu:.1f}% biến phí", delta_color="off")
        s2.metric(
            "Bước 2: Cắt lỗ SKU còn âm",
            f"+{save_step2:,.0f} đ",
            f"{len(repriced_df)} hạ CK | {len(stopped_df)} dừng bán",
            delta_color="off"
        )
        s3.metric(
            "Bước 3: Kéo hoàn >12% về 8%",
            f"+{save_step3:,.0f} đ",
            f"{len(high_return_eligible_df)} mã còn bán (trừ mã dừng)",
            delta_color="off"
        )
        s4.metric(
            "🎯 Lãi Đơn Hàng Dự Phóng (Trước FC)",
            f"{projected_order_profit:,.0f} đ",
            f"Sau FC ({fixed_cost_fc/1e6:.0f}M): {projected_after_fc:+,.0f} đ",
            delta_color="normal" if projected_after_fc >= 0 else "inverse"
        )
        st.caption(
            "ℹ️ *Giả định mô phỏng bảo thủ (không tính trùng): Các mã có $d_{max} \\le 0$ sau Bước 1 được giả định **dừng bán (0 đơn)** nên KHÔNG cộng thêm tiết kiệm tỷ lệ hoàn ở Bước 3; "
            "các mã tiếp tục bán (hạ chiết khấu về hòa vốn hoặc có lãi) giả định giữ nguyên sản lượng đơn hàng (ceteris paribus).*"
        )

        act_c1, act_c2 = st.columns([1.2, 1.0])
        with act_c1:
            run_ai_btn = st.button("🚀 Kích Hoạt AI CFO Phân Tích Chuyên Sâu (Gemini AI)", use_container_width=True)
        with act_c2:
            audit_excel_bytes = export_audit_report_excel(
                report_overview_rows,
                df[display_cols],
                df_action_plan,
                st.session_state["ai_cfo_report"]
            )
            st.download_button(
                label="📥 Xuất Báo Cáo Kiểm Toán & Action Plan (.xlsx)",
                data=audit_excel_bytes,
                file_name=f"BaoCao_KiemToan_PhantomCost_{active_dataset_label or 'Shop'}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True
            )

        if run_ai_btn:
            high_ret_list = (
                ", ".join([f"{r['Mã SKU']} ({r['Tên Sản Phẩm']} - hoàn {r['Tỷ Lệ Hoàn Hàng R_i (%)']:.1f}%)" for _, r in high_return_eligible_df.iterrows()])
                if len(high_return_eligible_df) > 0 else "Không có mã còn bán vượt ngưỡng 12%"
            )
            stopped_list = (
                ", ".join([f"{r['Mã SKU']} ({r['Tên Sản Phẩm']})" for _, r in stopped_df.iterrows()])
                if len(stopped_df) > 0 else "Không có mã phải dừng bán"
            )
            repriced_list = (
                ", ".join([f"{r['Mã SKU']} ({r['Tên Sản Phẩm']})" for _, r in repriced_df.iterrows()])
                if len(repriced_df) > 0 else "Không có mã cần hạ chiết khấu"
            )
            fallback_report = (
                f"1. **Can thiệp 1 – Tắt gói dịch vụ thừa ($F_{{dịch\\,vụ}}$) ở cấp gian hàng:** "
                f"Tắt gói *Voucher/Freeship Xtra ({f_dichvu:.1f}%)* giúp giảm tổng phí sàn từ **{f_san_total:.1f}%** xuống **{f_san_total - f_dichvu:.1f}%**, "
                f"thu hồi ngay **+{save_step1:,.0f} VNĐ/tháng** *(giả định sản lượng giữ nguyên - ceteris paribus)*.\n"
                f"2. **Can thiệp 2 – Cắt lỗ {len(still_losing_df)} mã vẫn còn âm vốn sau Bước 1 (tổng ban đầu {len(losing_df_initial)}/{len(df)} mã):**\n"
                f"   - *Nhóm hạ chiết khấu về ngưỡng hòa vốn $d_{{max}}$ ({len(repriced_df)} mã):* {repriced_list}.\n"
                f"   - *Nhóm $d_{{max}} \\le 0$ giả định Dừng bán để cắt đứt lỗ ({len(stopped_df)} mã):* {stopped_list}.\n"
                f"   $\\Rightarrow$ Tổng thu hồi tại Bước 2: **+{save_step2:,.0f} VNĐ/tháng**.\n"
                f"3. **Can thiệp 3 – Tối ưu hóa Hệ số phân bổ đơn hoàn ($\\frac{{R_i}}{{1 - R_i}}$) trên các mã còn bán:** "
                f"Phát hiện **{len(high_return_eligible_df)} mã còn bán có tỷ lệ hoàn >12%** gồm: *{high_ret_list}* "
                f"(đã loại trừ các mã dừng bán ở Bước 2 để không tính trùng). Kéo tỷ lệ hoàn về mức chuẩn **8.0%** thu hồi thêm **+{save_step3:,.0f} VNĐ/tháng**.\n\n"
                f"🎯 **TỔNG KẾT HIỆU QUẢ TÁI CẤU TRÚC:** Đưa Lãi ròng đơn hàng từ **{total_order_profit:,.0f} VNĐ** lên **{projected_order_profit:,.0f} VNĐ/tháng** "
                f"— tương đương Lợi nhuận ròng **sau khi trừ định phí $FC$ ({fixed_cost_fc:,.0f}đ)** đảo chiều từ **{net_profit_after_fc:,.0f} VNĐ** sang **{projected_after_fc:+,.0f} VNĐ/tháng**!"
            )

            if active_gemini_keys:
                with st.spinner("🤖 Đang kết nối máy chủ Google Gemini AI để phân tích dữ liệu gian hàng của bạn..."):
                    try:
                        context_df = df if len(df) <= 30 else pd.concat([
                            df.nsmallest(15, "Tổng Lợi Nhuận Ròng SKU (VNĐ)"),
                            df.nlargest(15, "Tổng Lợi Nhuận Ròng SKU (VNĐ)")
                        ]).drop_duplicates(subset=["Mã SKU"])

                        full_sku_context = context_df[[
                            "Mã SKU", "Tên Sản Phẩm", "Số Đơn Thành Công", "Tỷ Lệ Hoàn Hàng R_i (%)",
                            "Giá Niêm Yết P_i (VNĐ)", "Tỷ lệ Giảm giá d_i (%)", "Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)",
                            "Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)", "Tổng Lợi Nhuận Ròng SKU (VNĐ)"
                        ]].to_dict(orient="records")

                        prompt = f"""
Bạn là Giám đốc Tài chính AI (AI CFO) của hệ thống Phantom Cost Hunter.
Dưới đây là dữ liệu kiểm toán thực tế của gian hàng ({platform}, tổng {len(df)} mã SKU):
- Tổng GMV: {total_gmv:,.0f} VNĐ | Tổng Chi phí Ma: {total_phantom:,.0f} VNĐ.
- Lãi ròng đơn hàng (Trước định phí FC): {total_order_profit:,.0f} VNĐ | Định phí tháng FC: {fixed_cost_fc:,.0f} VNĐ | Lợi nhuận ròng thực tế SAU ĐỊNH PHÍ: {net_profit_after_fc:,.0f} VNĐ.
- Kết quả mô phỏng tái cấu trúc tuần tự 3 bước (đã khử tính trùng chặt chẽ):
  + Bước 1 (Tắt gói dịch vụ {f_dichvu:.1f}%): +{save_step1:,.0f} VNĐ
  + Bước 2 (Cắt lỗ {len(repriced_df)} mã hạ chiết khấu + {len(stopped_df)} mã dừng bán do d_max <= 0): +{save_step2:,.0f} VNĐ
  + Bước 3 (Giảm hoàn >12% về 8% trên {len(high_return_eligible_df)} mã còn bán): +{save_step3:,.0f} VNĐ
  => Lãi ròng đơn hàng dự phóng: {projected_order_profit:,.0f} VNĐ | Lợi nhuận ròng dự phóng SAU ĐỊNH PHÍ FC: {projected_after_fc:,.0f} VNĐ/tháng.
- Bảng chi tiết các mã SKU trọng tâm: {full_sku_context}

Hãy viết một Báo cáo Tư vấn Chiến lược bằng tiếng Việt sắc sảo, chuyên nghiệp, trích dẫn đúng số liệu từng mã SKU:
1. Điểm mặt chỉ tên chính xác các mã SKU đang làm chảy máu dòng tiền nặng nhất và phân tích nguyên nhân gốc rễ.
2. Chỉ định rõ các mã SKU "Ngôi sao" đang gánh lãi cho toàn shop và chiến lược dồn vốn/ngân sách Ads.
3. Đề xuất kế hoạch hành động 3 bước cụ thể trong tuần tới bám sát con số dự phóng sau định phí ({projected_after_fc:,.0f} VNĐ/tháng) và lưu ý rủi ro thực thi (tác động lên lượng đơn khi tắt gói dịch vụ hoặc tăng giá).
"""
                        ai_text, used_model = call_gemini_smart(active_gemini_keys, prompt)
                        st.session_state["ai_cfo_report"] = ai_text
                        st.session_state["ai_cfo_report_source"] = f"✨ BÁO CÁO PHÂN TÍCH ĐỘC BẢN TỪ GOOGLE GEMINI (Model: `{used_model}`)"
                        st.rerun()
                    except Exception as e:
                        st.warning(f"⚠️ Không thể kết nối Gemini API ({e}). Đang hiển thị báo cáo từ Hệ chuyên gia Toán học nội bộ:")
                        st.session_state["ai_cfo_report"] = fallback_report
                        st.session_state["ai_cfo_report_source"] = "📐 PHÁC ĐỒ TỪ HỆ CHUYÊN GIA TOÁN HỌC NỘI BỘ (Chế độ dự phòng)"
            else:
                st.session_state["ai_cfo_report"] = fallback_report
                st.session_state["ai_cfo_report_source"] = "💡 PHÁC ĐỒ TỪ HỆ CHUYÊN GIA TOÁN HỌC NỘI BỘ (Cấu hình GEMINI_API_KEYS trong secrets.toml để bật AI tạo sinh)"

        if st.session_state["ai_cfo_report"]:
            st.success(st.session_state["ai_cfo_report_source"])
            st.markdown(st.session_state["ai_cfo_report"])

        st.divider()
        st.subheader("💬 Hỏi - Đáp Đa Lượt Cùng Cố Vấn AI CFO (Có Trí Nhớ Hội Thoại)")

        for msg in st.session_state["ai_chat_history"]:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])

        with st.form("ai_cfo_chat_form", clear_on_submit=True):
            user_question = st.text_input(
                "Nhập câu hỏi cho AI CFO (VD: 'Tôi chỉ có 20 triệu vốn tuần tới thì nên nhập thêm mã nào và bỏ mã nào?'):",
                placeholder="Trong các mã đang lỗ, có mã nào cứu được bằng cách tăng giá không hay phải bỏ hết?"
            )
            c_sub1, c_sub2 = st.columns([3, 1])
            with c_sub1:
                submitted_q = st.form_submit_button("🤖 Gửi Câu Hỏi Cho AI CFO", use_container_width=True)
            with c_sub2:
                clear_chat = st.form_submit_button("🗑️ Xóa Lịch Sử Chat", use_container_width=True)

        if clear_chat:
            st.session_state["ai_chat_history"] = []
            st.rerun()

        if submitted_q:
            q_clean = user_question.strip() or "Trong các mã đang lỗ, có mã nào cứu được bằng cách tăng giá không hay phải bỏ hết?"
            if not active_gemini_keys:
                st.error("⚠️ Hệ thống chưa có Gemini API Key. Hãy thêm `GEMINI_API_KEYS` vào `.streamlit/secrets.toml` hoặc nhập ở thanh Menu bên trái!")
            else:
                st.session_state["ai_chat_history"].append({"role": "user", "content": q_clean})
                with st.spinner("🤖 AI CFO đang phân tích số liệu và trả lời..."):
                    try:
                        context_df = df if len(df) <= 30 else pd.concat([
                            df.nsmallest(15, "Tổng Lợi Nhuận Ròng SKU (VNĐ)"),
                            df.nlargest(15, "Tổng Lợi Nhuận Ròng SKU (VNĐ)")
                        ]).drop_duplicates(subset=["Mã SKU"])

                        summary_data = context_df[[
                            "Mã SKU", "Tên Sản Phẩm", "Giá Niêm Yết P_i (VNĐ)", "Tỷ lệ Giảm giá d_i (%)",
                            "Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)", "Tỷ Lệ Hoàn Hàng R_i (%)",
                            "Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)", "Tổng Lợi Nhuận Ròng SKU (VNĐ)"
                        ]].to_dict(orient="records")

                        recent_history = st.session_state["ai_chat_history"][-6:-1]
                        history_text = "\n".join(
                            [f"{'Chủ shop' if m['role'] == 'user' else 'AI CFO'}: {m['content']}" for m in recent_history]
                        )

                        qa_prompt = f"""
Bạn là Giám đốc Tài chính AI (AI CFO) đang tư vấn trực tiếp cho chủ shop TMĐT ({platform}).
Số liệu gian hàng: GMV = {total_gmv:,.0f}đ | Lãi ròng đơn hàng (trước FC) = {total_order_profit:,.0f}đ | Định phí FC = {fixed_cost_fc:,.0f}đ | Lợi nhuận ròng sau FC = {net_profit_after_fc:,.0f}đ.
Bảng chi tiết SKU: {summary_data}

Lịch sử hội thoại gần nhất:
{history_text if history_text else "(Chưa có)"}

Câu hỏi mới của chủ shop: "{q_clean}"
Hãy trả lời ngắn gọn, trực diện, trích dẫn chính xác mã SKU và con số từ bảng dữ liệu, đưa ra lời khuyên hành động thực chiến!
"""
                        ans_text, model_used = call_gemini_smart(active_gemini_keys, qa_prompt)
                        full_ans = f"{ans_text}\n\n*— Trả lời bởi Google Gemini (`{model_used}`)*"
                        st.session_state["ai_chat_history"].append({"role": "assistant", "content": full_ans})
                        st.rerun()
                    except Exception as e:
                        st.session_state["ai_chat_history"].pop()
                        st.error(f"Lỗi gọi Gemini API: {e}")

        st.divider()
        st.subheader("📋 Bảng Chỉ Lệnh Hành Động Chi Tiết Cho Từng Mã Sản Phẩm (SKU Action Plan)")
        st.dataframe(df_action_plan, use_container_width=True, height=400)

        st.divider()
        if raw_df is not None:
            with st.expander(f"🔎 Xem trực tiếp Nhật ký {len(raw_df):,} Đơn hàng Giao dịch Chi tiết (Raw Transaction Log)"):
                st.dataframe(raw_df, use_container_width=True)
        else:
            st.caption("ℹ️ File bạn vừa tải lên là bảng tổng hợp theo SKU (không đính kèm Sheet nhật ký từng vận đơn chi tiết).")

# ================= TAB 3: PHÂN HỆ 4A (KIỂM TOÁN NHANH & ĐỒNG BỘ 2 CHIỀU TOÀN DIỆN) =================
with tab3:
    st.subheader("⚡ Phân hệ 4A: Kiểm toán Nhanh Đề Nghị Khuyến Mãi (Tự Động Đồng Bộ SKU Từ File Excel)")
    st.markdown(
        "Khi sàn TMĐT gửi lời mời tham gia chiến dịch Flash Sale, chủ shop có thể **chọn trực tiếp Mã SKU từ file Excel vừa tải lên** "
        "(hoặc tự nhập thông số sản phẩm mới) để kiểm toán lãi/lỗ tức thì và lưu đồng bộ toàn bộ thông số vào danh mục:"
    )

    c_in1, c_in2 = st.columns([1.0, 1.3])
    reset_ver = st.session_state["form_reset_ver"]

    with c_in1:
        st.markdown("#### 1. Chọn Sản phẩm / Mã SKU hoặc Nhập mới:")
        is_existing_sku = False
        sku_return_factor = 0.0
        sku_return_pct = 0.0

        if df is not None:
            sku_options = [f"{r['Mã SKU']} - {r['Tên Sản Phẩm']}" for _, r in df.iterrows()] + [
                "➕ Nhập sản phẩm mới bên ngoài (Tự gõ thông số)"
            ]

            # Giữ nguyên mã SKU vừa chỉnh sửa sau khi bấm Lưu (không bị nhảy về mã đầu tiên)
            default_sel_idx = 0
            saved_sel = st.session_state.get("selected_sku_4a")
            if saved_sel:
                for i_opt, opt in enumerate(sku_options):
                    if opt.startswith(f"{saved_sel} - "):
                        default_sel_idx = i_opt
                        break

            selected_option = st.selectbox(
                "Chọn Sản phẩm / Mã SKU từ File đã tải lên:",
                sku_options,
                index=default_sel_idx,
                key=f"select_sku_{reset_ver}"
            )

            if selected_option != "➕ Nhập sản phẩm mới bên ngoài (Tự gõ thông số)":
                is_existing_sku = True
                chosen_code = selected_option.split(" - ")[0]
                st.session_state["selected_sku_4a"] = chosen_code
                sku_row = df[df["Mã SKU"] == chosen_code].iloc[0]
                default_name = f"{sku_row['Tên Sản Phẩm']} ({sku_row['Mã SKU']})"
                default_p = int(round(sku_row["Giá Niêm Yết P_i (VNĐ)"]))
                default_d = float(min(90.0, max(0.0, sku_row["Tỷ lệ Giảm giá d_i (%)"])))
                default_c = int(round(sku_row["Giá Vốn Hàng Bán C_i (VNĐ)"]))
                default_ads = int(round(sku_row["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"]))
                default_pack = int(round(sku_row["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"]))
                sku_return_factor = float(sku_row["Hệ Số Phân Bổ R_i/(1-R_i)"])
                sku_return_pct = float(sku_row["Tỷ Lệ Hoàn Hàng R_i (%)"])
                manual_sku_name = default_name
                st.caption(f"✅ Đã tự động nạp thông số hiện hành của **{default_name}** (Tỷ lệ hoàn lịch sử $R_i = {sku_return_pct:.1f}\\%$).")
            else:
                manual_sku_name = st.text_input("Nhập tên sản phẩm mới:", value="", placeholder="Gõ tên sản phẩm cần kiểm tra...")
                default_p, default_d, default_c, default_ads, default_pack = 0, 0.0, 0, 0, 0
                chosen_code = "CUSTOM"
        else:
            st.info("⏳ Bạn chưa chọn dữ liệu ở trên nên các thông số đang ở trạng thái 0. Hãy bấm **⚡ Dùng thử ngay**, tải file lên, hoặc tự nhập thông số vào các ô bên dưới:")
            manual_sku_name = st.text_input("Tên sản phẩm / Mã SKU kiểm tra:", value="", placeholder="Chưa có dữ liệu (Hãy tải file hoặc tự gõ tên SKU)...")
            default_p, default_d, default_c, default_ads, default_pack = 0, 0.0, 0, 0, 0
            chosen_code = "NO_FILE"

        manual_p_i = st.number_input("Giá niêm yết gốc P_i (VNĐ):", min_value=0, value=default_p, step=5000, key=f"p_{chosen_code}_{reset_ver}")
        manual_d_i = st.slider("Mức giảm Flash Sale sàn đề nghị d_i (%):", 0.0, 90.0, default_d, 1.0, key=f"d_{chosen_code}_{reset_ver}")

        manual_net_price_preview = manual_p_i * (1.0 - manual_d_i / 100.0)
        st.info(f"💰 **Giá bán thực thu (Sau khi giảm {manual_d_i:.1f}%):** **{manual_net_price_preview:,.0f} VNĐ**")

        manual_cogs = st.number_input("Giá vốn sản phẩm C_i của bạn (VNĐ):", min_value=0, value=default_c, step=2000, key=f"c_{chosen_code}_{reset_ver}")
        col_op1, col_op2 = st.columns(2)
        with col_op1:
            manual_ads = st.number_input("Chi phí Ads C_ads (VNĐ/đơn):", min_value=0, value=default_ads, step=1000, key=f"ads_{chosen_code}_{reset_ver}")
        with col_op2:
            manual_pack = st.number_input("Chi phí Đóng gói C_pack (VNĐ/đơn):", min_value=0, value=default_pack, step=500, key=f"pack_{chosen_code}_{reset_ver}")

        if is_existing_sku:
            # Tự tính lại Chi phí hoàn phân bổ hoàn_i theo thời gian thực khi thay đổi C_i hoặc C_pack
            live_l_hoan = f_ship_hoan + f_hatang + manual_pack + (alpha_decay / 100.0) * manual_cogs
            manual_return_alloc = sku_return_factor * live_l_hoan
            st.caption(f"📦 Chi phí Hoàn phân bổ tự động ($R_i = {sku_return_pct:.1f}\\%$): **{manual_return_alloc:,.0f} VNĐ/đơn**")
        else:
            manual_return_alloc = st.number_input("Chi phí Hoàn phân bổ dự kiến hoàn_i (VNĐ/đơn):", min_value=0, value=0, step=1000, key=f"ret_{chosen_code}_{reset_ver}")

        manual_ads_pack_total = manual_ads + manual_pack + manual_return_alloc

        if df is not None and is_existing_sku:
            st.markdown("##### 🔄 Đồng bộ đầy đủ thông số sang Phân hệ 1, 2, 3 & AI CFO (4B):")
            col_btn1, col_btn2 = st.columns(2)
            with col_btn1:
                if st.button("💾 Lưu thông số này vào Danh mục", use_container_width=True):
                    st.session_state["sku_overrides"][chosen_code] = {
                        "P_i": manual_p_i,
                        "d_i": manual_d_i,
                        "C_i": manual_cogs,
                        "C_ads": manual_ads,
                        "C_pack": manual_pack
                    }
                    st.session_state["selected_sku_4a"] = chosen_code
                    st.session_state["ai_cfo_report"] = None
                    st.session_state["form_reset_ver"] += 1
                    st.rerun()
            with col_btn2:
                if st.button("🔄 Khôi phục gốc Excel", use_container_width=True):
                    st.session_state["sku_overrides"] = {}
                    st.session_state["selected_sku_4a"] = chosen_code
                    st.session_state["ai_cfo_report"] = None
                    st.session_state["form_reset_ver"] += 1
                    st.rerun()

    with c_in2:
        st.markdown("#### 2. Kết quả Kiểm toán Kinh tế Đơn vị Tức thì:")
        if manual_p_i <= 0:
            m_col1, m_col2 = st.columns(2)
            m_col1.metric("Giá bán thực thu sau giảm:", "0 VNĐ", "0.0% từ 0 đ", delta_color="off")
            m_col2.metric("Lợi nhuận ròng đơn vị (π_i):", "0 VNĐ/đơn", "Ngưỡng giảm tối đa d_max: 0.00%", delta_color="off")
            st.info(
                "⏳ **Đang chờ dữ liệu:** Hiện tại chưa có thông số sản phẩm (Giá niêm yết = 0 VNĐ). "
                "Vui lòng bấm **⚡ Dùng thử ngay**, tải File Đối soát lên, hoặc tự nhập Giá niêm yết và Giá vốn ở cột bên trái để bắt đầu kiểm toán."
            )
        else:
            manual_net_price = manual_p_i * (1.0 - manual_d_i / 100.0)
            manual_platform_cut = manual_net_price * rate_san_thue + f_hatang
            manual_unit_profit = manual_net_price - manual_cogs - manual_platform_cut - manual_ads_pack_total
            denom_manual = manual_p_i * (1.0 - rate_san_thue)
            manual_d_max = (1.0 - ((manual_cogs + f_hatang + manual_ads_pack_total) / denom_manual)) * 100.0 if denom_manual > 0 else float("nan")

            display_sku_label = manual_sku_name if manual_sku_name.strip() != "" else "Sản phẩm nhập thủ công"

            m_col1, m_col2 = st.columns(2)
            m_col1.metric("Giá bán thực thu sau giảm:", f"{manual_net_price:,.0f} VNĐ", f"Giảm {manual_d_i:.1f}% từ {manual_p_i:,.0f} đ", delta_color="off")
            m_col2.metric(
                "Lợi nhuận ròng đơn vị (π_i):",
                f"{manual_unit_profit:,.0f} VNĐ/đơn",
                f"Ngưỡng giảm tối đa d_max: {manual_d_max:.2f}%",
                delta_color="normal" if manual_unit_profit >= 0 else "inverse"
            )

            st.success("✅ **BẢNG GIẢI PHẪU CHI TIẾT ĐƠN HÀNG KHUYẾN MÃI:**")
            st.markdown(f"""
* **Sản phẩm đang kiểm tra:** `{display_sku_label}`
* **Giá niêm yết gốc ($P_i$):** ${manual_p_i:,.0f}\\text{{ đ}}$ | **Mức giảm đề nghị ($d_i$):** ${manual_d_i:.1f}\\%$ $\\rightarrow$ **Giá thực thu:** ${manual_net_price:,.0f}\\text{{ đ}}$.
* **Khấu trừ sàn & thuế ({f_san_total + tax_t:.1f}% + {f_hatang:,.0f}đ):** $-{manual_platform_cut:,.0f}\\text{{ đ/đơn}}$.
* **Giá vốn ($C_i$):** $-{manual_cogs:,.0f}\\text{{ đ}}$ | **Ads ($C_{{ads}}$):** $-{manual_ads:,.0f}\\text{{ đ}}$ | **Đóng gói ($C_{{pack}}$):** $-{manual_pack:,.0f}\\text{{ đ}}$ | **Hoàn phân bổ ($\\Phi_{{hoàn}}$):** $-{manual_return_alloc:,.0f}\\text{{ đ}}$.
* **Lợi nhuận ròng đơn vị ($\\pi_i$):** $\\mathbf{{{manual_unit_profit:,.0f}\\text{{ VNĐ/đơn}}}}$.
* **Ngưỡng chiết khấu hòa vốn tối đa ($d_{{max}}$):** $\\mathbf{{{manual_d_max:.2f}\\%}}$.
""")

            if manual_unit_profit < 0:
                st.error(
                    f"🚨 **KẾT LUẬN TỪ AI CFO: TỪ CHỐI THAM GIA!** Mức giảm đề nghị **{manual_d_i:.1f}%** vượt quá ngưỡng hòa vốn tối đa "
                    f"($d_{{max}} = {manual_d_max:.2f}\\%$), làm bạn lỗ **{abs(manual_unit_profit):,.0f} VNĐ** trên mỗi đơn bán ra!"
                )
            else:
                st.success(
                    f"🎉 **KẾT LUẬN TỪ AI CFO: NÊN BẤM THAM GIA NGAY!** Mức giảm **{manual_d_i:.1f}%** nằm trong ngưỡng an toàn "
                    f"($d_{{max}} = {manual_d_max:.2f}\\%$), giúp bạn bỏ túi lãi ròng **+{manual_unit_profit:,.0f} VNĐ/đơn**!"
                )
