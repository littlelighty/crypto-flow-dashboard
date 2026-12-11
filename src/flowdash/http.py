import time

import requests

from .model import DataError

USER_AGENT = "crypto-flow-dashboard/0.1 (personal, read-only)"
BACKOFF = (2, 4, 8)


class HttpClient:
    def __init__(self, session=None, sleep=None):
        self.session = session if session is not None else requests.Session()
        self.session.trust_env = False
        self.sleep = sleep if sleep is not None else time.sleep

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.session.close()

    def get(self, url, params=None):
        for delay in (*BACKOFF, None):
            self.session.cookies.clear()
            try:
                response = self.session.get(
                    url, params=params, timeout=20, allow_redirects=False,
                    headers={"User-Agent": USER_AGENT},
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                if isinstance(exc, requests.exceptions.SSLError):
                    raise DataError("HTTPS certificate verification failed") from exc
                error = "HTTP timeout" if isinstance(exc, requests.Timeout) else "HTTP connection error"
            except requests.RequestException as exc:
                raise DataError("HTTP request failed") from exc
            else:
                code = response.status_code
                if code == 200:
                    return response
                error = f"HTTP {code}"
                if code not in (408, 429) and not 500 <= code < 600:
                    raise DataError(error)
            if delay is None:
                raise DataError(error)
            self.sleep(delay)

    def json(self, url, params=None):
        try:
            return self.get(url, params).json()
        except requests.exceptions.JSONDecodeError as exc:
            raise DataError("Invalid JSON response") from exc
