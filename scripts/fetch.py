"""Tải trang web, giữ nhịp chậm và thử lại khi lỗi."""

import http.client
import threading
import time
import urllib.error
import urllib.request

USER_AGENT = "Mozilla/5.0 (compatible; VehicleCatalogBot/1.0)"
TIMEOUT = 20
ATTEMPTS = 3
RETRY_WAIT = 5
# Hỏng liền chừng này trang thì coi như web đang chặn hoặc sập, bỏ luôn các trang còn lại.
MAX_FAILURES_IN_A_ROW = 15


class Fetcher:
    """Mỗi trang web dùng một Fetcher riêng, để nhịp tải tính theo từng web."""

    def __init__(self, delay):
        self.delay = delay
        self.lock = threading.Lock()
        self.next_start = 0.0
        self.failures_in_a_row = 0
        self.last_error = None

    def get(self, url):
        """Trả về HTML. Trả None khi tải hỏng sau mọi lần thử."""
        for attempt in range(ATTEMPTS):
            if self.is_down:
                return None
            self._wait_turn()
            try:
                request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                    body = response.read().decode("utf-8", errors="replace")
                self.failures_in_a_row = 0
                return body
            except urllib.error.HTTPError as error:
                if error.code == 404:
                    self.failures_in_a_row = 0
                    return None
                self.last_error = error
            except (OSError, ValueError, http.client.HTTPException) as error:
                self.last_error = error
            time.sleep(RETRY_WAIT * (attempt + 1))
        with self.lock:
            self.failures_in_a_row += 1
        return None

    @property
    def is_down(self):
        return self.failures_in_a_row >= MAX_FAILURES_IN_A_ROW

    def _wait_turn(self):
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_start)
            self.next_start = start + self.delay
        time.sleep(start - now)
