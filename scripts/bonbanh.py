"""Đọc giá rao xe cũ trên Bonbanh. Chỉ giữ số tổng hợp, không giữ thông tin người bán."""

import re

BASE = "https://bonbanh.com/oto"
MIN_ADS = 3
# Giá ngoài khoảng này là gõ nhầm hoặc giá đặt cọc.
MIN_PRICE = 50_000_000
MAX_PRICE = 100_000_000_000
MILLION = 1_000_000

ITEM = re.compile(r'<li class="car-item.*?</li>', re.S)


def url(slug, year):
    return f"{BASE}/{slug}-nam-{year}"


def used_prices(page, year, include=None, exclude=None):
    """Giá các tin xe cũ đúng năm. include và exclude lọc theo tên tin, không phân biệt hoa thường."""
    prices = []
    for item in ITEM.findall(page):
        state = re.search(r'class="cb1">\s*([^<]*?)\s*<br>\s*<b>(\d{4})', item)
        name = re.search(r'itemprop="name">([^<]*)', item)
        price = re.search(r'itemprop="price" content="(\d+)"', item)
        if not (state and name and price) or state[1] != "Xe cũ" or int(state[2]) != year:
            continue
        if include and not re.search(include, name[1], re.I):
            continue
        if exclude and re.search(exclude, name[1], re.I):
            continue
        value = int(price[1])
        if MIN_PRICE <= value <= MAX_PRICE:
            prices.append(value)
    return prices


def price_range(prices):
    """Khoảng giá sau khi bỏ 10% thấp nhất và 10% cao nhất. None khi quá ít tin."""
    if len(prices) < MIN_ADS:
        return None
    ordered = sorted(prices)
    trim = len(ordered) // 10
    kept = ordered[trim:len(ordered) - trim]
    return tuple(round(value / MILLION) * MILLION for value in (kept[0], kept[-1]))
