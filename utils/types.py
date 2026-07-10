from typing import Any

# Shorthand for the untyped dict/list shapes coming out of json.load() and
# GitHub's REST/GraphQL responses — used across github_client.py and the
# services so strict type checking has a concrete generic to check against
# instead of an implicit dict[Unknown, Unknown].
JSONDict = dict[str, Any]
JSONList = list[JSONDict]
