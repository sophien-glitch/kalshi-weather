"""One small wrapper for every web request, with retries and clear errors."""
import time

import requests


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

    def get_json(self, url, params=None, headers=None):
        last = None
        for attempt in range(self.retries + 1):
            try:
                r = self.session.get(url, params=params, headers=headers, timeout=self.timeout)
            except requests.RequestException as e:
                last = HttpError(url, None, str(e)[:200])
                time.sleep(1.5 * (attempt + 1))
                continue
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
        last = None
        for attempt in range(self.retries + 1):
            try:
                r = self.session.get(url, params=params, timeout=self.timeout,
                                     headers=dict({"Accept": "*/*"}, **(headers or {})))
            except requests.RequestException as e:
                last = HttpError(url, None, str(e)[:200])
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                last = HttpError(url, r.status_code, r.text[:200])
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise HttpError(url, r.status_code, r.text[:200])
            return r.content
        raise last
