#!/usr/bin/env python3
"""Cho biết dữ liệu nào đã cũ, dữ liệu nào còn thiếu.

    python3 scripts/freshness.py                              # viết lại CAN-KIEM-TRA.md
    python3 scripts/freshness.py --mark toyota-vios-2023 colors   # vừa đối chiếu lại với nguồn

Chỉ dùng --mark khi đã thật sự mở nguồn ra so, kể cả khi nội dung không đổi.
"""

import argparse
import json
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "vehicle-catalog.json"
ACCESSORIES = ROOT / "accessories.json"
REPORT = ROOT / "CAN-KIEM-TRA.md"
VIETNAM = timezone(timedelta(hours=7))

DAYS_ON_SALE = 90
DAYS_SETTLED = 365
DAYS_SPECS = 7
DAYS_ACCESSORIES = 180
PRICE_DAYS = {"listed": 3, "market": 14}
SOON_DAYS = 30

LABELS = {
    "listed": "Giá niêm yết", "market": "Giá xe cũ", "specs": "Thông số", "colors": "Màu",
    "info": "Đời xe, năm bán, tiểu sử, tên gọi khác", "image": "Ảnh", "accessories": "Nguồn của phụ kiện",
}
AUTOMATIC = {"listed", "market", "specs"}


# --- Ngày kiểm tra trong dữ liệu ---

def mark(item, topic, day, stale_after):
    """Ghi ngày đã đối chiếu. Mỗi nhóm thông tin có đúng một mục trong checks."""
    others = [check for check in item.get("checks", []) if check["topic"] != topic]
    item["checks"] = sorted([*others, {"topic": topic, "checkedAt": day, "staleAfterDays": stale_after}],
                            key=lambda check: check["topic"])


def checked_day(item, topic):
    return next((check["checkedAt"] for check in item.get("checks", []) if check["topic"] == topic), None)


def limits(kind, item, is_on_sale):
    """Các nhóm thông tin mà mục này đang có, kèm hạn kiểm tra lại."""
    found = {}
    if kind != "generation":
        found["info"] = DAYS_ON_SALE if kind == "model" and is_on_sale else DAYS_SETTLED
    if item.get("colors"):
        found["colors"] = DAYS_ON_SALE if is_on_sale else DAYS_SETTLED
    if item.get("specs"):
        found["specs"] = DAYS_SPECS
    if item.get("image"):
        found["image"] = DAYS_SETTLED
    return found


def walk(catalog):
    """Trả về (loại, mục, tên đầy đủ, còn bán hay không) cho mọi hãng, dòng, đời."""
    for brand in catalog["brands"]:
        yield "brand", brand, brand["name"], True
        for model in brand["models"]:
            name = f"{brand['name']} {model['name']}"
            on_sale = "yearTo" not in model["generations"][0]
            yield "model", model, name, on_sale
            for index, generation in enumerate(model["generations"]):
                yield "generation", generation, f"{name}, {generation['name']}", on_sale and index == 0


def cited(item, topic):
    entries = item[topic] if topic in ("colors", "specs") else [item]
    return {source for entry in entries for source in entry["sourceIds"]}


def refresh_checks(catalog, today):
    """Tính lại hạn, thêm ngày cho dữ liệu mới, bỏ ngày của dữ liệu không còn. Không đổi ngày đã có."""
    source_days = {source["id"]: source["checkedAt"] for source in catalog["sources"]}
    for kind, item, _, on_sale in walk(catalog):
        old = {topic: checked_day(item, topic) for topic in LABELS}
        item.pop("checks", None)
        for topic, stale_after in limits(kind, item, on_sale).items():
            # Dữ liệu mới thì lấy ngày cũ nhất của các nguồn mà nó dẫn tới. Ảnh mới thì tính từ hôm thêm.
            days = [today] if topic == "image" else [source_days[source] for source in cited(item, topic)
                                                     if source in source_days]
            day = old[topic] or min(days, default=None)
            if day:
                mark(item, topic, day, stale_after)


# --- Báo cáo ---

def entries(catalog, accessories):
    """Mọi nhóm thông tin đang có: (loại, tên, id, ngày kiểm tra, hạn)."""
    for _, item, name, _ in walk(catalog):
        for check in item.get("checks", []):
            yield check["topic"], name, item["id"], check["checkedAt"], check["staleAfterDays"]
        for kind, stale_after in PRICE_DAYS.items():
            days = [price["asOf"] for price in item.get("prices", []) if price["kind"] == kind]
            if days:
                yield kind, name, item["id"], min(days), stale_after
    for source in accessories.get("sources", []):
        yield "accessories", source["name"], source["id"], source["checkedAt"], DAYS_ACCESSORIES


def missing(catalog):
    """Chỗ còn trống của xe đang bán, gom theo hãng."""
    colors, images = {}, {}
    for brand in catalog["brands"]:
        for model in brand["models"]:
            newest = model["generations"][0]
            if "yearTo" not in newest and not newest["colors"]:
                colors.setdefault(brand["name"], []).append(model["name"])
            if not any("image" in item for item in [model, *model["generations"]]):
                images.setdefault(brand["name"], []).append(model["name"])
    return colors, images


def show(day):
    return f"{day:%d/%m/%Y}"


def report(catalog, accessories, today):
    rows = [(topic, name, item_id, date.fromisoformat(day), date.fromisoformat(day) + timedelta(days=stale_after))
            for topic, name, item_id, day, stale_after in entries(catalog, accessories)]
    overdue = sorted((row for row in rows if row[4] < today), key=lambda row: (row[4], row[0], row[1]))
    late = Counter(row[0] for row in overdue)
    soon = Counter(row[0] for row in rows if today <= row[4] <= today + timedelta(days=SOON_DAYS))
    lines = ["# Dữ liệu cần kiểm tra lại", "",
             f"File này do `scripts/freshness.py` tự viết, đừng sửa tay. Tính tới ngày {show(today)}.", "",
             f"**{len(overdue)} mục quá hạn** trong {len(rows)} mục có dữ liệu.", "",
             "| Loại | Ai cập nhật | Số mục | Cũ nhất | Quá hạn | Tới hạn trong 30 ngày |", "|---|---|---|---|---|---|"]
    for topic, label in LABELS.items():
        days = [row[3] for row in rows if row[0] == topic]
        if days:
            automatic = topic in AUTOMATIC
            lines.append(f"| {label} | {'Tự động' if automatic else 'Sửa tay'} | {len(days)} | {show(min(days))} "
                         f"| {late[topic]} | {'' if automatic else soon[topic]} |")
    lines += ["", "## Quá hạn", ""]
    if overdue:
        lines += ["| Loại | Mục | id | Kiểm tra lần cuối | Trễ |", "|---|---|---|---|---|"]
        lines += [f"| {LABELS[topic]} | {name} | `{item_id}` | {show(day)} | {(today - due).days} ngày |"
                  for topic, name, item_id, day, due in overdue]
    else:
        lines.append("Không có mục nào.")
    for title, groups in zip(("Xe đang bán chưa có màu", "Dòng xe chưa có ảnh"), missing(catalog)):
        lines += ["", f"## {title}", "", f"{sum(map(len, groups.values()))} dòng.", ""]
        lines += [f"- **{brand}**: {', '.join(names)}" for brand, names in groups.items()]
    return "\n".join(lines) + "\n", len(overdue)


def write_report(catalog, today):
    accessories = json.loads(ACCESSORIES.read_text(encoding="utf-8")) if ACCESSORIES.is_file() else {}
    text, overdue = report(catalog, accessories, today)
    REPORT.write_text(text, encoding="utf-8")
    print(f"{overdue} mục quá hạn, xem {REPORT.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mark", nargs=2, metavar=("ID", "LOAI"), help="ghi hôm nay là ngày đã đối chiếu lại")
    options = parser.parse_args()
    now = datetime.now(VIETNAM)
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    if options.mark:
        item_id, topic = options.mark
        item, stale_after = next(((item, limits(kind, item, on_sale).get(topic))
                                  for kind, item, _, on_sale in walk(catalog) if item["id"] == item_id), (None, None))
        if stale_after is None:
            print(f"Không có id {item_id}, hoặc mục này chưa có dữ liệu loại {topic}.")
            return 1
        mark(item, topic, now.date().isoformat(), stale_after)
        # Import ở đây vì update.py cũng dùng file này.
        import update
        update.write(catalog, json.loads(update.PAGES.read_text(encoding="utf-8")), now)
    write_report(catalog, now.date())
    return 0


if __name__ == "__main__":
    sys.exit(main())
