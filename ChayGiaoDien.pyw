# Phần mềm xử lý PDF - BY VIỆT. Mở file này để chạy (.pyw: không hiện cửa sổ cmd đen).
import os
import sys
import subprocess

# pythonw.exe không có console -> sys.stdout/stderr = None, khiến print() lỗi.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")


# --- 1. TỰ ĐỘNG CÀI ĐẶT THƯ VIỆN THIẾU ---
def ensure_packages():
    packages = {
        'pymupdf': 'pymupdf',
        'pytesseract': 'pytesseract',
        'pillow': 'PIL',
        'customtkinter': 'customtkinter'
    }
    for pkg, imp in packages.items():
        try:
            __import__(imp)
        except ImportError:
            print(f"[*] Đang tự động tải và cài đặt thư viện: {pkg} ...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", pkg, "--quiet"])


ensure_packages()
# ----------------------------------------

import io
import re
import json
import time
import queue
import shutil
import threading
import unicodedata
import tkinter as tk
from tkinter import filedialog, messagebox
import pymupdf as fitz
import pytesseract
from PIL import Image
import customtkinter as ctk

# --- 2. KIỂM TRA PHẦN MỀM TESSERACT-OCR ---
TESSERACT_PATH = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

# Nếu có Tesseract thì gắn đường dẫn ngay (không thoát chương trình ở cấp module,
# để file này import được từ giao diện GUI mà không bị tắt đột ngột).
if os.path.exists(TESSERACT_PATH):
    pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH


def kiem_tra_tesseract():
    """Trả về True nếu đã cài Tesseract-OCR, ngược lại in hướng dẫn và trả về False."""
    if os.path.exists(TESSERACT_PATH):
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH
        return True
    print("\n" + "="*60)
    print(" [!] LỖI: CHƯA CÀI ĐẶT PHẦN MỀM NHẬN DIỆN CHỮ TESSERACT-OCR")
    print("="*60)
    print("Máy tính của bạn chưa có bộ đọc chữ Tesseract.")
    print("Vui lòng tải và cài đặt theo link sau:")
    print("-> Link tải: https://github.com/UB-Mannheim/tesseract/wiki")
    print("\n*LƯU Ý QUAN TRỌNG KHI CÀI ĐẶT:")
    print("  Khi đến bước chọn thành phần (Choose Components),")
    print("  hãy bấm dấu [+] ở mục 'Additional language data (download)'")
    print("  và TICK CHỌN 'Vietnamese' để máy đọc được tiếng Việt nhé!")
    print("="*60 + "\n")
    return False

# CHẤT LƯỢNG NÉN ẢNH TRONG PDF (0-100, càng thấp file càng nhẹ)
# 50 = nén sâu, chữ vẫn đọc được, dung lượng nhẹ hơn nữa
JPEG_QUALITY = 50

# THỜI GIAN GIỮA MỖI LẦN TỰ ĐỘNG KIỂM TRA THƯ MỤC ĐẦU VÀO (GIÂY)
WATCH_INTERVAL_SECONDS = 3

def is_xoa_dangky_bien_phap(full_text):
    """Nhận diện 'Phiếu yêu cầu xóa đăng ký biện pháp bảo đảm' (xóa thế chấp ngân hàng).
    Kiểm tra 2 cụm từ RIÊNG LẺ (không đòi liền nhau) vì tiêu đề hay bị OCR/layout 2 cột
    cắt rời 'biện pháp' và 'bảo đảm' ra 2 dòng khác nhau."""
    has_xoa_dangky = re.search(r'x[oóòỏõ]a\s*đ[aăâ]ng\s*k[yý]', full_text, re.IGNORECASE)
    has_bien_phap = re.search(r'bi[eệê]n\s*ph[aáà]p', full_text, re.IGNORECASE)
    has_bao_dam = re.search(r'b[aả]o\s*[đd][aả]m', full_text, re.IGNORECASE)
    return bool(has_xoa_dangky and (has_bien_phap or has_bao_dam))


def extract_phat_hanh_number(full_text, so_luong_so):
    """Lấy số GCN đầu tiên được liệt kê (dùng cho phiếu xóa đăng ký biện pháp bảo đảm -
    không có 'Mã hồ sơ'). Tài liệu ghi số này theo 2 kiểu câu chữ khác nhau:
    'Số phát hành: BN 589373' hoặc 'Giấy chứng nhận QSDĐ số BG 623746'."""
    match = re.search(r'ph[aá]t\s*h[aà]nh[:.\s]*([A-ZĐ]{1,3}\s*\d{5,8})', full_text, re.IGNORECASE)
    if not match:
        match = re.search(
            r'gi[aấ]y\s*ch[uứ]ng\s*nh[aậ]n[^\n]{0,40}?s[oố][:.\s]*([A-ZĐ]{1,3}\s*\d{5,8})',
            full_text, re.IGNORECASE
        )
    if not match:
        return None
    raw = re.sub(r'[\s.\-:]', '', match.group(1).upper())
    return raw[-so_luong_so:] if len(raw) >= so_luong_so else raw


def extract_ma_ho_so_tail(full_text, so_luong_so, fallback):
    """Trích số định danh từ MÃ HỒ SƠ dạng H15.50.05.12-260924-1325 -> lấy nhóm số cuối
    (phần sau cụm 6 số ngày tháng). Dùng cho mọi loại phiếu/biên bản có mã hồ sơ, kể cả khi
    nhãn ghi là 'Mã hồ sơ', 'mã số hồ sơ' hay 'hồ sơ số'. fallback dùng khi không tìm thấy."""
    # 1) Ưu tiên tìm theo nhãn (Mã/Mã số/hồ sơ số)
    label = re.search(
        r'(?:m[aã]\s*(?:s[oố]\s*)?h[oồ]\s*s[oơ]|h[oồ]\s*s[oơ]\s*s[oố])'
        r'[^A-Za-z0-9]{0,6}([A-Za-z0-9.\-/_]+)',
        full_text, re.IGNORECASE)
    if label:
        id_match = re.search(r'\d{6}[^\d]*(\d{3,4})', label.group(1))
        if id_match:
            return id_match.group(1)[-so_luong_so:]

    # 2) Dự phòng: tìm mã hồ sơ đầu tiên trong toàn văn (6 số ngày tháng - nhóm 3/4 số)
    code = re.search(r'\d{6}\s*[-.]\s*(\d{3,4})', full_text)
    if code:
        return code.group(1)[-so_luong_so:]

    # 3) Không thấy mã hồ sơ -> dùng số dự phòng (số GCN đã bắt được)
    return fallback[-so_luong_so:] if len(fallback) >= so_luong_so else fallback


def extract_serial_number_3so(pdf_path):
    """[CHẾ ĐỘ 3 SỐ] Đọc các trang của PDF và tìm số phát hành bằng Tesseract"""
    try:
        doc = fitz.open(pdf_path)

        # Lặp qua tối đa 10 trang đầu
        max_pages = min(len(doc), 10)
        full_text = ""
        first_raw_number = None

        # ĐỌC HẾT TOÀN BỘ TRANG TRƯỚC (không dừng sớm), để việc phân loại
        # phiếu/bìa đỏ bên dưới luôn dựa trên đầy đủ nội dung, tránh đọc nhầm
        # khi từ khóa phân loại nằm ở trang sau trang chứa mã số.
        for page_num in range(max_pages):
            page = doc.load_page(page_num)

            # Tăng chất lượng ảnh lên một chút để Tesseract dễ đọc hơn
            pix = page.get_pixmap(matrix=fitz.Matrix(2.5, 2.5))
            img_data = pix.tobytes("png")
            img = Image.open(io.BytesIO(img_data))

            # Sử dụng OCR Tesseract (Dùng cả tiếng Việt và Anh)
            try:
                text = pytesseract.image_to_string(img, lang='vie+eng')
            except:
                text = pytesseract.image_to_string(img, lang='eng')

            full_text += f"\n--- NỘI DUNG TRANG {page_num} ---\n{text}\n"

            if first_raw_number is None:
                # BỘ LỌC CHÍNH XÁC
                keyword_regex = r'(?:ph[aàeé]t\s*h[aàeé]nh|GCN|hanh|S[oó06]?\s*ph[aàeé]t|đ[aấ]t\s*s[oốô]).*?(?<![A-ZĐ])([A-ZĐ]{1,2}\s*[-.:]?\s*\d{5,8}|\b\d{6,8}\b)'
                match = re.search(keyword_regex, text, re.IGNORECASE)

                # BỘ LỌC PHỤ
                if not match:
                    # (?<![A-ZĐ]) đảm bảo không lấy chữ nằm cuối một từ viết hoa (tránh bắt nhầm CCCD thành CD)
                    match = re.search(r'(?<![A-ZĐ])([A-ZĐ]{1,2}\s*[-.:]?\s*\d{5,8})\b', text)

                # BỘ LỌC RIÊNG CHO SỐ GCN DẠNG 'DĐ' (OCR hay đọc nhầm Đ thành 0/O,
                # phá vỡ 2 mẫu regex trên vì thiếu đủ 5-8 chữ số liền sau prefix)
                if not match:
                    match = re.search(r'\b(D[BOĐ08]\s*[-.:]?\s*\d{6,8})\b', text, re.IGNORECASE)

                if match:
                    first_raw_number = match.group(1).upper()

        doc.close()

        # Phiếu xóa đăng ký biện pháp bảo đảm (xóa thế chấp ngân hàng): không có
        # 'Mã hồ sơ', lấy số từ dòng 'phát hành: BN xxxxxx' của GCN đầu tiên liệt kê.
        if is_xoa_dangky_bien_phap(full_text):
            so_hieu = extract_phat_hanh_number(full_text, 3)
            return so_hieu, True, full_text

        if first_raw_number is None:
            return None, False, full_text

        raw_number = first_raw_number

        # Sửa lỗi OCR chỉ ở ĐẦU mã số
        raw_number = re.sub(r'^(ĐB|DB|DO|D0)', 'DĐ', raw_number)
        raw_number = re.sub(r'^(A\||AT)', 'AI', raw_number)

        # Làm sạch
        clean_number = re.sub(r'[\s.\-:]', '', raw_number)

        # Phân loại thông minh: Phiếu (+) vs Bìa đỏ (không +) - dựa trên TOÀN BỘ nội dung
        is_phieu = False

        # Các từ khóa CỦA PHIẾU (chắc chắn là phiếu, lấy số từ mã hồ sơ, thêm dấu +)
        keywords_phieu = r'(phi[eế]u\s*th[aẩảâáàam]+\s*tra|phi[eế]u\s*chuy[eể]n\s*th[oô]ng\s*tin|phi[eế]u\s*y[eê]u\s*c[aầ]u|bi[eế]n\s*đ[oộ]ng|bi[eê]n\s*b[aả]n)'
        # Các từ khóa CỦA BÌA ĐỎ (chắc chắn là bìa)
        keywords_bia = r'(gi[aấ]y\s*ch[uứ]ng\s*nh[aậ]n\s*quy[eề]n\s*s[uử]\s*d[uụ]ng\s*đ[aấ]t)'

        if re.search(keywords_phieu, full_text, re.IGNORECASE):
            # Đã chắc chắn là phiếu (tiêu đề/nội dung có từ khóa phiếu) -> giữ nguyên.
            # KHÔNG dùng cụm 'giấy chứng nhận quyền sử dụng đất' để ghi đè về bìa đỏ nữa,
            # vì phiếu thẩm tra/thẩm định nào cũng nhắc tới cụm này (đang cấp GCN).
            is_phieu = True
        elif re.search(keywords_bia, full_text, re.IGNORECASE):
            is_phieu = False

        if is_phieu:
            # Phiếu (+): lấy số từ MÃ HỒ SƠ, KHÔNG lấy số GCN/bìa
            clean_number = extract_ma_ho_so_tail(full_text, 3, clean_number)
        else:
            # Bìa đỏ: Chỉ lấy 3 con số cuối cùng của mã số GCN
            clean_number = clean_number[-3:] if len(clean_number) >= 3 else clean_number

        return clean_number, is_phieu, full_text
    except Exception as e:
        print(f"Lỗi khi đọc file {os.path.basename(pdf_path)}: {e}")
        return None, False, ""

def extract_serial_number_4so(pdf_path):
    """[CHẾ ĐỘ 4 SỐ] Đọc các trang của PDF và tìm số phát hành bằng Tesseract"""
    try:
        doc = fitz.open(pdf_path)

        # Lặp qua tối đa 10 trang đầu
        max_pages = min(len(doc), 10)
        full_text = ""
        first_raw_number = None

        # ĐỌC HẾT TOÀN BỘ TRANG TRƯỚC (không dừng sớm), để việc phân loại
        # phiếu/bìa đỏ bên dưới luôn dựa trên đầy đủ nội dung. Trước đây hàm
        # return ngay khi gặp mã số đầu tiên, nên nếu từ khóa "phiếu thẩm tra"
        # nằm ở trang sau thì bị bỏ sót -> nhận nhầm phiếu thành bìa đỏ và lấy
        # nhầm "số phát hành" thay vì "mã hồ sơ".
        for page_num in range(max_pages):
            page = doc.load_page(page_num)

            # Tăng chất lượng ảnh lên một chút để Tesseract dễ đọc hơn
            pix = page.get_pixmap(matrix=fitz.Matrix(2.5, 2.5))
            img_data = pix.tobytes("png")
            img = Image.open(io.BytesIO(img_data))

            # Sử dụng OCR Tesseract (Dùng cả tiếng Việt và Anh)
            try:
                text = pytesseract.image_to_string(img, lang='vie+eng')
            except:
                text = pytesseract.image_to_string(img, lang='eng')

            full_text += f"\n--- NỘI DUNG TRANG {page_num} ---\n{text}\n"

            if first_raw_number is None:
                # BỘ LỌC CHÍNH XÁC
                keyword_regex = r'(?:ph[aàeé]t\s*h[aàeé]nh|GCN|hanh|S[oó06]?\s*ph[aàeé]t|đ[aấ]t\s*s[oốô]).*?(?<![A-ZĐ])([A-ZĐ]{1,2}\s*[-.:]?\s*\d{5,8}|\b\d{6,8}\b)'
                match = re.search(keyword_regex, text, re.IGNORECASE)

                # BỘ LỌC PHỤ
                if not match:
                    # (?<![A-ZĐ]) đảm bảo không lấy chữ nằm cuối một từ viết hoa (tránh bắt nhầm CCCD thành CD)
                    match = re.search(r'(?<![A-ZĐ])([A-ZĐ]{1,2}\s*[-.:]?\s*\d{5,8})\b', text)

                # BỘ LỌC RIÊNG CHO SỐ GCN DẠNG 'DĐ' (OCR hay đọc nhầm Đ thành 0/O,
                # phá vỡ 2 mẫu regex trên vì thiếu đủ 5-8 chữ số liền sau prefix)
                if not match:
                    match = re.search(r'\b(D[BOĐ08]\s*[-.:]?\s*\d{6,8})\b', text, re.IGNORECASE)

                if match:
                    first_raw_number = match.group(1).upper()

        doc.close()

        # Phiếu xóa đăng ký biện pháp bảo đảm (xóa thế chấp ngân hàng): không có
        # 'Mã hồ sơ', lấy số từ dòng 'phát hành: BN xxxxxx' của GCN đầu tiên liệt kê.
        if is_xoa_dangky_bien_phap(full_text):
            so_hieu = extract_phat_hanh_number(full_text, 4)
            return so_hieu, True, full_text

        if first_raw_number is None:
            return None, False, full_text

        raw_number = first_raw_number

        # Sửa lỗi OCR chỉ ở ĐẦU mã số
        raw_number = re.sub(r'^(ĐB|DB|DO|D0)', 'DĐ', raw_number)
        raw_number = re.sub(r'^(A\||AT)', 'AI', raw_number)

        # Làm sạch
        clean_number = re.sub(r'[\s.\-:]', '', raw_number)

        # Phân loại thông minh: Phiếu (+) vs Bìa đỏ (không +) - dựa trên TOÀN BỘ nội dung
        is_phieu = False

        # Các từ khóa CỦA PHIẾU (chắc chắn là phiếu, lấy số từ mã hồ sơ, thêm dấu +)
        keywords_phieu = r'(phi[eế]u\s*th[aẩảâáàam]+\s*tra|phi[eế]u\s*chuy[eể]n\s*th[oô]ng\s*tin|phi[eế]u\s*y[eê]u\s*c[aầ]u|bi[eế]n\s*đ[oộ]ng|bi[eê]n\s*b[aả]n)'
        # Các từ khóa CỦA BÌA ĐỎ (chắc chắn là bìa)
        keywords_bia = r'(gi[aấ]y\s*ch[uứ]ng\s*nh[aậ]n\s*quy[eề]n\s*s[uử]\s*d[uụ]ng\s*đ[aấ]t)'

        if re.search(keywords_phieu, full_text, re.IGNORECASE):
            # Đã chắc chắn là phiếu (tiêu đề/nội dung có từ khóa phiếu) -> giữ nguyên.
            # KHÔNG dùng cụm 'giấy chứng nhận quyền sử dụng đất' để ghi đè về bìa đỏ nữa,
            # vì phiếu thẩm tra/thẩm định nào cũng nhắc tới cụm này (đang cấp GCN).
            is_phieu = True
        elif re.search(keywords_bia, full_text, re.IGNORECASE):
            is_phieu = False

        if is_phieu:
            # Phiếu (+): lấy số từ MÃ HỒ SƠ, KHÔNG lấy số GCN/bìa
            clean_number = extract_ma_ho_so_tail(full_text, 4, clean_number)
        else:
            # Bìa đỏ: Chỉ lấy 4 con số cuối cùng của mã số GCN
            clean_number = clean_number[-4:] if len(clean_number) >= 4 else clean_number

        return clean_number, is_phieu, full_text
    except Exception as e:
        print(f"Lỗi khi đọc file {os.path.basename(pdf_path)}: {e}")
        return None, False, ""

def process_and_flatten_pdf(input_path, output_path):
    """Chuyển file PDF sang định dạng chuẩn Microsoft Print to PDF"""
    doc = fitz.open(input_path)
    out_pdf = fitz.open()  # Tạo file PDF mới tinh

    # ÉP DÍNH toàn bộ chữ ký, mộc đỏ vào mặt giấy
    for page in doc:
        mat = fitz.Matrix(2.0, 2.0)
        pix = page.get_pixmap(matrix=mat)
        
        # Tạo tờ giấy mới chuẩn khổ Letter (8.5 x 11 inch) giống hệt Microsoft Print to PDF
        is_landscape = page.rect.width > page.rect.height
        if is_landscape:
            target_w, target_h = 792.0, 612.0  # 11 x 8.5 inch
        else:
            target_w, target_h = 612.0, 792.0  # 8.5 x 11 inch

        out_page = out_pdf.new_page(width=target_w, height=target_h)

        # Giả lập chức năng "Fit to printer margins" (Thu nhỏ ~93.73%)
        scale = min(target_w / page.rect.width, target_h / page.rect.height)
        new_w = page.rect.width * scale
        new_h = page.rect.height * scale

        # Giả lập chức năng "Auto-Center" (Canh giữa giấy)
        x0 = (target_w - new_w) / 2
        y0 = (target_h - new_h) / 2
        target_rect = fitz.Rect(x0, y0, x0 + new_w, y0 + new_h)

        # Nén ảnh sang JPEG trước khi nhúng (thay vì nhúng pixmap thô/Flate)
        # -> giảm dung lượng file PDF rất nhiều lần, vẫn giữ định dạng .pdf
        jpg_bytes = pix.tobytes("jpeg", jpg_quality=JPEG_QUALITY)
        out_page.insert_image(target_rect, stream=jpg_bytes)

    # Thêm Metadata để giả lập y hệt "Microsoft Print To PDF"
    now_date = fitz.get_pdf_now()
    metadata = {
        "producer": "Microsoft: Print To PDF",
        "creator": "",
        "title": "",
        "author": "",
        "subject": "",
        "creationDate": now_date,
        "modDate": now_date
    }
    out_pdf.set_metadata(metadata)

    # Lưu file mới ra lò (nén tối đa phần dữ liệu thừa/font/nội dung)
    out_pdf.save(output_path, garbage=4, deflate=True, deflate_images=True, deflate_fonts=True)
    out_pdf.close()
    doc.close()

def is_file_stable(path, wait_seconds=1.0):
    """Kiểm tra file đã ghi xong chưa (dung lượng không đổi sau X giây)
    -> tránh đọc file khi máy scan còn đang ghi dở gây lỗi/đọc sai."""
    try:
        size1 = os.path.getsize(path)
        time.sleep(wait_seconds)
        size2 = os.path.getsize(path)
        return size1 == size2 and size1 > 0
    except OSError:
        return False


def process_one_file(filename, input_dir, output_dir, log_dir, processed_dir, extract_serial_number):
    input_path = os.path.join(input_dir, filename)

    # BƯỚC 1: ĐỌC TÊN
    serial_number, is_phieu, ocr_text = extract_serial_number(input_path)

    if serial_number:
        suffix = "+" if is_phieu else ""
        new_filename = f"{serial_number}{suffix}.pdf"
    else:
        # Nếu không đọc được mã: Xuất LOG ra thư mục Loi_OCR và GIỮ NGUYÊN TÊN GỐC
        new_filename = filename
        with open(os.path.join(log_dir, f"LOG_LOI_{filename}.txt"), "w", encoding="utf-8") as f:
            f.write(ocr_text)
        print(f" [?] Lỗi đọc chữ: Không rõ mã số của '{filename}', sẽ giữ nguyên tên cũ!")

    output_path = os.path.join(output_dir, new_filename)

    # Đổi tên tự động nếu bị trùng file ở đầu ra
    if os.path.exists(output_path):
        base, ext = os.path.splitext(new_filename)
        count = 1
        while os.path.exists(os.path.join(output_dir, f"{base}_{count}{ext}")):
            count += 1
        output_path = os.path.join(output_dir, f"{base}_{count}{ext}")

    # BƯỚC 2: IN PDF & LƯU VÀO ĐẦU RA
    try:
        process_and_flatten_pdf(input_path, output_path)

        # Lưu bản ĐÃ CONVERT (không phải file scan thô) vào 'DaXuLy' để lục lại sau,
        # dùng đúng tên đã đổi (mã số) -> khớp với file thật đang nằm ở đầu ra.
        out_filename = os.path.basename(output_path)
        archive_path = os.path.join(processed_dir, out_filename)
        if os.path.exists(archive_path):
            base, ext = os.path.splitext(out_filename)
            count = 1
            while os.path.exists(os.path.join(processed_dir, f"{base}_{count}{ext}")):
                count += 1
            archive_path = os.path.join(processed_dir, f"{base}_{count}{ext}")
        shutil.copy2(output_path, archive_path)

        # Xong việc lưu bản đã convert -> không cần giữ file scan thô nữa, tránh đọc trùng lần sau
        os.remove(input_path)

        if serial_number:
            print(f" [+] THÀNH CÔNG: {filename} -> {os.path.basename(output_path)}")
        else:
            print(f" [+] ĐÃ IN PDF (Chưa đổi tên): {filename} -> {os.path.basename(output_path)}")
    except Exception as e:
        print(f" [!] LỖI KHI XỬ LÝ: {filename} -> {e}")


def process_one_file_giu_ten(filename, input_dir, output_dir, processed_dir):
    """Chế độ 3: chỉ ép phẳng + nén, KHÔNG OCR, KHÔNG đổi tên -> giữ nguyên tên file gốc."""
    input_path = os.path.join(input_dir, filename)
    output_path = os.path.join(output_dir, filename)

    # Đổi tên tự động nếu bị trùng file ở đầu ra (vẫn giữ tên gốc làm nền)
    if os.path.exists(output_path):
        base, ext = os.path.splitext(filename)
        count = 1
        while os.path.exists(os.path.join(output_dir, f"{base}_{count}{ext}")):
            count += 1
        output_path = os.path.join(output_dir, f"{base}_{count}{ext}")

    try:
        process_and_flatten_pdf(input_path, output_path)

        # Lưu bản ĐÃ CONVERT (không phải file scan thô) vào 'DaXuLy' để lục lại sau
        out_filename = os.path.basename(output_path)
        archive_path = os.path.join(processed_dir, out_filename)
        if os.path.exists(archive_path):
            base, ext = os.path.splitext(out_filename)
            count = 1
            while os.path.exists(os.path.join(processed_dir, f"{base}_{count}{ext}")):
                count += 1
            archive_path = os.path.join(processed_dir, f"{base}_{count}{ext}")
        shutil.copy2(output_path, archive_path)

        os.remove(input_path)

        print(f" [+] ĐÃ CONVERT (giữ nguyên tên): {filename} -> {os.path.basename(output_path)}")
    except Exception as e:
        print(f" [!] LỖI KHI XỬ LÝ: {filename} -> {e}")


# CHẾ ĐỘ TBXN: cú pháp tên file cố định
TEN_TBXN = "CHUACOGIAY_24343_{to}_{thua}_TBXN.pdf"

_DS_SO = r'(\d+(?:\s*(?:[,;+&]|v[aà])\s*\d+)*)'  # "113" hoặc "113, 114 và 115"
_NHAN_THUA = r'th[uử]a\s*đ[aấâ]t\s*s[oốô]\s*[:.]?\s*'
_RE_THUA_TO = re.compile(
    _NHAN_THUA + _DS_SO +
    r'[\s;,.]*(?:b\s*\)\s*)?t[oờơ]\s*b[aả]n\s*đ[oồô]\s*s[oốô]\s*[:.]?\s*' +
    _DS_SO + r'(?!\d|\s*[-/]\s*\d)', re.IGNORECASE)


def tach_to_thua(text):
    """Trả về danh sách (số tờ, số thửa). Trả về [] nếu không chắc chắn, để không đặt tên sai/thiếu."""
    text = unicodedata.normalize('NFC', text)
    matches = list(_RE_THUA_TO.finditer(text))
    # Có dòng 'Thửa đất số' nào không đọc trọn được -> coi như lỗi cả file
    if len(matches) != len(re.findall(_NHAN_THUA + r'\d', text, re.IGNORECASE)):
        return []
    pairs = []
    for m in matches:
        ds_thua = re.findall(r'\d+', m.group(1))
        ds_to = re.findall(r'\d+', m.group(2))
        if len(ds_thua) > 1 and len(ds_to) > 1:
            return []  # nhiều tờ + nhiều thửa: không biết thửa nào thuộc tờ nào
        for to in ds_to:
            for thua in ds_thua:
                if (to, thua) not in pairs:
                    pairs.append((to, thua))
    return pairs


def extract_to_thua(pdf_path):
    """Đọc từng trang: ưu tiên lớp chữ có sẵn trong PDF, trang nào không có thì mới OCR.
    Trả về (danh sách (tờ, thửa), toàn văn)."""
    full_text = ""
    try:
        with fitz.open(pdf_path) as doc:
            for page in doc:
                text = page.get_text()
                if not re.search(_NHAN_THUA + r'\d', unicodedata.normalize('NFC', text), re.IGNORECASE):
                    pix = page.get_pixmap(matrix=fitz.Matrix(2.5, 2.5))
                    img = Image.open(io.BytesIO(pix.tobytes("png")))
                    try:
                        text = pytesseract.image_to_string(img, lang='vie+eng')
                    except pytesseract.TesseractError:
                        text = pytesseract.image_to_string(img, lang='eng')
                full_text += f"\n--- NỘI DUNG TRANG {page.number} ---\n{text}\n"
        return tach_to_thua(full_text), full_text
    except Exception as e:
        print(f"Lỗi khi đọc file {os.path.basename(pdf_path)}: {e}")
        return [], full_text


def duong_dan_khong_trung(folder, filename):
    """Thêm _1, _2... nếu tên đã tồn tại -> không ghi đè."""
    base, ext = os.path.splitext(filename)
    path = os.path.join(folder, filename)
    count = 1
    while os.path.exists(path):
        path = os.path.join(folder, f"{base}_{count}{ext}")
        count += 1
    return path


def process_one_file_tbxn(filename, input_dir, output_dir, log_dir, processed_dir):
    """Chế độ 4: đặt tên theo số tờ/số thửa. Mỗi cặp (tờ, thửa) ra 1 bản file."""
    input_path = os.path.join(input_dir, filename)
    pairs, ocr_text = extract_to_thua(input_path)

    if pairs:
        names = [TEN_TBXN.format(to=to, thua=thua) for to, thua in pairs]
    else:
        names = [filename]
        with open(os.path.join(log_dir, f"LOG_LOI_{filename}.txt"), "w", encoding="utf-8") as f:
            f.write(ocr_text)
        print(f" [?] Không đọc chắc chắn được số tờ/số thửa của '{filename}', sẽ giữ nguyên tên cũ!")

    try:
        first_output = None
        for name in names:
            output_path = duong_dan_khong_trung(output_dir, name)
            if first_output is None:
                process_and_flatten_pdf(input_path, output_path)
                first_output = output_path
            else:
                shutil.copy2(first_output, output_path)
            out_filename = os.path.basename(output_path)
            shutil.copy2(output_path, duong_dan_khong_trung(processed_dir, out_filename))
            print(f" [+] ĐÃ XUẤT: {filename} -> {out_filename}")

        # Chỉ xóa file scan gốc khi đã xuất đủ tất cả các bản
        os.remove(input_path)
    except Exception as e:
        print(f" [!] LỖI KHI XỬ LÝ: {filename} -> {e}")


# --- GIAO DIỆN ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_JSON = os.path.join(BASE_DIR, 'config.json')
CORRECTIONS_JSON = os.path.join(BASE_DIR, 'ocr_corrections.json')
ANSI_RE = re.compile(r'\x1b\[[0-9;]*m')

CLR_OK   = '#4ade80'
CLR_ERR  = '#f87171'
CLR_WARN = '#fbbf24'
CLR_INFO = '#93c5fd'
CLR_MUTED = '#6b7280'


class LogWriter:
    """Chuyển hướng stdout → queue để hiển thị trong log box."""
    def __init__(self, q):
        self._q = q

    def write(self, text):
        if text and text.strip():
            self._q.put(text)

    def flush(self):
        pass


def load_settings():
    data = {
        'input_dir':    os.path.join(BASE_DIR, 'DauVao'),
        'output_dir':   os.path.join(BASE_DIR, 'DauRa'),
        'mode':         '1',
        'jpeg_quality': JPEG_QUALITY,
    }
    if os.path.exists(CONFIG_JSON):
        try:
            with open(CONFIG_JSON, 'r', encoding='utf-8') as f:
                data.update(json.load(f))
        except Exception:
            pass
    return data


def save_settings(data):
    try:
        with open(CONFIG_JSON, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


_DEFAULT_CORRECTIONS = {"O": "0", "o": "0", "l": "1", "I": "1", "i": "1", "S": "5", "Z": "2"}


def load_corrections():
    if os.path.exists(CORRECTIONS_JSON):
        try:
            with open(CORRECTIONS_JSON, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return dict(_DEFAULT_CORRECTIONS)


def save_corrections(data):
    try:
        with open(CORRECTIONS_JSON, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.settings = load_settings()
        self.log_queue = queue.Queue()
        self.worker = None
        self.stop_event = threading.Event()
        self._stat_ok  = 0
        self._stat_err = 0
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Xử lý PDF — BY VIỆT")
        self.geometry("840x760")
        self.minsize(720, 620)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_header()
        self._build_tabs()
        self._init_log_tags()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(150, self._drain_log)

    # ── Header ────────────────────────────────────────────────────────────────
    def _build_header(self):
        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.grid(row=0, column=0, sticky="ew", padx=20, pady=(16, 4))
        hdr.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(hdr, text="PHẦN MỀM XỬ LÝ PDF",
                     font=ctk.CTkFont(size=22, weight="bold")).grid(
            row=0, column=0, sticky="w")

        stats_row = ctk.CTkFrame(hdr, fg_color="transparent")
        stats_row.grid(row=1, column=0, sticky="w", pady=(6, 0))

        self._ok_var  = tk.StringVar(value="0")
        self._err_var = tk.StringVar(value="0")

        self._stat_chip(stats_row, "Đã xử lý", self._ok_var,  CLR_OK ).pack(side="left", padx=(0, 8))
        self._stat_chip(stats_row, "Lỗi",      self._err_var, CLR_ERR).pack(side="left", padx=(0, 8))

        self._status_label = ctk.CTkLabel(stats_row, text="● Dừng",
                                          text_color=CLR_MUTED,
                                          font=ctk.CTkFont(size=13))
        self._status_label.pack(side="left", padx=(4, 0))

    def _stat_chip(self, parent, label, var, color):
        f = ctk.CTkFrame(parent, corner_radius=8)
        ctk.CTkLabel(f, textvariable=var, text_color=color,
                     font=ctk.CTkFont(size=18, weight="bold"),
                     width=38).pack(side="left", padx=(10, 4), pady=(4, 4))
        ctk.CTkLabel(f, text=label, text_color=CLR_MUTED,
                     font=ctk.CTkFont(size=11)).pack(side="left", padx=(0, 10), pady=(4, 4))
        return f

    # ── Tabs ──────────────────────────────────────────────────────────────────
    def _build_tabs(self):
        self._tabs = ctk.CTkTabview(self, anchor="nw")
        self._tabs.grid(row=1, column=0, sticky="nsew", padx=12, pady=(4, 12))
        self._tabs.add("⚡  Theo Dõi Tự Động")
        self._build_watch_tab(self._tabs.tab("⚡  Theo Dõi Tự Động"))

    # ── Tab 1 : Theo Dõi ──────────────────────────────────────────────────────
    def _build_watch_tab(self, tab):
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(5, weight=1)
        P = dict(padx=8, pady=(0, 10))

        # Thư mục đầu vào / đầu ra
        ff = ctk.CTkFrame(tab)
        ff.grid(row=0, column=0, sticky="ew", **P)
        ff.grid_columnconfigure(1, weight=1)
        for i, (lbl, attr, key, cmd) in enumerate([
            ("Thư mục ĐẦU VÀO:", 'in_entry',  'input_dir',  self._pick_input),
            ("Thư mục ĐẦU RA:",  'out_entry', 'output_dir', self._pick_output),
        ]):
            ctk.CTkLabel(ff, text=lbl, width=170, anchor="w").grid(
                row=i, column=0, padx=12, pady=10, sticky="w")
            e = ctk.CTkEntry(ff)
            e.grid(row=i, column=1, padx=6, pady=10, sticky="ew")
            e.insert(0, self.settings[key])
            setattr(self, attr, e)
            ctk.CTkButton(ff, text="Chọn...", width=80, command=cmd).grid(
                row=i, column=2, padx=12, pady=10)

        # Chế độ + mức nén
        mf = ctk.CTkFrame(tab)
        mf.grid(row=1, column=0, sticky="ew", **P)
        mf.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(mf, text="Chế độ xử lý:",
                     font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, padx=12, pady=(12, 4), sticky="w")
        self._mode_btn = ctk.CTkSegmentedButton(
            mf,
            values=["Lấy 3 số", "Lấy 4 số", "Giữ nguyên tên", "TBXN"],
            command=self._on_mode_change)
        self._mode_btn.grid(row=1, column=0, padx=12, pady=(0, 4), sticky="ew")
        self._mode_btn.set(
            {'1': "Lấy 3 số", '2': "Lấy 4 số", '3': "Giữ nguyên tên", '4': "TBXN"}[self.settings['mode']])

        self._mode_hint = ctk.CTkLabel(mf, text="", text_color=CLR_MUTED)
        self._mode_hint.grid(row=2, column=0, padx=12, pady=(0, 4), sticky="w")

        qr = ctk.CTkFrame(mf, fg_color="transparent")
        qr.grid(row=3, column=0, padx=12, pady=(0, 12), sticky="ew")
        qr.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(qr, text="Mức nén ảnh:").grid(row=0, column=0, sticky="w")
        self._q_label = ctk.CTkLabel(qr, text=str(self.settings['jpeg_quality']), width=36)
        self._q_label.grid(row=0, column=2, padx=(8, 0))
        self._q_slider = ctk.CTkSlider(qr, from_=20, to=95, number_of_steps=75,
                                       command=self._on_quality_change)
        self._q_slider.grid(row=0, column=1, padx=12, sticky="ew")
        self._q_slider.set(self.settings['jpeg_quality'])

        # Row 2: action buttons
        btn_row = ctk.CTkFrame(tab, fg_color="transparent")
        btn_row.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 8))
        btn_row.grid_columnconfigure(0, weight=1)

        self._start_btn = ctk.CTkButton(
            btn_row, text="▶  BẮT ĐẦU THEO DÕI", height=44,
            font=ctk.CTkFont(size=15, weight="bold"),
            command=self._toggle_watch)
        self._start_btn.grid(row=0, column=0, sticky="ew")
        self._btn_fg    = self._start_btn.cget("fg_color")
        self._btn_hover = self._start_btn.cget("hover_color")

        ctk.CTkButton(btn_row, text="🔍 Xem Trước Đổi Tên", width=170, height=44,
                      command=self._start_preview_rename).grid(row=0, column=1, padx=(8, 0))

        # Row 3: rename preview area
        pf = ctk.CTkFrame(tab)
        pf.grid(row=3, column=0, sticky="ew", padx=8, pady=(0, 6))
        pf.grid_columnconfigure(0, weight=1)

        ph = ctk.CTkFrame(pf, fg_color="transparent")
        ph.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 2))
        ph.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(ph, text="Xem Trước Đổi Tên",
                     font=ctk.CTkFont(weight="bold"),
                     text_color=CLR_INFO).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(ph, text="🔄 Làm mới", width=90,
                      command=self._start_preview_rename).grid(row=0, column=1, padx=(0, 6))
        ctk.CTkButton(ph, text="⚙ Từ điển", width=90,
                      command=self._open_corrections_editor).grid(row=0, column=2)

        self._preview_rename_box = ctk.CTkTextbox(
            pf, font=ctk.CTkFont(family="Consolas", size=11), height=90)
        self._preview_rename_box.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 6))
        self._preview_rename_box.configure(state="disabled")
        pr_tb = self._preview_rename_box._textbox
        for tag, color in [('ok', CLR_OK), ('err', CLR_ERR),
                           ('warn', CLR_WARN), ('info', CLR_INFO), ('muted', CLR_MUTED)]:
            pr_tb.tag_config(tag, foreground=color)
        self._pr_insert("Nhấn 🔍 Xem Trước để quét thư mục đầu vào…", 'muted')

        # Manual rename section
        mr = ctk.CTkFrame(pf, fg_color="transparent")
        mr.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 8))
        mr.grid_columnconfigure(1, weight=1)
        _grey = dict(fg_color=("gray70", "gray30"), hover_color=("gray60", "gray40"),
                     text_color=("black", "white"))
        ctk.CTkLabel(mr, text="Sửa thủ công:", width=100,
                     text_color=CLR_WARN).grid(row=0, column=0, columnspan=4, sticky="w",
                                               pady=(0, 4))
        ctk.CTkLabel(mr, text="File:", width=50).grid(row=1, column=0, sticky="w")
        self._manual_src = ctk.CTkEntry(mr, placeholder_text="tên file gốc (trong DauVao)")
        self._manual_src.grid(row=1, column=1, padx=(4, 4), sticky="ew")
        ctk.CTkButton(mr, text="Chọn…", width=70,
                      command=self._manual_pick_src, **_grey).grid(row=1, column=2)
        ctk.CTkLabel(mr, text="Tên mới:", width=70).grid(row=2, column=0, sticky="w",
                                                          pady=(4, 0))
        self._manual_dst = ctk.CTkEntry(mr, placeholder_text="tên đặt lại (không cần .pdf)")
        self._manual_dst.grid(row=2, column=1, padx=(4, 4), pady=(4, 0), sticky="ew")
        ctk.CTkButton(mr, text="✓ Đổi tên", width=90,
                      command=self._do_manual_rename).grid(row=2, column=2, pady=(4, 0))

        # Row 4: log header + clear button
        log_hdr = ctk.CTkFrame(tab, fg_color="transparent")
        log_hdr.grid(row=4, column=0, sticky="ew", padx=8, pady=(0, 2))
        log_hdr.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(log_hdr, text="📋 Nhật ký xử lý",
                     font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(log_hdr, text="🗑 Xóa log", width=90,
                      command=self._clear_log).grid(row=0, column=1)

        # Row 5: log box
        self._log_box = ctk.CTkTextbox(
            tab, font=ctk.CTkFont(family="Consolas", size=12))
        self._log_box.grid(row=5, column=0, sticky="nsew", padx=8, pady=(0, 4))
        self._log_box.configure(state="disabled")

        self._on_mode_change(self._mode_btn.get())


    # ── Watch tab: log init & drain ───────────────────────────────────────────
    def _init_log_tags(self):
        tb = self._log_box._textbox
        tb.tag_config('ok',   foreground=CLR_OK)
        tb.tag_config('err',  foreground=CLR_ERR)
        tb.tag_config('warn', foreground=CLR_WARN)
        tb.tag_config('info', foreground=CLR_INFO)

    def _drain_log(self):
        try:
            while True:
                msg = self.log_queue.get_nowait()
                self._write_watch_log(msg.rstrip('\n'))
        except queue.Empty:
            pass
        self.after(150, self._drain_log)

    def _write_watch_log(self, msg):
        clean = ANSI_RE.sub('', msg)
        if '[+]' in clean:
            tag = 'ok'
            if any(k in clean for k in ('THÀNH CÔNG', 'ĐÃ CONVERT', 'ĐÃ IN PDF', 'ĐÃ XUẤT')):
                self._stat_ok += 1
                self._ok_var.set(str(self._stat_ok))
        elif '[!]' in clean:
            tag = 'err'
            self._stat_err += 1
            self._err_var.set(str(self._stat_err))
        elif '[?]' in clean:
            tag = 'warn'
        else:
            tag = 'info'
        tb = self._log_box._textbox
        tb.configure(state='normal')
        tb.insert('end', clean + '\n', tag)
        tb.see('end')
        tb.configure(state='disabled')

    # ── Watch tab: events ─────────────────────────────────────────────────────
    def _pick_input(self):
        d = filedialog.askdirectory(title="Chọn thư mục đầu vào")
        if d:
            self.in_entry.delete(0, "end")
            self.in_entry.insert(0, d)

    def _pick_output(self):
        d = filedialog.askdirectory(title="Chọn thư mục đầu ra")
        if d:
            self.out_entry.delete(0, "end")
            self.out_entry.insert(0, d)

    def _on_mode_change(self, _v):
        hints = {
            '1': "OCR đọc mã số, lấy 3 số cuối để đặt tên file.",
            '2': "OCR đọc mã số, lấy 4 số cuối để đặt tên file.",
            '3': "Chỉ nén + ép phẳng chữ ký/mộc đỏ, giữ nguyên tên file (không OCR).",
            '4': "Đặt tên CHUACOGIAY_24343_SỐ TỜ_SỐ THỬA_TBXN, nhiều thửa thì nhân bản file.",
        }
        self._mode_hint.configure(text=hints[self._current_mode()])

    def _on_quality_change(self, value):
        self._q_label.configure(text=str(int(value)))

    def _current_mode(self):
        return {"Lấy 3 số": '1', "Lấy 4 số": '2', "Giữ nguyên tên": '3', "TBXN": '4'}[self._mode_btn.get()]

    # ── Watch control ─────────────────────────────────────────────────────────
    def _toggle_watch(self):
        if self.worker and self.worker.is_alive():
            self.stop_event.set()
            self._start_btn.configure(text="Đang dừng…", state="disabled")
        else:
            self._start_watch()

    def _start_watch(self):
        input_dir  = self.in_entry.get().strip()
        output_dir = self.out_entry.get().strip()
        mode       = self._current_mode()
        quality    = int(self._q_slider.get())

        if mode in ('1', '2', '4') and not kiem_tra_tesseract():
            messagebox.showerror(
                "Thiếu Tesseract-OCR",
                "Chế độ đọc mã số cần cài Tesseract-OCR.\n\n"
                "Tải tại: https://github.com/UB-Mannheim/tesseract/wiki\n"
                "Nhớ tick 'Vietnamese' khi cài.\n\n"
                "Hoặc dùng chế độ 'Giữ nguyên tên' (không cần OCR).")
            return
        if not input_dir:
            messagebox.showwarning("Thiếu thư mục", "Hãy chọn thư mục đầu vào.")
            return

        self.settings = {'input_dir': input_dir, 'output_dir': output_dir,
                         'mode': mode, 'jpeg_quality': quality}
        save_settings(self.settings)
        global JPEG_QUALITY
        JPEG_QUALITY = quality

        self.stop_event.clear()
        self._set_running(True)
        self.worker = threading.Thread(
            target=self._watch_loop,
            args=(input_dir, output_dir, mode), daemon=True)
        self.worker.start()

    def _set_running(self, running):
        if running:
            self._start_btn.configure(
                text="■  DỪNG THEO DÕI", state="normal",
                fg_color=("#c0392b", "#922b21"), hover_color="#7b241c")
            self._status_label.configure(text="● Đang chạy", text_color=CLR_OK)
            for w in (self.in_entry, self.out_entry, self._mode_btn, self._q_slider):
                w.configure(state="disabled")
        else:
            self._start_btn.configure(
                text="▶  BẮT ĐẦU THEO DÕI", state="normal",
                fg_color=self._btn_fg, hover_color=self._btn_hover)
            self._status_label.configure(text="● Dừng", text_color=CLR_MUTED)
            for w in (self.in_entry, self.out_entry, self._mode_btn, self._q_slider):
                w.configure(state="normal")

    def _watch_loop(self, input_dir, output_dir, mode):
        old_stdout = sys.stdout
        sys.stdout = LogWriter(self.log_queue)
        try:
            log_dir       = os.path.join(BASE_DIR, 'Loi_OCR')
            processed_dir = os.path.join(input_dir, 'DaXuLy')
            for d in (input_dir, output_dir, log_dir, processed_dir):
                os.makedirs(d, exist_ok=True)

            extract = extract_serial_number_3so if mode == '1' \
                else extract_serial_number_4so
            print(f"Bắt đầu theo dõi: {input_dir}")
            print(f"Xuất kết quả ra : {output_dir}")

            while not self.stop_event.is_set():
                files = [f for f in os.listdir(input_dir)
                         if f.lower().endswith('.pdf')
                         and os.path.isfile(os.path.join(input_dir, f))]
                for filename in files:
                    if self.stop_event.is_set():
                        break
                    if not is_file_stable(os.path.join(input_dir, filename)):
                        continue
                    if mode == '4':
                        process_one_file_tbxn(
                            filename, input_dir, output_dir, log_dir, processed_dir)
                    elif mode == '3':
                        process_one_file_giu_ten(
                            filename, input_dir, output_dir, processed_dir)
                    else:
                        process_one_file(
                            filename, input_dir, output_dir,
                            log_dir, processed_dir, extract)
                self.stop_event.wait(WATCH_INTERVAL_SECONDS)

            print("Đã dừng theo dõi.")
        except Exception as e:
            print(f"LỖI: {e}")
        finally:
            sys.stdout = old_stdout
            self.after(0, lambda: self._set_running(False))

    # ── Log helpers ───────────────────────────────────────────────────────────
    def _clear_log(self):
        tb = self._log_box._textbox
        tb.configure(state='normal')
        tb.delete('1.0', 'end')
        tb.configure(state='disabled')

    def _pr_insert(self, msg, tag='info'):
        tb = self._preview_rename_box._textbox
        tb.configure(state='normal')
        tb.insert('end', msg + '\n', tag)
        tb.see('end')
        tb.configure(state='disabled')

    def _pr_clear(self):
        tb = self._preview_rename_box._textbox
        tb.configure(state='normal')
        tb.delete('1.0', 'end')
        tb.configure(state='disabled')

    # ── Rename preview ────────────────────────────────────────────────────────
    def _apply_corrections(self, serial):
        if not serial:
            return serial
        result = serial
        for wrong, right in load_corrections().items():
            result = result.replace(wrong, right)
        return result

    def _start_preview_rename(self):
        input_dir = self.in_entry.get().strip()
        mode = self._current_mode()

        self._pr_clear()
        if not input_dir or not os.path.isdir(input_dir):
            self._pr_insert("Thư mục đầu vào không hợp lệ.", 'err')
            return
        if mode == '3':
            self._pr_insert("Chế độ Giữ nguyên tên — không đổi tên file.", 'muted')
            return

        pdfs = sorted(f for f in os.listdir(input_dir) if f.lower().endswith('.pdf'))
        if not pdfs:
            self._pr_insert("Không có file PDF nào trong thư mục đầu vào.", 'warn')
            return

        self._pr_insert(f"Quét {len(pdfs)} file… (OCR mỗi file ~1-3 giây)", 'info')
        extract_fn = (extract_serial_number_3so if mode == '1'
                      else extract_serial_number_4so)

        def run():
            for filename in pdfs:
                path = os.path.join(input_dir, filename)
                try:
                    if mode == '4':
                        names = [TEN_TBXN.format(to=to, thua=thua)
                                 for to, thua in extract_to_thua(path)[0]]
                    else:
                        serial, is_phieu, _ = extract_fn(path)
                        serial = self._apply_corrections(serial)
                        names = [f"{serial}{'+' if is_phieu else ''}.pdf"] if serial else []
                    if names:
                        line, tag = f"  {filename}  →  {',  '.join(names)}", 'ok'
                    else:
                        line, tag = f"  {filename}  →  OCR thất bại (thêm vào Sửa thủ công)", 'err'
                except Exception as e:
                    line, tag = f"  {filename}  →  Lỗi: {e}", 'err'
                self.after(0, lambda l=line, t=tag: self._pr_insert(l, t))
            self.after(0, lambda: self._pr_insert("─ Xong ─", 'muted'))

        threading.Thread(target=run, daemon=True).start()

    # ── Corrections editor ────────────────────────────────────────────────────
    def _open_corrections_editor(self):
        win = ctk.CTkToplevel(self)
        win.title("Từ điển sửa lỗi OCR")
        win.geometry("440x380")
        win.grab_set()
        win.grid_columnconfigure(0, weight=1)
        win.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(win,
                     text='Định dạng JSON: {"ký_tự_sai": "ký_tự_đúng", …}\n'
                          'VD: {"O":"0", "l":"1", "I":"1"} — áp dụng vào kết quả OCR trước khi lấy số',
                     text_color=CLR_INFO,
                     justify="left",
                     wraplength=400).grid(row=0, column=0, padx=14, pady=(14, 4), sticky="w")

        tb = ctk.CTkTextbox(win, font=ctk.CTkFont(family="Consolas", size=12))
        tb.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 8))
        tb.insert('1.0', json.dumps(load_corrections(), ensure_ascii=False, indent=2))

        def _save():
            try:
                data = json.loads(tb.get('1.0', 'end').strip())
                if not isinstance(data, dict):
                    raise ValueError("Phải là object JSON")
                save_corrections(data)
                win.destroy()
            except Exception as e:
                messagebox.showerror("Lỗi", f"JSON không hợp lệ:\n{e}", parent=win)

        btn_row = ctk.CTkFrame(win, fg_color="transparent")
        btn_row.grid(row=2, column=0, pady=(0, 12))
        ctk.CTkButton(btn_row, text="💾 Lưu", command=_save).pack(side="left", padx=8)
        ctk.CTkButton(btn_row, text="Hủy", command=win.destroy,
                      fg_color=("gray70", "gray30"),
                      hover_color=("gray60", "gray40"),
                      text_color=("black", "white")).pack(side="left", padx=8)

    # ── Manual rename ─────────────────────────────────────────────────────────
    def _manual_pick_src(self):
        input_dir = self.in_entry.get().strip() or BASE_DIR
        p = filedialog.askopenfilename(
            title="Chọn file PDF cần đổi tên",
            initialdir=input_dir,
            filetypes=[("PDF files", "*.pdf")])
        if p:
            self._manual_src.delete(0, 'end')
            self._manual_src.insert(0, os.path.basename(p))

    def _do_manual_rename(self):
        input_dir  = self.in_entry.get().strip()
        output_dir = self.out_entry.get().strip() or os.path.join(BASE_DIR, 'DauRa')
        src_name   = self._manual_src.get().strip()
        dst_name   = self._manual_dst.get().strip()

        if not src_name:
            messagebox.showwarning("Thiếu", "Nhập tên file gốc."); return
        if not dst_name:
            messagebox.showwarning("Thiếu", "Nhập tên mới."); return
        if not input_dir or not os.path.isdir(input_dir):
            messagebox.showwarning("Thiếu", "Thư mục đầu vào không hợp lệ."); return

        if not src_name.lower().endswith('.pdf'):
            src_name += '.pdf'
        if not dst_name.lower().endswith('.pdf'):
            dst_name += '.pdf'

        src_path = os.path.join(input_dir, src_name)
        if not os.path.exists(src_path):
            messagebox.showerror("Không tìm thấy",
                                 f"File không tồn tại:\n{src_path}"); return

        dst_path = os.path.join(output_dir, dst_name)
        try:
            os.makedirs(output_dir, exist_ok=True)
            os.rename(src_path, dst_path)
            self._pr_insert(f"✓ Đổi tên: {src_name}  →  {dst_name}", 'ok')
            self._stat_ok += 1
            self._ok_var.set(str(self._stat_ok))
            self._manual_src.delete(0, 'end')
            self._manual_dst.delete(0, 'end')
        except Exception as e:
            messagebox.showerror("Lỗi đổi tên", str(e))

    def _on_close(self):
        self.stop_event.set()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
