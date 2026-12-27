"""Tải trang web, giữ nhịp chậm và thử lại khi lỗi."""

import threading
import time
import urllib.error
import urllib.request

USER_AGENT = "Mozilla/5.0 (compatible; VehicleCatalogBot/1.0)"
TIMEOUT = 40
ATTEMPTS = 3


class Fetcher:
    """Mỗi trang web dùng một Fetcher riêng, để nhịp tải tính theo từng web."""

    def __init__(self, delay):
        self.delay = delay
        self.lock = threading.Lock()
        self.next_start = 0.0

    def get(self, url):
        """Trả về HTML. Trả None khi tải hỏng sau mọi lần thử."""
        for attempt in range(ATTEMPTS):
            self._wait_turn()
            try:
                request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                    return response.read().decode("utf-8", errors="replace")
            except urllib.error.HTTPError as error:
                if error.code == 404:
                    return None
            except (OSError, ValueError):
                pass
            time.sleep(5 * (attempt + 1))
        return None

    def _wait_turn(self):
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_start)
            self.next_start = start + self.delay
        time.sleep(start - now)
