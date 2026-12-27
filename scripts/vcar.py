"""Đọc trang dòng xe của VnExpress V-Car: phiên bản, giá niêm yết, thông số."""

import html
import re

BASE = "https://vnexpress.net/oto-xe-may/v-car"

# Nhãn trên V-Car, rồi nhãn và đơn vị ghi vào thư viện.
SPEC_LABELS = [
    ("Kiểu động cơ", "Kiểu động cơ", ""),
    ("Dung tích (cc)", "Dung tích", "cc"),
    ("Công suất máy xăng/dầu (Mã lực)/vòng tua (vòng/phút)", "Công suất máy (mã lực/vòng tua)", ""),
    ("Mô-men xoắn máy xăng/dầu (Nm)/vòng tua (vòng/phút)", "Mô-men xoắn máy (Nm/vòng tua)", ""),
    ("Công suất môtơ điện (mã lực)", "Công suất mô-tơ điện", "mã lực"),
    ("Mô-men xoắn môtơ điện (Nm)", "Mô-men xoắn mô-tơ điện", "Nm"),
    ("Công suất kết hợp (Xăng+Điện) (hp/rpm)", "Công suất kết hợp", "mã lực"),
    ("Mô-men xoắn kết hợp (Xăng+Điện) (Nm/rpm)", "Mô-men xoắn kết hợp", "Nm"),
    ("Hộp số", "Hộp số", ""),
    ("Hệ dẫn động", "Hệ dẫn động", ""),
    ("Mức tiêu thụ nhiên liệu đường hỗn hợp (lít/100 km)", "Mức tiêu thụ đường hỗn hợp", "lít/100 km"),
    ("Dung lượng pin", "Dung lượng pin", "kWh"),
    ("Loại pin", "Loại pin", ""),
    ("Tầm hoạt động (km)", "Tầm hoạt động", "km"),
    ("Thời gian sạc AC tiêu chuẩn từ 0%-100% (giờ)", "Sạc AC từ 0 đến 100%", "giờ"),
]
# Vài trang để nguyên tiếng Anh.
TRANSLATIONS = {"Front-engine, front-wheel drive": "Cầu trước (FWD)"}
EMPTY_VALUES = {"", "-", "--", "0", "n/a", "đang cập nhật", "không", "null"}

OPTION = re.compile(
    r'<option data-version-id="\d+" data-car-price="(\d*)"[^>]*?data-is-pin="(\d*)"'
    r'[^>]*?data-car-origin="(\d*)"[^>]*?data-car-seat="(\d*)"[^>]*>(.*?)</option>', re.S)
SPEC = re.compile(r'<div class="name">(.*?)</div>\s*<div class="des">(.*?)</div>', re.S)


def text(fragment):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def model_slugs(hub_page):
    """Mọi dòng xe có trên trang chủ V-Car, theo thứ tự chữ cái."""
    return sorted(set(re.findall(r"/oto-xe-may/v-car/dong-xe/([\w.+-]+)\"", hub_page)))


def parse(page):
    heading = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
    title = text(heading[1]) if heading else ""
    # Tiêu đề có dạng "Mazda CX-5 2026 Đời xe: 2023 | Thế hệ mới".
    # Xe đã dừng bán thì chỉ còn "Mazda BT-50 2021".
    found = re.fullmatch(r"(.+?)(?: (\d{4}))?(?: Đời xe: (\d{4})(?: \| (.*))?)?", title)
    name, year, launched, change = found.groups() if found else ("", None, None, None)
    raw = raw_specs(page)
    segment = re.search(r'class="tag"[^>]*phan-khuc[^>]*>([^<]*)', page)
    return {
        "name": name,
        "on_sale": launched is not None,
        "year": int(launched or year or 0) or None,
        # V-Car ghi "Thế hệ mới", "Bản nâng cấp" hoặc "Thay đổi nhỏ".
        "change": (change or "").strip(),
        "segment": text(segment[1]) if segment else "",
        "versions": [version(*groups) for groups in OPTION.findall(page)],
        "energy": raw.get("Loại năng lượng", ""),
        "specs": specs(raw),
    }


def version(price, battery, origin, seats, label):
    return {
        # Nhãn có dạng "2.5 Deluxe - 939 triệu", bỏ phần giá ở cuối.
        "name": re.sub(r"\s+-\s+[^-]*$", "", text(label)),
        "price": int(price or 0),
        "electric": battery == "1",
        "origin": {"1": "lắp ráp trong nước", "2": "nhập khẩu"}.get(origin),
        "seats": int(seats) if seats.isdigit() else None,
    }


def raw_specs(page):
    start = page.find('id="thongsokythuat"')
    if start < 0:
        return {}
    return {text(label): text(value) for label, value in SPEC.findall(page[start:start + 60_000])}


def specs(raw):
    result = []
    for source_label, label, unit in SPEC_LABELS:
        value = clean_value(raw.get(source_label, ""), unit)
        if value:
            result.append((label, value))
    return result


def clean_value(value, unit):
    parts = [part.strip() for part in value.split("|")]
    parts = [part for part in dict.fromkeys(TRANSLATIONS.get(part, part) for part in parts)
             if part.lower() not in EMPTY_VALUES]
    if not parts:
        return ""
    joined = " hoặc ".join(parts)
    # Chỉ thêm đơn vị khi giá trị là số trần, để không lặp đơn vị có sẵn.
    if unit and not re.search(r"[a-zA-ZÀ-ỹ]", joined.replace("hoặc", "")):
        joined = f"{joined} {unit}"
    return joined
