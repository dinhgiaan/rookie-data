import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import bonbanh  # noqa: E402
import fetch  # noqa: E402
import freshness  # noqa: E402
import update  # noqa: E402
import vcar  # noqa: E402

TODAY = "2026-12-27"


def option(price, name, pin=0, origin=1, seats=5):
    return (f'<option data-version-id="1" data-car-price="{price}" data-is-bantai="0" data-is-pin="{pin}" '
            f'data-car-origin="{origin}" data-car-seat="{seats}" value="{price}">{name} - 939 triệu</option>')


def vcar_page(title="Mazda CX-5 2026 Đời xe: 2026 | Thế hệ mới", options=None):
    options = option(939_000_000, "2.5 Deluxe") if options is None else options
    return (f'<h1>{title}</h1><a class="tag" href="/phan-khuc/c">Xe cỡ vừa hạng C</a>{options}'
            '<div id="thongsokythuat"><div class="name">Dung tích (cc)</div> <div class="des">2488 | 2488</div>'
            '<div class="name">Dung lượng pin</div><div class="des">-</div></div>')


def ad(price, name="Toyota Vios G - 2019", state="Xe cũ", year=2019):
    return (f'<li class="car-item row1"><div class="cb1"> {state}<br> <b>{year}</b></div>'
            f'<h3 itemprop="name">{name}</h3><b itemprop="price" content="{price}">x</b></li>')


def model(*starts):
    """Dòng xe có các đời bắt đầu từ những năm đã cho, mới nhất đứng đầu."""
    generations = [{"id": f"mazda-cx-5-{start}", "name": str(start), "powertrains": [], "sourceIds": [], "colors": [],
                    **({"yearFrom": start} if start else {})} for start in starts]
    return {"id": "mazda-cx-5", "name": "CX-5", "bodyType": "crossover", "sourceIds": [], "generations": generations}


class VCarTests(unittest.TestCase):
    def test_parse_reads_model_versions_and_specs(self):
        info = vcar.parse(vcar_page())
        self.assertEqual((info["name"], info["on_sale"], info["year"]), ("Mazda CX-5", True, 2026))
        self.assertEqual(info["versions"][0]["name"], "2.5 Deluxe")
        self.assertEqual(info["versions"][0]["price"], 939_000_000)
        # Giá trị lặp được gộp, ô trống bị bỏ.
        self.assertEqual(info["specs"], [("Dung tích", "2488 cc")])

    def test_title_without_launch_year_means_no_longer_sold(self):
        info = vcar.parse(vcar_page("Mazda BT-50 2021"))
        self.assertEqual((info["name"], info["on_sale"], info["year"]), ("Mazda BT-50", False, 2021))

    def test_changed_layout_returns_empty_name(self):
        self.assertEqual(vcar.parse("<html></html>")["name"], "")


class ApplyTests(unittest.TestCase):
    def test_listed_prices_replace_old_ones_and_keep_market_prices(self):
        item = model(2026)
        market = {"label": "Xe cũ đời 2026", "kind": "market"}
        item["generations"][0]["prices"] = [{"label": "Bản cũ", "kind": "listed"}, market]
        update.apply_vcar(item, {}, vcar.parse(vcar_page()), TODAY)
        prices = item["generations"][0]["prices"]
        self.assertEqual([price["label"] for price in prices], ["2.5 Deluxe", "Xe cũ đời 2026"])

    def test_missing_versions_keep_old_prices(self):
        item = model(2026)
        old = [{"label": "2.5 Deluxe", "kind": "listed"}]
        item["generations"][0]["prices"] = old
        update.apply_vcar(item, {}, vcar.parse(vcar_page(options="")), TODAY)
        self.assertEqual(item["generations"][0]["prices"], old)

    def test_mistyped_price_is_dropped(self):
        car = model(2026)
        page = vcar_page(options=option(4_580_000_000, "LC300") + option(4_710_000_000_000, "LC300 HEV"))
        update.apply_vcar(car, {"year": 2026}, vcar.parse(page), TODAY)
        self.assertEqual([price["label"] for price in car["generations"][0]["prices"]], ["LC300"])

    def test_newer_launch_year_opens_a_new_generation(self):
        item, page = model(2023), {"vcar": "mazda-cx-5-50", "year": 2023}
        update.apply_vcar(item, page, vcar.parse(vcar_page()), TODAY)
        newest, previous = item["generations"]
        self.assertEqual((newest["id"], newest["yearFrom"], previous["yearTo"]), ("mazda-cx-5-2026", 2026, 2026))
        self.assertIn("prices", newest)
        self.assertNotIn("prices", previous)
        self.assertEqual(page["year"], 2026)

    def test_small_change_keeps_the_generation(self):
        item = model(2023)
        info = vcar.parse(vcar_page("Mazda CX-5 2026 Đời xe: 2026 | Thay đổi nhỏ"))
        update.apply_vcar(item, {"year": 2023}, info, TODAY)
        self.assertEqual(len(item["generations"]), 1)

    def test_page_can_target_an_older_generation(self):
        item = model(2024, 2022)
        update.apply_vcar(item, {}, vcar.parse(vcar_page()), TODAY, "mazda-cx-5-2022")
        self.assertNotIn("prices", item["generations"][0])
        self.assertIn("prices", item["generations"][1])

    def test_hybrid_is_found_even_when_page_says_petrol(self):
        for name in ("2.0HEV", "MD-i"):
            self.assertEqual(update.powertrains(vcar.parse(vcar_page(options=option(1, name)))), ["hybrid"])

    def test_electric_and_hybrid_versions_are_detected(self):
        options = option(1, "Pin lớn", pin=1) + option(1, "2.5 HEV Premium") + option(1, "2.0 AT")
        self.assertEqual(update.powertrains(vcar.parse(vcar_page(options=options))), ["ev", "hybrid", "ice"])


class FetcherTests(unittest.TestCase):
    def test_stops_asking_a_site_that_is_down(self):
        fetcher = fetch.Fetcher(delay=0)
        with mock.patch.object(fetch, "RETRY_WAIT", 0), \
                mock.patch("urllib.request.urlopen", side_effect=OSError("timed out")) as urlopen:
            bodies = [fetcher.get("https://example.com") for _ in range(fetch.MAX_FAILURES_IN_A_ROW + 5)]
        self.assertEqual(set(bodies), {None})
        self.assertTrue(fetcher.is_down)
        self.assertEqual(urlopen.call_count, fetch.MAX_FAILURES_IN_A_ROW * fetch.ATTEMPTS)


class FreshnessTests(unittest.TestCase):
    def catalog(self):
        car = {**model(2024, 2018), "sourceIds": ["hang"]}
        car["generations"][0]["colors"] = [{"name": "Đỏ", "hexIsApproximate": True, "sourceIds": ["hang"]}]
        return {"sources": [{"id": "hang", "checkedAt": "2026-01-01"}],
                "brands": [{"id": "mazda", "name": "Mazda", "sourceIds": ["hang"], "models": [car]}]}

    def test_new_data_takes_the_source_date_and_later_runs_keep_it(self):
        catalog = self.catalog()
        freshness.refresh_checks(catalog, TODAY)
        catalog["sources"][0]["checkedAt"] = TODAY
        freshness.refresh_checks(catalog, TODAY)
        newest, older = catalog["brands"][0]["models"][0]["generations"]
        self.assertEqual(newest["checks"], [{"topic": "colors", "checkedAt": "2026-01-01", "staleAfterDays": 90}])
        self.assertNotIn("checks", older)

    def test_unread_page_keeps_the_old_specs_date(self):
        car = model(2026)
        page = vcar_page()
        update.apply_vcar(car, {"year": 2026}, vcar.parse(page), "2026-12-01")
        update.apply_vcar(car, {"year": 2026}, vcar.parse(page.replace("thongsokythuat", "")), TODAY)
        self.assertEqual(freshness.checked_day(car["generations"][0], "specs"), "2026-12-01")

    def test_report_lists_only_overdue_items(self):
        catalog = self.catalog()
        freshness.refresh_checks(catalog, TODAY)
        self.assertEqual(freshness.report(catalog, {}, date(2026, 4, 1))[1], 0)
        text, overdue = freshness.report(catalog, {}, date(2026, 4, 2))
        # Màu và thông tin của dòng còn bán quá 90 ngày, hãng thì hạn một năm.
        self.assertEqual(overdue, 2)
        self.assertIn("| Màu | Mazda CX-5, 2024 | `mazda-cx-5-2024` | 01/01/2026 | 1 ngày |", text)

    def test_old_prices_are_overdue_by_kind(self):
        catalog = self.catalog()
        catalog["brands"][0]["models"][0]["prices"] = [
            {"kind": "listed", "label": "a", "asOf": "2026-01-01"}, {"kind": "market", "label": "b", "asOf": "2026-01-01"}]
        self.assertEqual(freshness.report(catalog, {}, date(2026, 1, 5))[1], 1)
        self.assertEqual(freshness.report(catalog, {}, date(2026, 1, 16))[1], 2)


class MarketTests(unittest.TestCase):
    def test_only_used_cars_of_that_year_and_name_count(self):
        page = (ad(300_000_000) + ad(500_000_000, state="Xe mới") + ad(1_000) + ad(310_000_000, year=2018)
                + ad(400_000_000, name="Toyota Innova Cross - 2019"))
        self.assertEqual(bonbanh.used_prices(page, 2019, exclude="cross"), [300_000_000])
        self.assertEqual(bonbanh.used_prices(page, 2019, include="CROSS"), [400_000_000])

    def test_range_needs_three_ads_and_trims_outliers(self):
        self.assertIsNone(bonbanh.price_range([1, 2]))
        prices = [60_000_000] + [300_000_000 + step * 1_000_000 for step in range(8)] + [900_000_000]
        self.assertEqual(bonbanh.price_range(prices), (300_000_000, 307_000_000))

    def test_owner_is_the_generation_sold_that_year(self):
        item = model(2023, 2017)
        self.assertEqual(update.owner_for(item, 2023)["yearFrom"], 2023)
        self.assertEqual(update.owner_for(item, 2019)["yearFrom"], 2017)
        # Trước đời cũ nhất, hoặc không rõ năm: chỉ gắn vào dòng xe.
        self.assertIs(update.owner_for(item, 2015), item)
        unknown = model(None)
        self.assertIs(update.owner_for(unknown, 2019), unknown)

    def test_new_price_replaces_the_same_year_and_sorts_newest_first(self):
        item = model(2017)
        for year, low in ((2019, 1), (2021, 2), (2019, 3)):
            update.set_market_price(item, year, update.market_price(item, year, (low, low), 5, TODAY))
        prices = item["generations"][0]["prices"]
        self.assertEqual([(price["label"][-4:], price["minVND"]) for price in prices], [("2021", 2), ("2019", 3)])

    def test_stale_market_price_is_dropped(self):
        item = model(2017)
        update.set_market_price(item, 2019, update.market_price(item, 2019, (1, 1), 5, "2026-01-01"))
        update.drop_stale_market_prices({"brands": [{"models": [item]}]}, datetime.fromisoformat(TODAY))
        self.assertNotIn("prices", item["generations"][0])

    def test_a_week_covers_every_page(self):
        class CountingFetcher:
            def __init__(self):
                self.urls = set()

            def get(self, url):
                self.urls.add(url)

        pages = {"models": {"mazda-cx-5": {"bonbanh": "mazda-cx_5"}}}
        catalog = {"brands": [{"models": [model(2017)]}]}
        fetcher = CountingFetcher()
        for day in range(1, 8):
            update.update_market(catalog, pages, fetcher, datetime(2026, 12, day), all_years=False)
        self.assertEqual(len(fetcher.urls), len(update.sale_years(model(2017), 2026)))


if __name__ == "__main__":
    unittest.main()
