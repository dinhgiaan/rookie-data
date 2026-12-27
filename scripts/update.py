#!/usr/bin/env python3
"""Cập nhật thư viện xe từ VnExpress V-Car và Bonbanh, rồi ghi manifest.json.

Chạy hằng ngày: python3 scripts/update.py
Quét hết giá xe cũ thay vì một phần bảy: python3 scripts/update.py --all-years

Sửa tay xong, chỉ ghi lại manifest.json: python3 scripts/update.py --manifest-only

Trang nào tải hỏng hoặc thiếu dữ liệu thì giữ số cũ kèm ngày cũ.
Mã thoát: 0 là ổn, 1 là hỏng cả hai nguồn và không ghi gì,
2 là đã ghi nhưng có một nguồn hỏng quá nhiều, cần xem lại.
"""

import argparse
import hashlib
import json
import re
import sys
import unicodedata
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import bonbanh
import freshness
import vcar
from fetch import Fetcher

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "vehicle-catalog.json"
MANIFEST = ROOT / "manifest.json"
# Dòng xe nào đọc trang nào. "ignored" là các trang V-Car cố ý không dùng.
PAGES = ROOT / "data" / "pages.json"

VCAR = "vnexpress-vcar"
BONBANH = "bonbanh"
SOURCES = {
    VCAR: {"id": VCAR, "name": "VnExpress V-Car", "url": vcar.BASE, "kind": "press"},
    BONBANH: {"id": BONBANH, "name": "Bonbanh, tin rao xe cũ", "url": "https://bonbanh.com", "kind": "press"},
}
VIETNAM = timezone(timedelta(hours=7))
WORKERS = 4
ROTATION_DAYS = 7
NEW_GENERATION_MARKS = {"Thế hệ mới", "Bản nâng cấp"}
HYBRID = re.compile(r"hybrid|hev|erev|dm-i|md-i|xăng\s*[-+]\s*điện", re.I)
MAX_CAR_AGE = 20
# Dòng nào cũng thử lùi chừng này năm, vì thư viện có thể thiếu đời cũ.
MIN_CAR_AGE = 10
# Quá lâu không gặp lại đủ tin rao thì bỏ giá, để app không hiện giá cũ rích.
MARKET_PRICE_DAYS = 90
MAX_FAILURE_RATE = 0.3
# V-Car có lúc gõ thừa số 0, ngoài khoảng này thì bỏ chứ không tự sửa.
MIN_LISTED_PRICE = 100_000_000
MAX_LISTED_PRICE = 100_000_000_000
BODY_NAMES = {"sedan": "sedan", "hatchback": "hatchback", "suv": "SUV", "crossover": "crossover", "mpv": "MPV",
              "pickup": "bán tải", "coupe": "coupe", "convertible": "mui trần", "wagon": "wagon", "van": "xe van"}


def slug(name):
    ascii_name = unicodedata.normalize("NFD", name.lower().replace("đ", "d"))
    ascii_name = "".join(char for char in ascii_name if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.replace("+", " plus")).strip("-")


def add_source(item, source):
    if source not in item["sourceIds"]:
        item["sourceIds"].append(source)


def set_prices(item, prices):
    if prices:
        item["prices"] = prices
    else:
        item.pop("prices", None)


# --- V-Car: giá niêm yết, thông số, mô tả ---

def listed_prices(info, today):
    return [{"label": version["name"], "kind": "listed", "minVND": version["price"], "maxVND": version["price"],
             "asOf": today, "sourceIds": [VCAR]}
            for version in info["versions"]
            if MIN_LISTED_PRICE <= version["price"] <= MAX_LISTED_PRICE and version["name"]]


def powertrains(info):
    # V-Car thường ghi xe hybrid là "Xăng", nên phải xem cả tên phiên bản lẫn thông số.
    specs = dict(info["specs"])
    # Trang gộp nhiều máy thì có "|" hoặc "hoặc", lúc đó chỉ tin tên phiên bản.
    single_engine = [text for text in (info["energy"], specs.get("Kiểu động cơ", ""))
                     if "|" not in text and " hoặc " not in text]
    all_hybrid = "Công suất kết hợp" in specs or any(HYBRID.search(text) for text in single_engine)
    kinds = set()
    for version in info["versions"]:
        if HYBRID.search(version["name"]) or all_hybrid:
            kinds.add("hybrid")
        else:
            kinds.add("ev" if version["electric"] else "ice")
    return sorted(kinds)


def segment_phrase(segment):
    """Hạ chữ hoa đầu để ghép giữa câu, trừ chữ viết tắt như MPV, SUV."""
    return segment if segment[:2].isupper() else segment[0].lower() + segment[1:]


def describe(name, body_type, info):
    """Câu mô tả ghép từ dữ kiện trên V-Car, không chép văn bản của trang."""
    seats = sorted({version["seats"] for version in info["versions"] if version["seats"]})
    origins = sorted({version["origin"] for version in info["versions"] if version["origin"]})
    body = BODY_NAMES.get(body_type, "ô tô")
    first = f"{name} là mẫu {body}"
    if seats:
        first += f" {' hoặc '.join(map(str, seats))} chỗ"
    if info["segment"]:
        first += f", V-Car xếp vào nhóm {segment_phrase(info['segment'])}"
    if origins:
        first += f", {' và '.join(origins)}"
    sentences = [first]
    specs = dict(info["specs"])
    if "Kiểu động cơ" in specs:
        engine = specs["Kiểu động cơ"]
        sentences.append("Xe chạy thuần điện" if engine.lower() == "thuần điện" else f"Động cơ: {engine}")
    for label in ("Hộp số", "Hệ dẫn động", "Tầm hoạt động"):
        if label in specs:
            sentences.append(f"{label}: {specs[label]}")
    sentences.append("Xe đang bán mới tại Việt Nam" if info["on_sale"] else "Xe không còn bán mới tại Việt Nam")
    return ". ".join(sentences) + "."


def start_new_generation(model, info):
    """V-Car ghi đời mới hơn lần trước: đóng đời cũ, mở đời mới để giá không gắn nhầm xe."""
    year = info["year"]
    previous = model["generations"][0]
    if previous.get("yearFrom", 0) >= year:
        return
    previous.setdefault("yearTo", year)
    model["generations"].insert(0, {
        "id": f"{model['id']}-{year}", "name": f"Đời {year}", "yearFrom": year, "powertrains": [],
        "note": "Thêm tự động theo VnExpress V-Car, chưa có danh sách màu.", "sourceIds": [VCAR], "colors": []})


def apply_vcar(model, page, info, today, generation_id=None):
    """Ghi vào đời mới nhất, hoặc đúng đời generation_id khi hai đời bán song song."""
    if generation_id:
        current = next(item for item in model["generations"] if item["id"] == generation_id)
    else:
        if info["on_sale"] and info["year"]:
            if info["year"] > page.get("year", info["year"]) and info["change"] in NEW_GENERATION_MARKS:
                start_new_generation(model, info)
            page["year"] = info["year"]
        current = model["generations"][0]
    listed = listed_prices(info, today) if info["on_sale"] else []
    # Xe còn bán mà trang không có giá thì giữ giá cũ kèm ngày cũ.
    if listed or not info["on_sale"]:
        market = [price for price in current.get("prices", []) if price["kind"] != "listed"]
        set_prices(current, listed + market)
    if info["specs"]:
        current["specs"] = [{"label": label, "value": value, "sourceIds": [VCAR]} for label, value in info["specs"]]
        freshness.mark(current, "specs", today, freshness.DAYS_SPECS)
    if not current["powertrains"]:
        current["powertrains"] = powertrains(info)
    if info["versions"]:
        model["about"] = {"text": describe(model["name"], model.get("bodyType"), info), "sourceIds": [VCAR]}
    add_source(current, VCAR)
    add_source(model, VCAR)


def new_model(brand, info):
    name = info["name"]
    if name.lower().startswith(brand["name"].lower() + " "):
        name = name[len(brand["name"]) + 1:]
    model = {"id": f"{brand['id']}-{slug(name)}", "name": name, "aliases": [], "sourceIds": [VCAR], "generations": [
        {"id": f"{brand['id']}-{slug(name)}-{info['year']}", "name": f"Đời {info['year']}", "yearFrom": info["year"],
         "powertrains": [], "note": "Thêm tự động theo VnExpress V-Car, chưa có danh sách màu.",
         "sourceIds": [VCAR], "colors": []}]}
    if info["segment"].startswith("MPV"):
        model["bodyType"] = "mpv"
    elif info["segment"].startswith("Bán tải"):
        model["bodyType"] = "pickup"
    return model


def brand_for(slug_text, brands):
    matches = [brand for brand in brands if slug_text.startswith(brand["id"] + "-")]
    return max(matches, key=lambda brand: len(brand["id"]), default=None)


def update_vcar(catalog, pages, fetcher, today):
    """Trả về (số trang đọc được, số trang phải đọc)."""
    models = {model["id"]: model for brand in catalog["brands"] for model in brand["models"]}
    wanted = []
    for model_id, page in pages["models"].items():
        if "vcar" in page:
            wanted.append((models[model_id], page, page["vcar"], None))
        for generation_id, slug_text in page.get("vcarByGeneration", {}).items():
            wanted.append((models[model_id], page, slug_text, generation_id))

    def load(slug_text):
        body = fetcher.get(f"{vcar.BASE}/dong-xe/{slug_text}")
        return vcar.parse(body) if body else None

    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(load, [slug_text for _, _, slug_text, _ in wanted]))
    good = 0
    for (model, page, slug_text, generation_id), info in zip(wanted, results):
        if not info or not info["name"]:
            print("V-Car không đọc được:", slug_text)
            continue
        good += 1
        apply_vcar(model, page, info, today, generation_id)
    add_new_models(catalog, pages, models, fetcher, load, today)
    return good, len(wanted)


def add_new_models(catalog, pages, models, fetcher, load, today):
    hub = fetcher.get(vcar.BASE)
    known = set(pages["ignored"])
    for page in pages["models"].values():
        known |= {page.get("vcar"), *page.get("vcarByGeneration", {}).values()}
    for slug_text in vcar.model_slugs(hub or ""):
        brand = brand_for(slug_text, catalog["brands"])
        if slug_text in known:
            continue
        if not brand:
            print("V-Car có xe của hãng chưa có trong thư viện:", slug_text)
            continue
        info = load(slug_text)
        if not info or not info["on_sale"] or not info["year"] or not info["versions"]:
            continue
        model = new_model(brand, info)
        if model["id"] in models:
            print("Trùng id, cần xem tay:", slug_text)
            continue
        page = {"vcar": slug_text}
        apply_vcar(model, page, info, today)
        brand["models"].append(model)
        pages["models"][model["id"]] = page
        print("Thêm dòng xe mới:", model["id"])


# --- Bonbanh: giá xe cũ ---

def sale_years(model, this_year):
    """Các năm có thể có xe cũ của dòng này."""
    generations = model["generations"]
    starts = [generation["yearFrom"] for generation in generations if "yearFrom" in generation]
    start = min([this_year - MIN_CAR_AGE, *starts])
    end = generations[0].get("yearTo", this_year)
    return range(max(start, this_year - MAX_CAR_AGE), min(end, this_year) + 1)


def owner_for(model, year):
    """Đời xe ứng với năm sản xuất. Không chắc đời nào thì trả về chính dòng xe."""
    generations = model["generations"]
    for index, generation in enumerate(generations):
        start = generation.get("yearFrom")
        if start is None:
            # Dòng chỉ có một đời và không rõ năm thì không khẳng định được.
            return model
        if start <= year:
            return generation if index == 0 or year <= generation.get("yearTo", year) else model
    return model


def market_price(model, year, span, count, today):
    note = f"Theo {count} tin rao trên Bonbanh."
    if any(generation.get("yearFrom") == year for generation in model["generations"][:-1]):
        note += " Năm này có hai đời xe, giá có thể lẫn cả hai."
    return {"label": f"Xe cũ đời {year}", "kind": "market", "minVND": span[0], "maxVND": span[1],
            "asOf": today, "note": note, "sourceIds": [BONBANH]}


def set_market_price(model, year, price):
    for item in [model, *model["generations"]]:
        set_prices(item, [old for old in item.get("prices", [])
                          if (old["kind"], old["label"]) != ("market", price["label"])])
    owner = owner_for(model, year)
    prices = owner.setdefault("prices", [])
    prices.append(price)
    # Giá niêm yết đứng trước, xe cũ xếp từ năm mới đến năm cũ.
    prices.sort(key=lambda entry: entry["label"] if entry["kind"] == "market" else "", reverse=True)
    prices.sort(key=lambda entry: entry["kind"] != "listed")
    add_source(owner, BONBANH)
    add_source(model, BONBANH)


def drop_stale_market_prices(catalog, now):
    oldest = (now.date() - timedelta(days=MARKET_PRICE_DAYS)).isoformat()
    for brand in catalog["brands"]:
        for model in brand["models"]:
            for item in [model, *model["generations"]]:
                set_prices(item, [price for price in item.get("prices", [])
                                  if price["kind"] != "market" or price["asOf"] >= oldest])


def update_market(catalog, pages, fetcher, now, all_years):
    today = now.date().isoformat()
    models = {model["id"]: model for brand in catalog["brands"] for model in brand["models"]}
    turn = now.date().toordinal() % ROTATION_DAYS
    jobs = [(models[model_id], page, year) for model_id, page in pages["models"].items() if page.get("bonbanh")
            for year in sale_years(models[model_id], now.year)
            if all_years or zlib.crc32(f"{page['bonbanh']}-{year}".encode()) % ROTATION_DAYS == turn]

    # Nhiều dòng xe chung một trang Bonbanh thì chỉ tải một lần.
    urls = list(dict.fromkeys(bonbanh.url(page["bonbanh"], year) for _, page, year in jobs))
    with ThreadPoolExecutor(WORKERS) as pool:
        bodies = dict(zip(urls, pool.map(fetcher.get, urls)))
    found = 0
    for model, page, year in jobs:
        body = bodies[bonbanh.url(page["bonbanh"], year)]
        if not body:
            continue
        prices = bonbanh.used_prices(body, year, page.get("include"), page.get("exclude"))
        span = bonbanh.price_range(prices)
        if span:
            found += 1
            set_market_price(model, year, market_price(model, year, span, len(prices), today))
    print(f"Có giá xe cũ cho {found}/{len(jobs)} cặp dòng xe và năm")
    # Tải được mà không đọc ra giá nào nghĩa là Bonbanh đã đổi giao diện.
    return (sum(body is not None for body in bodies.values()) if found else 0), len(urls)


# --- Ghi file ---

def refresh_sources(catalog, checked, today):
    """Thêm nguồn đang được dùng, bỏ nguồn hai web này nếu không còn mục nào dùng."""
    used = set(re.findall(r'"([^"]+)"', json.dumps(catalog["brands"])))
    sources = {source["id"]: source for source in catalog["sources"]}
    for source_id, source in SOURCES.items():
        if source_id not in used:
            sources.pop(source_id, None)
        elif source_id in checked or source_id not in sources:
            sources[source_id] = {**source, "checkedAt": today}
    catalog["sources"] = sorted(sources.values(), key=lambda source: source["id"])


def write(catalog, pages, now):
    freshness.refresh_checks(catalog, now.date().isoformat())
    catalog["updatedAt"] = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    data = (json.dumps(catalog, ensure_ascii=False, indent=1) + "\n").encode()
    CATALOG.write_bytes(data)
    PAGES.write_text(json.dumps(pages, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    manifest = {"schemaVersion": catalog["schemaVersion"], "updatedAt": catalog["updatedAt"], "file": CATALOG.name,
                "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    MANIFEST.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--all-years", action="store_true", help="quét hết giá xe cũ, mất khoảng 20 phút")
    parser.add_argument("--manifest-only", action="store_true", help="không tải web, chỉ ghi ngày và manifest.json")
    options = parser.parse_args()

    now = datetime.now(VIETNAM)
    today = now.date().isoformat()
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    pages = json.loads(PAGES.read_text(encoding="utf-8"))

    if options.manifest_only:
        write(catalog, pages, now)
        freshness.write_report(catalog, now.date())
        return 0
    checked = set()
    fetchers = {VCAR: Fetcher(delay=0.4), BONBANH: Fetcher(delay=0.6)}
    results = {VCAR: update_vcar(catalog, pages, fetchers[VCAR], today),
               BONBANH: update_market(catalog, pages, fetchers[BONBANH], now, options.all_years)}
    for source, (good, total) in results.items():
        print(f"{source}: đọc được {good}/{total} trang")
        if fetchers[source].is_down:
            print(f"{source}: không trả lời nhiều lần liền nên dừng sớm, lỗi cuối: {fetchers[source].last_error}")
        if good >= total * (1 - MAX_FAILURE_RATE):
            checked.add(source)
    if not checked:
        print("Cả hai nguồn đều hỏng quá nhiều, giữ nguyên dữ liệu cũ.")
        return 1
    refresh_sources(catalog, checked, today)
    drop_stale_market_prices(catalog, now)
    write(catalog, pages, now)
    freshness.write_report(catalog, now.date())
    return 0 if len(checked) == len(results) else 2


if __name__ == "__main__":
    sys.exit(main())
