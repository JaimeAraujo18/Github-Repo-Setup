import random
import re
import time
from typing import Any

import httpx

from json import JSONDecodeError
from core.config import Config
from utils.logger import get_logger
from utils.types import JSONDict, JSONList


logger = get_logger(__name__)

# REST methods whose repeated application has the same effect as applying it
# once — safe to retry even when we can't be sure the first attempt reached
# the server. POST is the one REST verb that creates a new resource each
# time, so it's deliberately excluded.
_IDEMPOTENT_METHODS = {"GET", "PATCH", "PUT", "DELETE"}

# Connection-level failures mean the request never reached GitHub — retrying
# is always safe, regardless of the HTTP method.
_CONNECTION_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)

# In-flight failures mean GitHub may already have processed the request —
# only retry these for idempotent methods, or a retry could duplicate a write.
_IN_FLIGHT_ERRORS = (httpx.ReadTimeout, httpx.WriteTimeout, httpx.RemoteProtocolError)

# The server rejected the request before doing any work (rate limit / briefly
# unavailable) — safe to retry no matter the method.
_RETRYABLE_STATUS_ALWAYS = {429, 503}

# The server may have partially processed the request before failing — only
# retry for idempotent methods.
_RETRYABLE_STATUS_IF_IDEMPOTENT = {500, 502, 504}

# Every GraphQL call in this codebase is an anonymous query/mutation, so
# there's no operation name to log — the root field (e.g. "createProjectV2",
# "viewer") is the closest thing to one, and is descriptive enough to say
# what the request is actually trying to do at INFO level.
_OPERATION_SUMMARY_RE = re.compile(r"(query|mutation)\b[^{]*\{\s*(\w+)")


class GitHubClient:
    BASE_URL = "https://api.github.com"
    GRAPHQL_URL = f"{BASE_URL}/graphql"

    def __init__(self, config: Config):
        self.config = config
        self.repo_url = f"/repos/{config.owner}/{config.repo}"
        self.headers = {
            "Authorization": f"Bearer {config.token}",
            "Accept": "application/vnd.github+json"
        }
        # A generous read/write/pool timeout — GitHub's API is occasionally
        # slow, not just unreachable — but connect stays capped low, since a
        # host that isn't answering at all should fail (and retry) quickly.
        self._timeout = httpx.Timeout(
            config.http_timeout, connect=min(config.http_timeout, 10.0)
        )
        self._max_retries = config.http_max_retries
        self._base_delay = config.http_retry_base_delay

    def get(self, endpoint: str) -> Any:
        return self._request("GET", endpoint)

    def post(self, endpoint: str, body: JSONDict) -> Any:
        return self._request("POST", endpoint, body)

    def patch(self, endpoint: str, body: JSONDict) -> Any:
        return self._request("PATCH", endpoint, body)

    def put(self, endpoint: str, body: JSONDict) -> Any:
        return self._request("PUT", endpoint, body)

    def delete(self, endpoint: str) -> Any:
        return self._request("DELETE", endpoint)

    def paginate(self, endpoint: str) -> JSONList:
        """GET every page of a REST list endpoint, following the `Link: rel="next"`
        header, and return all items concatenated into a single list."""
        items: JSONList = []
        url: str | None = f"{self.BASE_URL}{endpoint}"

        while url:
            response = self._send("GET", url)
            items.extend(response.json())
            url = response.links.get("next", {}).get("url")

        return items

    def graphql(self, query: str, variables: JSONDict | None = None) -> Any:
        """Run a GraphQL query/mutation against the v4 API. Required for anything
        touching Projects v2, which has no REST equivalent."""
        logger.info(f"POST /graphql - {self._summarize_operation(query)}")
        logger.debug(f"query:\n{query.strip()}\nvariables: {variables or {}}")

        # Treated as non-idempotent: some mutations here (createProjectV2,
        # createProjectV2Field) create a new resource each time they run, and
        # the GraphQL endpoint has no verb to tell those apart from a safe
        # query. A connection failure (request never reached GitHub) still
        # retries either way — only ambiguous in-flight failures are skipped.
        response = self._send_request(
            "POST",
            self.GRAPHQL_URL,
            json_body={"query": query, "variables": variables or {}},
            idempotent=False,
        )

        response.raise_for_status()

        payload = response.json()

        # GraphQL reports failures inside a 200 OK body, so raise_for_status()
        # alone would let a failed mutation through silently.
        if "errors" in payload:
            logger.error(f"GraphQL errors: {payload['errors']}")
            raise RuntimeError(f"GraphQL request failed: {payload['errors']}")

        return payload["data"]

    @staticmethod
    def _summarize_operation(query: str) -> str:
        match = _OPERATION_SUMMARY_RE.search(query)
        return f"{match.group(1)} {match.group(2)}" if match else "unknown operation"

    def _request(self, method: str, endpoint: str, body: JSONDict | None = None) -> Any:
        response = self._send(method, f"{self.BASE_URL}{endpoint}", body)

        try:
            return response.json()
        except JSONDecodeError:
            return None

    def _send(self, method: str, url: str, body: JSONDict | None = None) -> httpx.Response:
        logger.info(f"{method} {url}")

        if body is not None:
            logger.debug(f"body: {body}")

        response = self._send_request(
            method, url, json_body=body, idempotent=method in _IDEMPOTENT_METHODS
        )

        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            logger.error(
                f"{method} {url} failed: {response.status_code} {response.text}"
            )
            raise error

        return response

    # --- Timeout / retry -------------------------------------------------

    def _send_request(
        self, method: str, url: str, *, json_body: JSONDict | None, idempotent: bool
    ) -> httpx.Response:
        """Single funnel for every network call. Retries transient failures
        with exponential backoff, but only when it's safe to do so — see the
        module-level comments on `_CONNECTION_ERRORS`/`_IN_FLIGHT_ERRORS`/
        the retryable status sets for exactly what "safe" means here."""
        attempt = 0

        while True:
            try:
                response = httpx.request(
                    method, url, headers=self.headers, json=json_body, timeout=self._timeout
                )
            except _CONNECTION_ERRORS as error:
                if not self._should_retry(attempt, retryable=True):
                    raise

                self._wait_before_retry(attempt, method, url, error=error)
                attempt += 1
                continue
            except _IN_FLIGHT_ERRORS as error:
                if not self._should_retry(attempt, retryable=idempotent):
                    raise

                self._wait_before_retry(attempt, method, url, error=error)
                attempt += 1
                continue

            retryable_status = (
                response.status_code in _RETRYABLE_STATUS_ALWAYS
                or (idempotent and response.status_code in _RETRYABLE_STATUS_IF_IDEMPOTENT)
            )

            if retryable_status and self._should_retry(attempt, retryable=True):
                self._wait_before_retry(attempt, method, url, response=response)
                attempt += 1
                continue

            return response

    def _should_retry(self, attempt: int, *, retryable: bool) -> bool:
        return retryable and attempt < self._max_retries

    def _wait_before_retry(
        self,
        attempt: int,
        method: str,
        url: str,
        *,
        error: Exception | None = None,
        response: httpx.Response | None = None,
    ) -> None:
        delay = self._retry_delay(attempt, response)
        reason = f"HTTP {response.status_code}" if response is not None else repr(error)

        # Plain hyphen, not an em dash — this codebase deliberately sticks to
        # ASCII in anything printed/logged to the console (see utils/markers.py)
        # to avoid UnicodeEncodeError/mojibake on Windows' default codepage.
        logger.warning(
            f"{method} {url} - retrying ({attempt + 1}/{self._max_retries}) "
            f"in {delay:.1f}s after {reason}"
        )

        time.sleep(delay)

    def _retry_delay(self, attempt: int, response: httpx.Response | None) -> float:
        if response is not None:
            retry_after = response.headers.get("Retry-After")

            if retry_after:
                try:
                    return float(retry_after)
                except ValueError:
                    pass

        # Exponential backoff with jitter, so a burst of retrying calls
        # doesn't all hammer the API again at the exact same moment.
        return self._base_delay * (2 ** attempt) + random.uniform(0, self._base_delay)
