from pathlib import Path
from typing import Any, Callable

from core.config import Config
from core.github_client import GitHubClient
from utils.types import JSONDict, JSONList


def make_config() -> Config:
    return Config(
        token="test-token",
        owner="owner",
        repo="repo",
        resources_path=Path("."),
        http_timeout=1.0,
        http_max_retries=0,
        http_retry_base_delay=0.0,
    )


class FakeGitHubClient(GitHubClient):
    """Records every GraphQL call and dispatches a canned response based on a
    keyword found in the query text — avoids a real network call or a full
    GraphQL mock server for unit tests. `on_get`/`on_paginate` do the same for
    the plain REST endpoints export uses (labels/milestones/issues/repo)."""

    def __init__(self) -> None:
        super().__init__(make_config())
        self.calls: list[tuple[str, JSONDict]] = []
        self._responses: dict[str, Callable[[JSONDict], JSONDict]] = {}
        self._get_responses: dict[str, Any] = {}
        self._paginate_responses: dict[str, JSONList] = {}

    def on(self, keyword: str, responder: Callable[[JSONDict], JSONDict]) -> None:
        self._responses[keyword] = responder

    def graphql(self, query: str, variables: JSONDict | None = None) -> Any:
        variables = variables or {}
        self.calls.append((query, variables))

        for keyword, responder in self._responses.items():
            if keyword in query:
                return responder(variables)

        raise AssertionError(f"No canned response registered for query containing: {query[:80]!r}")

    def calls_matching(self, keyword: str) -> list[tuple[str, JSONDict]]:
        return [(query, variables) for query, variables in self.calls if keyword in query]

    def on_get(self, endpoint: str, response: Any) -> None:
        self._get_responses[endpoint] = response

    def get(self, endpoint: str) -> Any:
        if endpoint in self._get_responses:
            return self._get_responses[endpoint]

        raise AssertionError(f"No canned GET response registered for: {endpoint!r}")

    def on_paginate(self, endpoint: str, response: JSONList) -> None:
        self._paginate_responses[endpoint] = response

    def paginate(self, endpoint: str) -> JSONList:
        if endpoint in self._paginate_responses:
            return self._paginate_responses[endpoint]

        raise AssertionError(f"No canned paginate response registered for: {endpoint!r}")
