#!/usr/bin/env python3
"""Kiểm tra thư viện xe: đúng định dạng, id không trùng, nguồn và ảnh có thật.

Chạy: python3 scripts/check_vehicle_catalog.py [file json] [thư mục ảnh]
Script này có ở cả hai repo rookie và rookie-data, sửa một bên thì chép sang bên kia.
Quy ước dữ liệu: docs/vehicle-catalog.md
"""

import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

RESOURCES = Path(__file__).resolve().parent.parent / "Rookie" / "Resources"
CATALOG = RESOURCES / "vehicle-catalog.json"
IMAGES = RESOURCES / "VehicleImages"

CHECK_TOPICS = {"info", "colors", "specs", "image"}
PRICE_KINDS = {"listed", "market"}
# Giá ngoài khoảng này gần như chắc chắn là đọc nhầm.
MIN_PRICE = 50_000_000
MAX_PRICE = 100_000_000_000
SOURCE_KINDS = {"official", "press", "reference"}
POWERTRAINS = {"ice", "hybrid", "ev"}
BODY_TYPES = {"sedan", "hatchback", "suv", "crossover", "mpv",
              "pickup", "coupe", "convertible", "wagon", "van"}
IMAGE_SUFFIXES = {".heic", ".png", ".jpg", ".jpeg"}
# Trần theo từng ảnh và cả thư mục, để file cài không phình to.
MAX_IMAGE_BYTES = 250_000
MAX_TOTAL_IMAGE_BYTES = 80_000_000

SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
HEX = re.compile(r"#[0-9A-F]{6}")

FIELDS = {
    "catalog": ({"schemaVersion", "updatedAt", "sources", "brands"}, set()),
    "source": ({"id", "name", "url", "kind", "checkedAt"}, set()),
    "brand": ({"id", "name", "sourceIds", "models"}, {"country", "officialURL", "foundedYear", "headquarters", "about", "nicknames", "checks"}),
    "model": ({"id", "name", "aliases", "sourceIds", "generations"},
              {"bodyType", "officialURL", "image", "about", "prices", "nicknames", "checks"}),
    "generation": ({"id", "name", "powertrains", "sourceIds", "colors"},
                   {"code", "yearFrom", "yearTo", "note", "image", "specs", "prices", "nicknames", "checks"}),
    "color": ({"name", "hexIsApproximate", "sourceIds"}, {"code", "hex"}),
    "image": ({"file", "author", "license", "sourceURL", "transparent"}, {"licenseURL"}),
    "spec": ({"label", "value", "sourceIds"}, set()),
    "text": ({"text", "sourceIds"}, set()),
    "check": ({"topic", "checkedAt", "staleAfterDays"}, set()),
    "price": ({"label", "kind", "minVND", "maxVND", "asOf", "sourceIds"}, {"note"}),
}


def is_date(value):
    """Đúng dạng YYYY-MM-DD."""
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def is_timestamp(value):
    """Đúng dạng 2026-01-31T04:00:00Z. App so sánh hai bản bằng chuỗi này nên dạng phải cố định."""
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ") is not None
    except ValueError:
        return False


class Checker:
    def __init__(self, images_folder=IMAGES):
        self.images_folder = images_folder
        self.errors = []
        self.ids = set()
        self.source_ids = set()
        self.used_sources = set()
        self.images = set()

    def expect(self, condition, where, message):
        if not condition:
            self.errors.append(f"{where}: {message}")

    def fields(self, kind, item, where):
        required, optional = FIELDS[kind]
        self.expect(required <= item.keys(), where, f"thiếu trường {sorted(required - item.keys())}")
        self.expect(item.keys() <= required | optional, where,
                    f"trường lạ {sorted(item.keys() - required - optional)}")
        for key, value in item.items():
            self.expect(value is not None and value != "", where, f"{key} rỗng, hãy bỏ hẳn trường")

    def identifier(self, value, where):
        self.expect(SLUG.fullmatch(value), where, "id phải là kebab-case")
        self.expect(value not in self.ids, where, "id bị trùng")
        self.ids.add(value)

    def references(self, ids, where):
        self.expect(ids, where, "chưa có nguồn")
        for source in ids:
            self.expect(source in self.source_ids, where, f"nguồn không tồn tại: {source}")
        self.used_sources.update(ids)

    def url(self, value, where):
        self.expect(value is None or value.startswith("https://"), where, f"địa chỉ phải là https: {value}")

    def image(self, image, where):
        self.fields("image", image, where)
        self.url(image["sourceURL"], where)
        self.url(image.get("licenseURL"), where)
        name = image["file"]
        path = self.images_folder / name
        self.expect(name.startswith("car-") and Path(name).name == name, where, f"tên ảnh sai: {name}")
        self.expect(path.suffix in IMAGE_SUFFIXES, where, f"đuôi ảnh lạ: {name}")
        self.expect(path.is_file(), where, f"không có file {name}")
        self.images.add(name)

    def color(self, color, where):
        self.fields("color", color, where)
        self.references(color["sourceIds"], where)
        self.expect("hex" not in color or HEX.fullmatch(color["hex"]), where, f"hex sai: {color.get('hex')}")

    def described(self, item, where):
        """Phần chung của hãng, dòng, đời: mô tả, tên gọi khác, giá, ngày kiểm tra."""
        for entry in [*item.get("nicknames", []), *([item["about"]] if "about" in item else [])]:
            self.fields("text", entry, where)
            self.references(entry["sourceIds"], where)
        labels = [(price["kind"], price["label"]) for price in item.get("prices", [])]
        self.expect(len(labels) == len(set(labels)), where, "giá bị trùng nhãn")
        checks = item.get("checks", [])
        self.expect(len(checks) == len({check["topic"] for check in checks}), where, "ngày kiểm tra bị trùng loại")
        for check in checks:
            self.fields("check", check, where)
            self.expect(check["topic"] in CHECK_TOPICS, where, f"loại kiểm tra lạ: {check['topic']}")
            self.expect(is_date(check["checkedAt"]), where, f"ngày sai: {check['checkedAt']}")
            self.expect(check["staleAfterDays"] > 0, where, "hạn kiểm tra phải lớn hơn 0")
        for price in item.get("prices", []):
            self.price(price, f"{where} giá {price['label']}")

    def price(self, price, where):
        self.fields("price", price, where)
        self.references(price["sourceIds"], where)
        self.expect(price["kind"] in PRICE_KINDS, where, "loại giá lạ")
        self.expect(MIN_PRICE <= price["minVND"] <= price["maxVND"] <= MAX_PRICE, where, "giá lạ")
        self.expect(is_date(price["asOf"]), where, f"ngày sai: {price['asOf']}")

    def generation(self, generation, where):
        self.fields("generation", generation, where)
        self.identifier(generation["id"], where)
        self.references(generation["sourceIds"], where)
        self.expect(set(generation["powertrains"]) <= POWERTRAINS, where, "loại động cơ lạ")
        start, end = generation.get("yearFrom"), generation.get("yearTo")
        for year in (start, end):
            self.expect(year is None or 1950 <= year <= 2100, where, f"năm lạ: {year}")
        self.expect(start is None or end is None or start <= end, where, "năm kết thúc trước năm bắt đầu")
        names = [(color["name"], color.get("code")) for color in generation["colors"]]
        self.expect(len(names) == len(set(names)), where, "màu bị trùng")
        for color in generation["colors"]:
            self.color(color, f"{where} màu {color.get('name')}")
        for spec in generation.get("specs", []):
            self.fields("spec", spec, where)
            self.references(spec["sourceIds"], where)
        self.described(generation, where)
        if "image" in generation:
            self.image(generation["image"], where)

    def model(self, model, where):
        self.fields("model", model, where)
        self.identifier(model["id"], where)
        self.references(model["sourceIds"], where)
        self.url(model.get("officialURL"), where)
        self.expect(model.get("bodyType") in BODY_TYPES | {None}, where, "kiểu thân xe lạ")
        self.expect(model["generations"], where, "chưa có đời nào")
        for generation in model["generations"]:
            self.generation(generation, generation["id"])
        self.described(model, where)
        if "image" in model:
            self.image(model["image"], where)

    def catalog(self, catalog):
        self.fields("catalog", catalog, "catalog")
        self.expect(catalog["schemaVersion"] == 1, "catalog", "schemaVersion phải là 1")
        self.expect(is_timestamp(catalog["updatedAt"]), "catalog", f"updatedAt sai dạng: {catalog['updatedAt']}")
        for source in catalog["sources"]:
            where = f"nguồn {source['id']}"
            self.fields("source", source, where)
            self.identifier(source["id"], where)
            self.url(source["url"], where)
            self.expect(source["kind"] in SOURCE_KINDS, where, "loại nguồn lạ")
            self.source_ids.add(source["id"])
        for brand in catalog["brands"]:
            self.fields("brand", brand, brand["id"])
            self.identifier(brand["id"], brand["id"])
            self.references(brand["sourceIds"], brand["id"])
            self.url(brand.get("officialURL"), brand["id"])
            self.described(brand, brand["id"])
            for model in brand["models"]:
                self.model(model, model["id"])
        self.expect(self.used_sources == self.source_ids, "catalog",
                    f"nguồn không ai dùng: {sorted(self.source_ids - self.used_sources)}")
        self.image_folder()

    def image_folder(self):
        files = [path for path in self.images_folder.glob("*") if path.is_file()]
        unused = {path.name for path in files} - self.images
        self.expect(not unused, "ảnh", f"file không ai dùng: {sorted(unused)}")
        for path in files:
            self.expect(path.stat().st_size <= MAX_IMAGE_BYTES, "ảnh", f"{path.name} quá nặng")
        self.expect(sum(path.stat().st_size for path in files) <= MAX_TOTAL_IMAGE_BYTES, "ảnh", "tổng quá nặng")


def main():
    arguments = [Path(argument) for argument in sys.argv[1:]]
    catalog_path = arguments[0] if arguments else CATALOG
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    checker = Checker(arguments[1] if len(arguments) > 1 else IMAGES)
    checker.catalog(catalog)
    for error in checker.errors:
        print("LỖI", error)
    models = [model for brand in catalog["brands"] for model in brand["models"]]
    generations = [generation for model in models for generation in model["generations"]]
    print(f"{len(catalog['brands'])} hãng, {len(models)} dòng, {len(generations)} đời, "
          f"{sum(len(generation['colors']) for generation in generations)} màu, "
          f"{sum(len(item.get('prices', [])) for item in models + generations)} giá, "
          f"{len(checker.images)} ảnh, {len(checker.errors)} lỗi")
    return 1 if checker.errors else 0


if __name__ == "__main__":
    sys.exit(main())
