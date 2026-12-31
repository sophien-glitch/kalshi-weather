"""One small wrapper for every web request, with retries and clear errors."""
import time
from urllib.parse import urlparse

import requests

# Dec 31 (her "Build both"): once Open-Meteo says its daily limit is used up, it refuses every
# request until the next day, so retrying each city only made the update slower (Dec 29: two
# updates took 12 and 15 minutes). The rest of that update skips Open-Meteo at once. A plain
# "slow down" reply (any other 429) or a one-off error is still retried as before.
DAILY_LIMIT_WORDS = "daily api request limit"
DAILY_LIMIT_HOSTS = ("open-meteo.com",)


def _limited_host(url):
    host = (urlparse(url).hostname or "").lower()
    for h in DAILY_LIMIT_HOSTS:
        if host == h or host.endswith("." + h):
            return h
    return None


def daily_limit_reply(status, text):
    """True for a reply that says the day's request limit is used up (Open-Meteo's wording)."""
    return status == 429 and DAILY_LIMIT_WORDS in (text or "").lower()


class HttpError(Exception):
    def __init__(self, url, status=None, detail=""):
        self.url, self.status, self.detail = url, status, detail
        msg = f"{status or 'network error'} from {url}"
        if detail:
            msg += f": {detail}"
        super().__init__(msg)


class Http:
    def __init__(self, user_agent, timeout=25, retries=2):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent, "Accept": "application/json"})
        self.timeout, self.retries = timeout, retries
        self.last_headers = {}
        self.limited = {}   # host -> the daily-limit reply, for the rest of this update

    def _skip_if_limited(self, url):
        h = _limited_host(url)
        if h and h in self.limited:
            raise HttpError(url, 429, "skipped: " + h + " said its daily limit was used up earlier this update")

    def _note_limit(self, url, r):
        h = _limited_host(url)
        if h and daily_limit_reply(r.status_code, r.text):
            self.limited[h] = r.text[:200]
            raise HttpError(url, r.status_code, r.text[:200])

    def get_json(self, url, params=None, headers=None):
        self._skip_if_limited(url)
        last = None
        for attempt in range(self.retries + 1):
            try:
                r = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            except requests.RequestException as e:
                last = HttpError(url, None, str(e)[:200])
                time.sleep(1.5 * (attempt + 1))
                continue
            self._note_limit(url, r)
            if r.status_code in (429, 500, 502, 503, 504):
                last = HttpError(url, r.status_code, r.text[:200])
                time.sleep(2 * (attempt + 1))
                continue
            self.last_headers = r.headers
            if r.status_code >= 400:
                raise HttpError(url, r.status_code, r.text[:300])
            try:
                return r.json()
            except ValueError:
                raise HttpError(url, r.status_code, "response was not JSON")
        raise last

    @staticmethod
    def pause(seconds):
        """A polite wait between many requests to the same free service."""
        time.sleep(seconds)

    def get_raw(self, url, params=None, headers=None):
        """A web page or file (not JSON): returns the bytes."""
        self._skip_if_limited(url)
        last = None
        for attempt in range(self.retries + 1):
            try:
                r = self.session.get(url, params=params, timeout=self.timeout,
                                     headers=dict({"Accept": "*/*"}, **(headers or {})))
            except requests.RequestException as e:
                last = HttpError(url, None, str(e)[:200])
                time.sleep(1.5 * (attempt + 1))
                continue
            self._note_limit(url, r)
            if r.status_code in (429, 500, 502, 503, 504):
                last = HttpError(url, r.status_code, r.text[:200])
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise HttpError(url, r.status_code, r.text[:200])
            return r.content
        raise last
