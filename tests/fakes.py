from pathlib import Path
from typing import Any, Callable

from core.config import Config
from core.github_client import GitHubClient
from utils.types import JSONDict


def make_config() -> Config:
    return Config(
        token="test-token",
        owner="owner",
        repo="repo",
        project_name="Test Project",
        resources_path=Path("."),
        http_timeout=1.0,
        http_max_retries=0,
        http_retry_base_delay=0.0,
    )


class FakeGitHubClient(GitHubClient):
    """Records every GraphQL call and dispatches a canned response based on a
    keyword found in the query text — avoids a real network call or a full
    GraphQL mock server for unit tests."""

    def __init__(self) -> None:
        super().__init__(make_config())
        self.calls: list[tuple[str, JSONDict]] = []
        self._responses: dict[str, Callable[[JSONDict], JSONDict]] = {}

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
