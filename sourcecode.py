import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import io
import time
from google import genai

# ================= CẤU HÌNH TRANG WEB APP =================
st.set_page_config(
    page_title="Phantom Cost Hunter - AI Unit Economics Audit",
    page_icon="🕵️‍♂️",
    layout="wide"
)

# Khởi tạo Session State để lưu trữ các tinh chỉnh thông số SKU từ Phân hệ 4A sang toàn hệ thống & Phân hệ 4B
if "sku_overrides" not in st.session_state:
    st.session_state["sku_overrides"] = {}

st.title("🕵️‍♂️ PHANTOM COST HUNTER – HỆ THỐNG KIỂM TOÁN KINH TẾ ĐƠN VỊ & AI CFO")
st.markdown("**Giải phẫu 'Chi phí Ma', Phân tích Điểm hòa vốn ($d_{max}, Q_{BE}$), Định giá ngược ($P_{min}$) & Kiểm toán Nhanh Khuyến Mãi**")
st.caption("Dự án dự thi AI IN ECONOMICS 2026 - Khoa Kinh tế, Trường Đại học Công nghệ Kỹ thuật TP.HCM | Đội thi: CostTech AI")
st.divider()

# ================= HÀM GỌI GEMINI API THÔNG MINH (TỰ ĐỘNG DÒ MODEL & CHỐNG LỖI 404/503) =================
def call_gemini_smart(api_key: str, prompt: str):
    """
    Tự động quét danh sách model khả dụng trong tài khoản API Key của người dùng
    và tự động chuyển đổi (failover) nếu một model bị quá tải 503 hoặc không tồn tại 404.
    """
    client = genai.Client(api_key=api_key.strip())
    candidate_models = [
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.1-pro",
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-1.5-flash"
    ]
    
    try:
        available_from_api = []
        for m in client.models.list():
            m_name = getattr(m, "name", "")
            if m_name.startswith("models/"):
                m_name = m_name.replace("models/", "")
            if "gemini" in m_name.lower() and "embedding" not in m_name.lower() and "imagen" not in m_name.lower():
                available_from_api.append(m_name)
        
        flash_first = [x for x in available_from_api if "flash" in x.lower() or "lite" in x.lower()]
        others = [x for x in available_from_api if x not in flash_first]
        final_model_list = flash_first + others
        for c in candidate_models:
            if c not in final_model_list:
                final_model_list.append(c)
    except Exception:
        final_model_list = candidate_models

    last_err = None
    for model_name in final_model_list:
        for attempt in range(2):
            try:
                res = client.models.generate_content(
                    model=model_name,
                    contents=prompt
                )
                if res and res.text:
                    return res.text, model_name
            except Exception as e:
                err_str = str(e)
                last_err = err_str
                if "503" in err_str or "UNAVAILABLE" in err_str:
                    time.sleep(1.0)
                    continue
                else:
                    break
                    
    raise RuntimeError(f"Tất cả các máy chủ model hiện tại đều bận hoặc khóa API chưa hợp lệ. Chi tiết cuối: {last_err}")

# ================= HÀM SINH DỮ LIỆU ĐỐI SOÁT QUY MÔ LỚN (4.320 ĐƠN HÀNG - 15 SKU - ĐA SHEET) =================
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

# ================= HÀM SINH FILE DỮ LIỆU MỚI THỨ 2 ĐỂ ĐƯA VÀO PHÂN TÍCH =================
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

def process_raw_to_sku_summary(df_raw, df_internal):
    total_counts = df_raw.groupby("Mã SKU").size().reset_index(name="Tổng Đơn Phát Sinh (N)")
    success_counts = df_raw[df_raw["Trạng Thái Đơn Hàng"] == "Đã giao thành công"].groupby("Mã SKU").size().reset_index(name="Số Đơn Thành Công")
    
    merged = pd.merge(df_internal, total_counts, on="Mã SKU", how="left")
    merged = pd.merge(merged, success_counts, on="Mã SKU", how="left")
    merged["Số Đơn Hoàn / Bom"] = merged["Tổng Đơn Phát Sinh (N)"] - merged["Số Đơn Thành Công"]
    merged["Tỷ Lệ Hoàn Hàng R_i (%)"] = (merged["Số Đơn Hoàn / Bom"] / merged["Tổng Đơn Phát Sinh (N)"]) * 100.0
    return merged

@st.cache_data
def export_multi_sheet_excel(df_raw, df_internal, df_summary):
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        df_summary.to_excel(writer, index=False, sheet_name='1_Tong_Hop_15_SKU')
        df_raw.to_excel(writer, index=False, sheet_name='2_Log_4320_Don_Hang_Chi_Tiet')
        df_internal.to_excel(writer, index=False, sheet_name='3_Bang_Gia_Von_Noi_Bo')
    return output.getvalue()

# Khởi tạo 2 file dữ liệu Excel mẫu
df_raw_default, df_internal_default = generate_large_ecommerce_dataset()
df_summary_default = process_raw_to_sku_summary(df_raw_default, df_internal_default)
excel_file_bytes = export_multi_sheet_excel(df_raw_default, df_internal_default, df_summary_default)

df_raw_2, df_internal_2 = generate_second_ecommerce_dataset()
df_summary_2 = process_raw_to_sku_summary(df_raw_2, df_internal_2)
excel_file_bytes_2 = export_multi_sheet_excel(df_raw_2, df_internal_2, df_summary_2)

# ================= THANH BÊN (SIDEBAR): TỰ ĐỘNG ĐỔI BIỂU PHÍ KHI CHỌN SHOPEE HOẶC TIKTOK SHOP =================
with st.sidebar:
    st.header("⚙️ Tham số Mô hình Toán ")
    platform = st.selectbox("Nền tảng Sàn TMĐT:", ["Shopee (Biểu phí 2026)", "TikTok Shop (Biểu phí 2026)"])
    
    if "Shopee" in platform:
        def_codinh, def_thanhtoan, def_dichvu, def_ship_hoan = 14.5, 6.0, 5.5, 25000
    else:
        def_codinh, def_thanhtoan, def_dichvu, def_ship_hoan = 12.0, 5.0, 4.5, 22000
        
    st.markdown("**1. Cấu phần Biến phí Sàn ($F_{sàn}$) & Thuế ($T$)**")
    f_codinh = st.slider("Phí cố định/Hoa hồng ngành hàng (%)", 1.0, 18.0, def_codinh, 0.5)
    f_thanhtoan = st.slider("Phí thanh toán/Giao dịch (%)", 1.0, 10.0, def_thanhtoan, 0.5)
    f_dichvu = st.slider("Phí gói dịch vụ Voucher/Freeship Xtra (%)", 0.0, 12.0, def_dichvu, 0.5)
    tax_t = st.number_input("Thuế TMĐT khấu trừ tại nguồn T (%)", value=1.5, step=0.5)
    f_hatang = st.number_input("Phí hạ tầng cố định F_hạ_tầng (VNĐ/đơn)", value=3000, step=500)
    
    f_san_total = f_codinh + f_thanhtoan + f_dichvu
    rate_san_thue = (f_san_total + tax_t) / 100.0
    st.caption(f"👉 Tổng $F_{{sàn}} = {f_san_total:.1f}\%$ | Tổng $(F_{{sàn}} + T) = {f_san_total + tax_t:.1f}\%$")
    
    st.markdown("**2. Tham số Mô hình Đơn hoàn **")
    f_ship_hoan = st.number_input("Phí ship chiều hoàn về F_ship_hoàn (VNĐ)", value=def_ship_hoan, step=2000)
    alpha_decay = st.slider("Hệ số khấu hao hàng hoàn α (%)", 0.0, 50.0, 10.0, 1.0)
    
    st.markdown("**3. Chi phí Cố định Gian hàng ( $Q_{BE}$)**")
    fixed_cost_fc = st.number_input("Định phí tháng FC: Kho bãi, Nhân sự (VNĐ)", value=15000000, step=1000000)
    
    st.divider()
    gemini_api_key = st.text_input("🔑 Gemini API Key (Cho Phân hệ 4):", type="password")
    if gemini_api_key:
        st.caption("✅ Đã nhận API Key! Hệ thống sẽ tự động dò tìm Model khả dụng (3.5-flash-lite / 3.8-flash / 3.1-pro).")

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
        "📂 Tải lên File Đối soát (.xlsx / .csv) - Hệ thống hỗ trợ đọc cả Sheet Log Đơn hàng chi tiết hoặc Bảng tổng hợp SKU:",
        type=["xlsx", "csv"]
    )

# ================= GIAO DIỆN 4 PHÂN HỆ CỐT LÕI (MỤC 2.3) =================
tab1, tab2, tab3, tab4 = st.tabs([
    "📊 Phân hệ 1 & 2: Giải phẫu Đơn hàng & Dòng tiền",
    "🎯 Phân hệ 3: Điểm Hòa Vốn (Q_BE, d_max) & Định Giá Ngược (P_min)",
    "⚡ Phân hệ 4A: Kiểm toán Nhanh Khuyến Mãi (Chọn SKU / Nhập Thủ Công)",
    "🤖 Phân hệ 4B: Phác đồ Cố vấn AI CFO & Hỏi Đáp AI Trực Tiếp"
])

df = None
if uploaded_file is None:
    with tab1:
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("💰 Tổng Doanh Thu Thực Thu (GMV)", "0 đ", "0 đơn thành công / 0 tổng đơn")
        k2.metric("📦 Tổng Giá Vốn Hàng Bán (COGS)", "0 đ", "Lãi gộp ảo: 0 đ")
        k3.metric("👻 Tổng 'Chi Phí Ma' Bị Khấu Trừ", "0 đ", "Chiếm 0.0% GMV (0 đơn hoàn)")
        k4.metric("🏆 LỢI NHUẬN RÒNG THỰC TẾ (∑Π_i)", "0 đ", "Biên ròng: 0.00%")
        st.info("⏳ Dữ liệu hiện đang ở trạng thái 0. Vui lòng tải File Đối soát (.xlsx / .csv) lên ở phía trên để bắt đầu phân tích.")
    with tab2:
        st.info("⏳ Dữ liệu hiện đang ở trạng thái 0. Vui lòng tải File Đối soát (.xlsx / .csv) lên để phân tích Điểm Hòa Vốn & Định Giá Ngược.")
    with tab4:
        st.info("⏳ Dữ liệu hiện đang ở trạng thái 0. Vui lòng tải File Đối soát (.xlsx / .csv) lên để xuất Phác Đồ Cố Vấn AI CFO.")
else:
    raw_df = None
    if uploaded_file.name.endswith(".xlsx"):
        xl = pd.ExcelFile(uploaded_file)
        if "2_Log_4320_Don_Hang_Chi_Tiet" in xl.sheet_names and "3_Bang_Gia_Von_Noi_Bo" in xl.sheet_names:
            raw_df = xl.parse("2_Log_4320_Don_Hang_Chi_Tiet")
            int_df = xl.parse("3_Bang_Gia_Von_Noi_Bo")
            df = process_raw_to_sku_summary(raw_df, int_df)
            st.success(f"✅ Đã tự động làm sạch và gom nhóm (Groupby) từ **{len(raw_df):,} dòng giao dịch đơn hàng** thành **{len(df)} mã SKU** (Đang áp dụng biểu phí: **{platform}**)!")
        else:
            df = xl.parse(xl.sheet_names[0])
            st.success(f"✅ Đã nạp thành công bảng dữ liệu `{uploaded_file.name}` ({len(df)} mã SKU)!")
    else:
        df = pd.read_csv(uploaded_file)

    # ================= ĐỒNG BỘ THÔNG SỐ ĐÃ LƯU TỪ PHÂN HỆ 4A VÀO BẢNG DỮ LIỆU CHÍNH =================
    if st.session_state["sku_overrides"]:
        for override_sku, vals in st.session_state["sku_overrides"].items():
            mask = df["Mã SKU"] == override_sku
            if mask.any():
                df.loc[mask, "Giá Niêm Yết P_i (VNĐ)"] = vals["P_i"]
                df.loc[mask, "Tỷ lệ Giảm giá d_i (%)"] = vals["d_i"]
                df.loc[mask, "Giá Vốn Hàng Bán C_i (VNĐ)"] = vals["C_i"]
        st.info(f"🔄 **Đang áp dụng thông số tinh chỉnh từ Phân hệ 4A cho {len(st.session_state['sku_overrides'])} mã SKU:** `{', '.join(st.session_state['sku_overrides'].keys())}`. Toàn bộ biểu đồ và AI CFO ở Phân hệ 4B đã được cập nhật theo mức giá mới!")

    # ================= THỰC THI MÔ HÌNH TOÁN KINH TẾ CHƯƠNG 2 =================
    df["Giá Bán Thực Thu (VNĐ)"] = df["Giá Niêm Yết P_i (VNĐ)"] * (1.0 - df["Tỷ lệ Giảm giá d_i (%)"] / 100.0)
    df["Doanh Thu Thực Thu GMV (VNĐ)"] = df["Giá Bán Thực Thu (VNĐ)"] * df["Số Đơn Thành Công"]
    df["Phí Sàn & Thuế / Đơn (VNĐ)"] = df["Giá Bán Thực Thu (VNĐ)"] * rate_san_thue + f_hatang

    df["Tổn Thất 1 Đơn Hoàn L_hoàn,i (VNĐ)"] = (
        f_ship_hoan + f_hatang + df["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"] + 
        (alpha_decay / 100.0) * df["Giá Vốn Hàng Bán C_i (VNĐ)"]
    )
    r_i = df["Tỷ Lệ Hoàn Hàng R_i (%)"] / 100.0
    df["Hệ Số Phân Bổ R_i/(1-R_i)"] = r_i / (1.0 - r_i)
    df["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"] = df["Hệ Số Phân Bổ R_i/(1-R_i)"] * df["Tổn Thất 1 Đơn Hoàn L_hoàn,i (VNĐ)"]

    df["Tổng Chi Phí Ma / Đơn (VNĐ)"] = (
        df["Phí Sàn & Thuế / Đơn (VNĐ)"] + 
        df["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"] + 
        df["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"] + 
        df["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
    )

    df["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"] = (
        df["Giá Bán Thực Thu (VNĐ)"] - 
        df["Giá Vốn Hàng Bán C_i (VNĐ)"] - 
        df["Tổng Chi Phí Ma / Đơn (VNĐ)"]
    )
    df["Tổng Lợi Nhuận Ròng SKU (VNĐ)"] = df["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"] * df["Số Đơn Thành Công"]

    tu_so_hoa_von = (
        df["Giá Vốn Hàng Bán C_i (VNĐ)"] + f_hatang + 
        df["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"] + 
        df["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"] + 
        df["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
    )
    mau_so_hoa_von = df["Giá Niêm Yết P_i (VNĐ)"] * (1.0 - rate_san_thue)
    df["Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)"] = (1.0 - (tu_so_hoa_von / mau_so_hoa_von)) * 100.0

    df["Trạng Thái Cảnh Báo"] = np.where(
        df["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"] < 0, 
        "🚨 BÁN CÀNG NHIỀU CÀNG LỖ (π_i < 0)", 
        "✅ Kinh Doanh Có Lãi (π_i ≥ 0)"
    )

    with tab1:
        total_orders_all = int(df["Tổng Đơn Phát Sinh (N)"].sum())
        total_success = int(df["Số Đơn Thành Công"].sum())
        total_returns = int(df["Số Đơn Hoàn / Bom"].sum())
        
        total_gmv = df["Doanh Thu Thực Thu GMV (VNĐ)"].sum()
        total_cogs = (df["Giá Vốn Hàng Bán C_i (VNĐ)"] * df["Số Đơn Thành Công"]).sum()
        total_phantom = (df["Tổng Chi Phí Ma / Đơn (VNĐ)"] * df["Số Đơn Thành Công"]).sum()
        total_net_profit = df["Tổng Lợi Nhuận Ròng SKU (VNĐ)"].sum()
        
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("💰 Tổng Doanh Thu Thực Thu (GMV)", f"{total_gmv:,.0f} đ", f"{total_success:,} đơn thành công / {total_orders_all:,} tổng đơn")
        k2.metric("📦 Tổng Giá Vốn Hàng Bán (COGS)", f"{total_cogs:,.0f} đ", f"Lãi gộp ảo: {total_gmv - total_cogs:,.0f} đ")
        k3.metric("👻 Tổng 'Chi Phí Ma' Bị Khấu Trừ", f"-{total_phantom:,.0f} đ", f"Chiếm {total_phantom/total_gmv*100:.1f}% GMV ({total_returns} đơn hoàn)", delta_color="inverse")
        k4.metric("🏆 LỢI NHUẬN RÒNG THỰC TẾ (∑Π_i)", f"{total_net_profit:,.0f} đ", f"Biên ròng: {total_net_profit/total_gmv*100:.2f}%")

        st.divider()
        col_w, col_b = st.columns([1.15, 1.0])
        
        with col_w:
            st.subheader("📉 Biểu đồ Thác nước (Waterfall): Giải phẫu 5 tầng 'Chi phí Ma'")
            cost_platform_tax = (df["Phí Sàn & Thuế / Đơn (VNĐ)"] * df["Số Đơn Thành Công"]).sum()
            cost_ads = (df["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"] * df["Số Đơn Thành Công"]).sum()
            cost_pack = (df["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"] * df["Số Đơn Thành Công"]).sum()
            cost_return_alloc = (df["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"] * df["Số Đơn Thành Công"]).sum()

            fig_wf = go.Figure(go.Waterfall(
                orientation="v",
                measure=["relative", "relative", "relative", "relative", "relative", "relative", "total"],
                x=[
                    "Doanh thu Thực thu", "Giá vốn (COGS)", "Phí Sàn + Thuế + 3k", 
                    "Chi phí Ads", "Vật tư Đóng gói", "Lỗ chìm Đơn hoàn (hoàn_i)", "LỢI NHUẬN RÒNG"
                ],
                y=[total_gmv, -total_cogs, -cost_platform_tax, -cost_ads, -cost_pack, -cost_return_alloc, total_net_profit],
                connector={"line": {"color": "rgb(63, 63, 63)"}}
            ))
            fig_wf.update_layout(height=450)
            st.plotly_chart(fig_wf, use_container_width=True)

        with col_b:
            st.subheader("🚨 Biểu đồ Phân cực: Chỉ điểm các SKU 'Bán càng nhiều càng lỗ'")
            df_sorted = df.sort_values(by="Tổng Lợi Nhuận Ròng SKU (VNĐ)", ascending=True)
            fig_bar = px.bar(
                df_sorted, x="Tổng Lợi Nhuận Ròng SKU (VNĐ)", y="Tên Sản Phẩm", orientation='h',
                color="Trạng Thái Cảnh Báo",
                color_discrete_map={
                    "🚨 BÁN CÀNG NHIỀU CÀNG LỖ (π_i < 0)": "#EF553B", 
                    "✅ Kinh Doanh Có Lãi (π_i ≥ 0)": "#00CC96"
                },
                text_auto='.3s'
            )
            fig_bar.update_layout(height=450, showlegend=True)
            st.plotly_chart(fig_bar, use_container_width=True)

        st.subheader("📋 Bảng Giải phẫu Kinh tế Đơn vị (Unit Economics) trên 15 Mã SKU")
        display_cols = [
            "Mã SKU", "Tên Sản Phẩm", "Số Đơn Thành Công", "Số Đơn Hoàn / Bom", "Tỷ Lệ Hoàn Hàng R_i (%)",
            "Giá Niêm Yết P_i (VNĐ)", "Tỷ lệ Giảm giá d_i (%)", "Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)",
            "Giá Bán Thực Thu (VNĐ)", "Giá Vốn Hàng Bán C_i (VNĐ)", "Phí Sàn & Thuế / Đơn (VNĐ)",
            "Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)", "Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)", 
            "Tổng Lợi Nhuận Ròng SKU (VNĐ)", "Trạng Thái Cảnh Báo"
        ]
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

    with tab2:
        st.subheader("🎯 Phân tích Điểm Hòa Vốn ($Q_{BE}, d_{max, i}$) & Định Giá Ngược Trước Mega Sale ($P_{min, i}$)")
        
        col_be1, col_be2 = st.columns(2)
        with col_be1:
            st.markdown("#### 1. Điểm Hòa Vốn Toàn Gian Hàng ($Q_{BE} = \\frac{FC}{\\overline{CM}}$)")
            st.caption("Giải thích: Cho biết shop cần bán tối thiểu bao nhiêu đơn hàng thành công để tiền lãi ròng bù đắp đủ chi phí cố định (thuê kho bãi, nhân viên cứng) hàng tháng.")
            avg_cm_all = total_net_profit / total_success
            
            profitable_df = df[df["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"] > 0]
            avg_cm_profitable = profitable_df["Tổng Lợi Nhuận Ròng SKU (VNĐ)"].sum() / profitable_df["Số Đơn Thành Công"].sum() if len(profitable_df) > 0 else 0
            
            st.write(f"- Tổng Chi phí cố định định kỳ ($FC$): **{fixed_cost_fc:,.0f} VNĐ/tháng**")
            st.write(f"- Số dư đảm phí ròng bình quân hiện tại ($\\overline{{CM}}$): **{avg_cm_all:,.0f} VNĐ/đơn**")
            if avg_cm_all <= 0:
                st.error(f"🚨 **Cảnh báo CVP:** Bình quân mỗi đơn bán ra đang LỖ **{avg_cm_all:,.0f} đ/đơn**! Gian hàng không thể hòa vốn định phí nếu chưa cắt các SKU lỗ ở Phân hệ 1.")
                if avg_cm_profitable > 0:
                    q_be_after_cut = fixed_cost_fc / avg_cm_profitable
                    st.info(f"💡 **Giải pháp Hòa vốn từ AI:** Nếu bạn cắt lỗ các mã âm vốn và chỉ giữ lại **{len(profitable_df)} mã có lãi**, lãi ròng bình quân sẽ tăng lên **+{avg_cm_profitable:,.0f} đ/đơn**. Khi đó bạn chỉ cần bán **{q_be_after_cut:,.0f} đơn/tháng** là đạt Điểm Hòa Vốn ($Q_{{BE}}$)!")
            else:
                q_be = fixed_cost_fc / avg_cm_all
                st.success(f"✅ **Sản lượng hòa vốn toàn gian hàng ($Q_{{BE}}$):** Cần đạt tối thiểu **{q_be:,.0f} đơn thành công/tháng** để bù đắp toàn bộ định phí $FC$.")

        with col_be2:
            st.markdown("#### 2. Mô phỏng Định Giá Ngược Đơn Vị ($P_{min, i}$ )")
            selected_sku = st.selectbox("Chọn Mã SKU cần thiết lập giá Mega Sale (11/11 - 12/12):", df["Tên Sản Phẩm"])
            row = df[df["Tên Sản Phẩm"] == selected_sku].iloc[0]
            
            sim_d = st.slider("Tỷ lệ giảm giá chiến dịch dự kiến d_i (%):", 0.0, 50.0, float(row["Tỷ lệ Giảm giá d_i (%)"]), 1.0)
            sim_m_star = st.slider("Biên lợi nhuận ròng mục tiêu mong muốn m* (%):", 0.0, 35.0, 15.0, 1.0)
            
            total_deduct_ratio = rate_san_thue + (sim_m_star / 100.0)
            if total_deduct_ratio >= 1.0:
                st.error("🚨 **VI PHẠM ĐIỀU KIỆN BIÊN KINH TẾ :** Tổng $(F_{sàn} + T + m^*) \\ge 100\\%$! Mẫu số tiến về âm, bài toán không khả thi. Vui lòng hạ $m^*$ hoặc tắt gói dịch vụ sàn!")
            else:
                tu_so_pmin = (
                    row["Giá Vốn Hàng Bán C_i (VNĐ)"] + f_hatang + 
                    row["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"] + 
                    row["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"] + 
                    row["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
                )
                mau_so_pmin = (1.0 - sim_d / 100.0) * (1.0 - total_deduct_ratio)
                p_min_val = tu_so_pmin / mau_so_pmin
                
                st.metric(
                    label=f"Giá Niêm Yết Tối Thiểu Bắt Buộc (P_min) cho {row['Mã SKU']}:",
                    value=f"{p_min_val:,.0f} VNĐ",
                    delta=f"Chênh lệch so với giá hiện tại: {p_min_val - row['Giá Niêm Yết P_i (VNĐ)']:,.0f} VNĐ"
                )
                st.info(
                    f"📌 **Kết luận Toán Kinh tế:** Với giá niêm yết hiện tại ({row['Giá Niêm Yết P_i (VNĐ)']:,.0f}đ), ngưỡng chiết khấu hòa vốn tối đa ($d_{{max}}$) chỉ là **{row['Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)']:.1f}%**. "
                    f"Để giảm giá **{sim_d:.0f}%** mà vẫn đạt biên lãi ròng **{sim_m_star:.0f}%**, chủ shop bắt buộc phải nâng giá niêm yết lên **{p_min_val:,.0f} VNĐ**."
                )

    with tab4:
        st.subheader(f"🤖 Phân hệ 4B: Đường ống Cố vấn Chiến lược Tự động (AI CFO) & Hỏi Đáp Trực Tiếp")
        losing_df = df[df["Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)"] < 0]
        high_return_df = df[df["Tỷ Lệ Hoàn Hàng R_i (%)"] > 12.0]
        
        save_step1 = total_gmv * (f_dichvu / 100.0)
        save_step2 = abs(losing_df["Tổng Lợi Nhuận Ròng SKU (VNĐ)"].sum()) if len(losing_df) > 0 else 0
        
        target_r = 0.08
        target_factor = target_r / (1.0 - target_r)
        current_return_loss_high = (high_return_df["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"] * high_return_df["Số Đơn Thành Công"]).sum()
        new_return_loss_high = (target_factor * high_return_df["Tổn Thất 1 Đơn Hoàn L_hoàn,i (VNĐ)"] * high_return_df["Số Đơn Thành Công"]).sum()
        save_step3 = max(0, current_return_loss_high - new_return_loss_high)
        
        projected_new_profit = total_net_profit + save_step1 + save_step2 + save_step3
        
        if st.button("🚀 Kích Hoạt AI CFO Phân Tích Chuyên Sâu (Chạy Gemini AI Thật)"):
            if gemini_api_key:
                with st.spinner("🤖 Đang kết nối máy chủ Google Gemini AI để phân tích dữ liệu gian hàng của bạn..."):
                    try:
                        full_sku_context = df[[
                            "Mã SKU", "Tên Sản Phẩm", "Số Đơn Thành Công", "Tỷ Lệ Hoàn Hàng R_i (%)", 
                            "Giá Niêm Yết P_i (VNĐ)", "Tỷ lệ Giảm giá d_i (%)", "Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)", 
                            "Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)", "Tổng Lợi Nhuận Ròng SKU (VNĐ)"
                        ]].to_dict(orient="records")
                        
                        prompt = f"""
                        Bạn là Giám đốc Tài chính AI (AI CFO) của hệ thống Phantom Cost Hunter.
                        Dưới đây là dữ liệu thực tế của gian hàng (đã bao gồm các cập nhật giá và chiết khấu mới nhất):
                        - Tổng GMV: {total_gmv:,.0f} VNĐ | Tổng Chi phí Ma: {total_phantom:,.0f} VNĐ | Lợi nhuận ròng hiện tại: {total_net_profit:,.0f} VNĐ.
                        - Bảng chi tiết 15 mã SKU: {full_sku_context}
                        
                        Hãy viết một Báo cáo Tư vấn Chiến lược bằng tiếng Việt thật sắc sảo, chuyên nghiệp và cụ thể cho chủ shop gồm:
                        1. Điểm mặt chỉ tên chính xác các mã SKU đang làm chảy máu dòng tiền nặng nhất (nếu có) và giải thích tại sao chúng lỗ.
                        2. Chỉ định rõ những mã SKU "Ngôi sao" nào đang gánh lãi cho toàn shop và cách dồn vốn cho chúng.
                        3. Đề xuất kế hoạch hành động 3 bước cụ thể trong tuần tới (sửa giá mã nào, tắt gói phí nào, xử lý hoàn hàng mã nào) để đưa lợi nhuận từ {total_net_profit:,.0f} VNĐ lên +{projected_new_profit:,.0f} VNĐ/tháng.
                        """
                        ai_text, used_model = call_gemini_smart(gemini_api_key, prompt)
                        st.success(f"✨ **BÁO CÁO PHÂN TÍCH ĐỘC BẢN TỪ TRÍ TUỆ NHÂN TẠO GOOGLE GEMINI (Model kích hoạt: `{used_model}`):**")
                        st.markdown(ai_text)
                    except Exception as e:
                        st.warning(f"⚠️ Không thể kết nối API ({e}). Đang hiển thị báo cáo từ Hệ chuyên gia Toán học nội bộ:")
                        high_ret_list = ", ".join([f"{r['Mã SKU']} ({r['Tên Sản Phẩm']})" for _, r in high_return_df.iterrows()])
                        losing_list = ", ".join([f"{r['Mã SKU']} ({r['Tên Sản Phẩm']})" for _, r in losing_df.iterrows()]) if len(losing_df) > 0 else "Không còn mã lỗ"
                        st.markdown(f"""
                        1. **Can thiệp 1 – Cắt bỏ chi phí gói dịch vụ thừa ($F_{{dịch\_vụ}}$):** Tắt gói *Voucher/Freeship Xtra ({f_dichvu:.1f}%)* thu hồi ngay **+{save_step1:,.0f} VNĐ/tháng**.
                        2. **Can thiệp 2 – Khóa trần chiết khấu:** Phát hiện {len(losing_df)} mã SKU lỗ gồm: **{losing_list}**, thâm hụt **-{save_step2:,.0f} VNĐ**. Kéo tỷ lệ chiết khấu $d_i$ về dưới $d_{{max, i}}$ để thu hồi **+{save_step2:,.0f} VNĐ/tháng**.
                        3. **Can thiệp 3 – Tối ưu hóa đơn hoàn:** Kéo tỷ lệ hoàn của {len(high_return_df)} mã hoàn cao ({high_ret_list}) về mức chuẩn 8%, thu hồi thêm **+{save_step3:,.0f} VNĐ/tháng**.
                        """)
            else:
                st.info("💡 Bạn đang không nhập Gemini API Key ở thanh bên trái nên hệ thống xuất Phác đồ từ Hệ chuyên gia Toán học nội bộ (Hãy dán API Key vào thanh bên trái nếu muốn AI Gemini trực tiếp viết lời văn tư vấn):")
                high_ret_list = ", ".join([f"{r['Mã SKU']} ({r['Tên Sản Phẩm']} - hoàn {r['Tỷ Lệ Hoàn Hàng R_i (%)']:.1f}%)" for _, r in high_return_df.iterrows()])
                losing_list = ", ".join([f"{r['Mã SKU']} ({r['Tên Sản Phẩm']})" for _, r in losing_df.iterrows()]) if len(losing_df) > 0 else "Không còn mã lỗ"
                st.markdown(f"""
                1. **Can thiệp 1 – Cắt bỏ chi phí gói dịch vụ thừa ($F_{{dịch\_vụ}}$):** Tắt gói *Voucher/Freeship Xtra ({f_dichvu:.1f}%)* đối với các SKU có biên lợi nhuận mỏng, giúp giảm tổng phí sàn từ **{f_san_total:.1f}%** xuống **{f_san_total - f_dichvu:.1f}%**, thu hồi ngay **+{save_step1:,.0f} VNĐ/tháng**.
                2. **Can thiệp 2 – Khóa trần chiết khấu theo ngưỡng Hòa vốn đơn vị ($d_{{max, i}}$):** Phát hiện **{len(losing_df)}/{len(df)} mã SKU** đang lỗ ròng gồm: **{losing_list}**, gây thâm hụt tổng cộng **-{save_step2:,.0f} VNĐ**. Yêu cầu kéo ngay tỷ lệ chiết khấu $d_i$ của {len(losing_df)} mã này về ngưỡng hòa vốn $d_{{max, i}}$ để cắt đứt khoản lỗ **+{save_step2:,.0f} VNĐ/tháng**.
                3. **Can thiệp 3 – Tối ưu hóa Hệ số phân bổ đơn hoàn ($\\frac{{R_i}}{{1 - R_i}}$):** Phát hiện **{len(high_return_df)} mã có tỷ lệ hoàn vượt ngưỡng (>12%)** gồm: *{high_ret_list}*, làm phát sinh tổng lỗ chìm đơn hoàn toàn shop là **{cost_return_alloc:,.0f} VNĐ**. Khi chuẩn hóa mô tả/kích cỡ để kéo tỷ lệ hoàn về mức chuẩn **8.0%**, shop sẽ thu hồi thêm **+{save_step3:,.0f} VNĐ/tháng**.
                
                🎯 **TỔNG KẾT HIỆU QUẢ TÁI CẤU TRÚC:** Giúp gian hàng đảo chiều từ **{total_net_profit:,.0f} VNĐ** sang mức Lợi nhuận ròng mới đạt **+{projected_new_profit:,.0f} VNĐ/tháng**!
                """)

        st.divider()
        st.subheader("💬 Hỏi - Đáp Trực Tiếp Cùng Cố Vấn AI CFO (Tương tác AI Thời gian thực)")
        user_question = st.text_input(
            "Nhập bất kỳ câu hỏi nào của bạn về gian hàng (VD: 'Tôi chỉ có 20 triệu vốn tuần tới thì nên nhập thêm mã nào và bỏ mã nào?'):",
            value="Trong các mã đang lỗ, có mã nào cứu được bằng cách tăng giá không hay phải bỏ hết?"
        )
        if st.button("🤖 Gửi Câu Hỏi Cho AI CFO"):
            if not gemini_api_key:
                st.error("⚠️ Vui lòng dán Gemini API Key của bạn vào ô ở thanh Menu bên trái để AI trực tiếp trả lời câu hỏi tự do này!")
            else:
                with st.spinner("🤖 AI CFO đang suy nghĩ và tính toán câu trả lời cho bạn..."):
                    try:
                        summary_data = df[[
                            "Mã SKU", "Tên Sản Phẩm", "Giá Niêm Yết P_i (VNĐ)", "Tỷ lệ Giảm giá d_i (%)", 
                            "Chiết Khấu Hòa Vốn Tối Đa d_max,i (%)", "Tỷ Lệ Hoàn Hàng R_i (%)", 
                            "Lợi Nhuận Ròng Đơn Vị π_i (VNĐ)", "Tổng Lợi Nhuận Ròng SKU (VNĐ)"
                        ]].to_dict(orient="records")
                        qa_prompt = f"""
                        Bạn là AI CFO. Dựa trên bảng số liệu thực tế của shop: {summary_data}.
                        Chủ shop vừa hỏi bạn câu hỏi sau: "{user_question}"
                        Hãy trả lời trực diện, trích dẫn đúng số liệu từng mã SKU trong bảng và đưa ra lời khuyên thực chiến nhất!
                        """
                        ans_text, model_used = call_gemini_smart(gemini_api_key, qa_prompt)
                        st.success(f"✅ **Trả lời từ Gemini AI (`{model_used}`):**")
                        st.markdown(ans_text)
                    except Exception as e:
                        st.error(f"Lỗi gọi API: {e}")

        st.divider()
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
                r["Giá Vốn Hàng Bán C_i (VNĐ)"] + f_hatang + ads_cost + 
                r["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"] + r["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
            )
            p_min_10pct = fixed_costs_sku / ((1.0 - d_cur / 100.0) * (1.0 - deduct_all)) if deduct_all < 1.0 else p_cur * 1.5
            
            reasons = []
            actions = []
            
            if pi_unit < 0:
                if d_max <= 0:
                    decision = "🔴 CẤP BÁO: TĂNG GIÁ GỐC HOẶC DỪNG BÁN"
                    reasons.append(f"Giá niêm yết ({p_cur:,.0f}đ) quá thấp, kể cả giảm 0% vẫn lỗ ({d_max:.1f}%)")
                    actions.append(f"1. Bắt buộc nâng Giá niêm yết từ {p_cur:,.0f}đ lên tối thiểu {p_min_10pct:,.0f}đ")
                else:
                    decision = "🟠 CẮT LỖ: HẠ VOUCHER & SỬA GIÁ NGAY"
                    reasons.append(f"Đang giảm giá {d_cur:.0f}% vượt quá trần hòa vốn (d_max = {d_max:.1f}%)")
                    actions.append(f"1. Hạ ngay tỷ lệ giảm giá từ {d_cur:.0f}% xuống dưới {max(0.0, d_max - 2.0):.1f}%")
                
                if f_dichvu > 0:
                    actions.append(f"2. TẮT gói Voucher/Freeship Xtra ({f_dichvu:.1f}%)")
                
                if ads_cost / net_price > 0.10:
                    reasons.append(f"Chi phí Ads quá đắt ({ads_cost:,.0f}đ)")
                    actions.append(f"3. TẮT QUẢNG CÁO hoặc giảm ngân sách Ads")
                    
                if ret_rate > 12.0:
                    reasons.append(f"Tỷ lệ bom/hoàn hàng quá cao ({ret_rate:.1f}%)")
                    actions.append(f"4. Sửa Bảng Size và hạn chế COD")
            else:
                margin_pct = (pi_unit / net_price) * 100.0
                if margin_pct < 8.0:
                    decision = "🟡 CẢNH BÁO: LÃI MỎNG - CẦN TỐI ƯU PHÍ"
                    reasons.append(f"Biên ròng mỏng ({margin_pct:.1f}%)")
                    actions.append(f"1. Không giảm giá quá {d_max:.1f}%; Bán combo để tiết kiệm chi phí.")
                else:
                    decision = "🟢 CHỦ LỰC: GIỮ NGUYÊN & ĐẨY MẠNH BÁN"
                    reasons.append(f"Kinh tế đơn vị rất tốt: Lãi ròng +{pi_unit:,.0f}đ/đơn")
                    actions.append(f"1. Giữ nguyên cấu hình; Dồn ngân sách Ads đẩy mạnh doanh số.")
                    
            action_rows.append({
                "Mã SKU": sku_code,
                "Tên Sản Phẩm": sku_name,
                "Trạng Thái Hiện Tại": f"Lỗ {pi_unit:,.0f}đ/đơn" if pi_unit < 0 else f"Lãi +{pi_unit:,.0f}đ/đơn",
                "Quyết Định Cho Chủ Shop": decision,
                "Nguyên Nhân Gốc Rễ (AI Chẩn Đoán)": " | ".join(reasons),
                "Chỉ Lệnh Hành Động Cụ Thể": " ⚡ ".join(actions)
            })
            
        df_action_plan = pd.DataFrame(action_rows)
        st.subheader("📋 Bảng Chỉ Lệnh Hành Động Chi Tiết Cho Từng Mã Sản Phẩm (SKU Action Plan)")
        st.dataframe(df_action_plan, use_container_width=True, height=400)
                
        st.divider()
        with st.expander(f"🔎 Xem trực tiếp Sheet 2: Nhật ký {total_orders_all:,} Đơn hàng Giao dịch Chi tiết (Raw Transaction Log)"):
            st.dataframe(raw_df if raw_df is not None else df_raw_default, use_container_width=True)

with tab3:
    st.subheader("⚡ Phân hệ 4A: Kiểm toán Nhanh Đề Nghị Khuyến Mãi (Tự Động Đồng Bộ SKU Từ File Excel)")
    st.markdown("Khi sàn TMĐT gửi lời mời tham gia chiến dịch Flash Sale, chủ shop có thể **chọn trực tiếp Mã SKU từ file Excel vừa tải lên** (hoặc tự nhập thông số sản phẩm mới) để kiểm toán lãi/lỗ tức thì và lưu cập nhật vào danh mục:")
    
    c_in1, c_in2 = st.columns([1.0, 1.3])
    with c_in1:
        st.markdown("#### 1. Chọn Sản phẩm / Mã SKU hoặc Nhập mới:")
        if df is not None:
            sku_options = [f"{r['Mã SKU']} - {r['Tên Sản Phẩm']}" for _, r in df.iterrows()] + ["➕ Nhập sản phẩm mới bên ngoài (Tự gõ thông số)"]
            selected_option = st.selectbox("Chọn Sản phẩm / Mã SKU từ File đã tải lên:", sku_options)
            
            if selected_option != "➕ Nhập sản phẩm mới bên ngoài (Tự gõ thông số)":
                chosen_code = selected_option.split(" - ")[0]
                sku_row = df[df["Mã SKU"] == chosen_code].iloc[0]
                default_name = f"{sku_row['Tên Sản Phẩm']} ({sku_row['Mã SKU']})"
                default_p = int(sku_row["Giá Niêm Yết P_i (VNĐ)"])
                default_d = float(sku_row["Tỷ lệ Giảm giá d_i (%)"])
                default_c = int(sku_row["Giá Vốn Hàng Bán C_i (VNĐ)"])
                default_ads_pack_ret = int(round(
                    sku_row["Chi Phí Ads Phân Bổ C_ads,i (VNĐ/đơn)"] + 
                    sku_row["Chi Phí Đóng Gói C_pack,i (VNĐ/đơn)"] + 
                    sku_row["Chi Phí Hoàn Phân Bổ hoàn_i (VNĐ/đơn)"]
                ))
                manual_sku_name = default_name
                st.caption(f"✅ Đã tự động nạp thông số hiện hành của **{default_name}**.")
            else:
                manual_sku_name = st.text_input("Nhập tên sản phẩm mới:", value="", placeholder="Gõ tên sản phẩm cần kiểm tra...")
                default_p, default_d, default_c, default_ads_pack_ret = 0, 0.0, 0, 0
                chosen_code = "CUSTOM"
        else:
            st.info("⏳ Bạn chưa tải file Excel ở trên nên các thông số đang ở trạng thái 0. Hãy tải file Excel lên để chọn SKU hoặc tự nhập thông số vào các ô bên dưới:")
            manual_sku_name = st.text_input("Tên sản phẩm / Mã SKU kiểm tra:", value="", placeholder="Chưa có dữ liệu (Hãy tải file hoặc tự gõ tên SKU)...")
            default_p, default_d, default_c, default_ads_pack_ret = 0, 0.0, 0, 0
            chosen_code = "NO_FILE"
            
        manual_p_i = st.number_input("Giá niêm yết gốc P_i (VNĐ):", min_value=0, value=default_p, step=5000, key=f"p_{chosen_code}")
        manual_d_i = st.slider("Mức giảm Flash Sale sàn đề nghị d_i (%):", 0.0, 50.0, default_d, 1.0, key=f"d_{chosen_code}")
        
        manual_net_price_preview = manual_p_i * (1.0 - manual_d_i / 100.0)
        st.info(f"💰 **Giá bán thực thu (Sau khi giảm {manual_d_i:.1f}%):** **{manual_net_price_preview:,.0f} VNĐ**")
        
        manual_cogs = st.number_input("Giá vốn sản phẩm C_i của bạn (VNĐ):", min_value=0, value=default_c, step=2000, key=f"c_{chosen_code}")
        manual_ads_pack = st.number_input("Chi phí Ads + Đóng gói + Hoàn phân bổ dự kiến (VNĐ/đơn):", min_value=0, value=default_ads_pack_ret, step=1000, key=f"ads_{chosen_code}")

        # Nút lưu thông số vừa chỉnh ở Phân hệ 4A vào thẳng bảng dữ liệu chính để Phân hệ 4B (Gemini AI) đọc được
        if df is not None and chosen_code not in ["CUSTOM", "NO_FILE"]:
            st.markdown("##### 🔄 Đồng bộ thông số sang Phân hệ 1, 2, 3 & AI CFO (4B):")
            col_btn1, col_btn2 = st.columns(2)
            with col_btn1:
                if st.button("💾 Lưu mức giá này vào Danh mục", use_container_width=True):
                    st.session_state["sku_overrides"][chosen_code] = {
                        "P_i": manual_p_i,
                        "d_i": manual_d_i,
                        "C_i": manual_cogs
                    }
                    st.rerun()
            with col_btn2:
                if st.button("🔄 Khôi phục gốc Excel", use_container_width=True):
                    st.session_state["sku_overrides"] = {}
                    st.rerun()
        
    with c_in2:
        st.markdown("#### 2. Kết quả Kiểm toán Kinh tế Đơn vị Tức thì:")
        if manual_p_i <= 0:
            m_col1, m_col2 = st.columns(2)
            m_col1.metric("Giá bán thực thu sau giảm:", "0 VNĐ", "0.0% từ 0 đ")
            m_col2.metric("Lợi nhuận ròng đơn vị (π_i):", "0 VNĐ/đơn", "Ngưỡng giảm tối đa d_max: 0.00%")
            st.info("⏳ **Đang chờ dữ liệu:** Hiện tại chưa có thông số sản phẩm (Giá niêm yết = 0 VNĐ). Vui lòng tải File Đối soát (.xlsx / .csv) ở phía trên để tự động nạp danh sách SKU, hoặc tự nhập Giá niêm yết và Giá vốn ở cột bên trái để bắt đầu kiểm toán.")
        else:
            manual_net_price = manual_p_i * (1.0 - manual_d_i / 100.0)
            manual_platform_cut = manual_net_price * rate_san_thue + f_hatang
            manual_unit_profit = manual_net_price - manual_cogs - manual_platform_cut - manual_ads_pack
            manual_d_max = (1.0 - ((manual_cogs + f_hatang + manual_ads_pack) / (manual_p_i * (1.0 - rate_san_thue)))) * 100.0
            
            display_sku_label = manual_sku_name if manual_sku_name.strip() != "" else "Sản phẩm nhập thủ công"
            
            m_col1, m_col2 = st.columns(2)
            m_col1.metric("Giá bán thực thu sau giảm:", f"{manual_net_price:,.0f} VNĐ", f"Giảm {manual_d_i:.1f}% từ {manual_p_i:,.0f} đ")
            m_col2.metric("Lợi nhuận ròng đơn vị (π_i):", f"{manual_unit_profit:,.0f} VNĐ/đơn", f"Ngưỡng giảm tối đa d_max: {manual_d_max:.2f}%")
            
            st.success("✅ **BẢNG GIẢI PHẪU CHI TIẾT ĐƠN HÀNG KHUYẾN MÃI:**")
            st.markdown(f"""
            * **Sản phẩm đang kiểm tra:** `{display_sku_label}`
            * **Giá niêm yết gốc ($P_i$):** ${manual_p_i:,.0f}\\text{{ đ}}$ | **Mức giảm đề nghị ($d_i$):** ${manual_d_i:.1f}\\%$ $\\rightarrow$ **Giá thực thu:** ${manual_net_price:,.0f}\\text{{ đ}}$.
            * **Khấu trừ sàn & thuế ({f_san_total + tax_t:.1f}% + {f_hatang:,.0f}đ):** $-{manual_platform_cut:,.0f}\\text{{ đ/đơn}}$.
            * **Giá vốn ($C_i$) & Chi phí vận hành/hoàn hàng:** $-{manual_cogs:,.0f}\\text{{ đ}} - {manual_ads_pack:,.0f}\\text{{ đ}} = -{manual_cogs + manual_ads_pack:,.0f}\\text{{ đ/đơn}}$.
            * **Lợi nhuận ròng đơn vị ($\\pi_i$):** ${manual_net_price:,.0f} - {manual_cogs:,.0f} - {manual_platform_cut:,.0f} - {manual_ads_pack:,.0f} = \\mathbf{{{manual_unit_profit:,.0f}\\text{{ VNĐ/đơn}}}}$.
            * **Ngưỡng chiết khấu hòa vốn tối đa ($d_{{max}}$):** $\\mathbf{{{manual_d_max:.2f}\\%}}$.
            """)
            
            if manual_unit_profit < 0:
                st.error(f"🚨 **KẾT LUẬN TỪ AI CFO: TỪ CHỐI THAM GIA!** Mức giảm đề nghị **{manual_d_i:.1f}%** vượt quá ngưỡng hòa vốn tối đa ($d_{{max}} = {manual_d_max:.2f}\\%$), làm bạn lỗ **{abs(manual_unit_profit):,.0f} VNĐ** trên mỗi đơn bán ra!")
            else:
                st.success(f"🎉 **KẾT LUẬN TỪ AI CFO: NÊN BẤM THAM GIA NGAY!** Mức giảm **{manual_d_i:.1f}%** nằm trong ngưỡng an toàn ($d_{{max}} = {manual_d_max:.2f}\\%$), giúp bạn bỏ túi lãi ròng **+{manual_unit_profit:,.0f} VNĐ/đơn**!")