"""Descompactação de ``__NUXT_DATA__`` (formato devalue usado pelo Nuxt).

O site atual do NhacCuaTui é um SPA Nuxt: os dados da página (incluindo o
objeto da música com ``streamURL`` 128/320) vêm embutidos num array plano
onde cada contêiner referencia outros elementos por índice. Este módulo
reconstrói a árvore de objetos a partir desse array.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from typing import Any

_NUXT_SCRIPT_RE = re.compile(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)
_TAGGED = {
    "Reactive",
    "ShallowReactive",
    "Ref",
    "Set",
    "Map",
    "Date",
    "RegExp",
    "Error",
    "BigInt",
    "Infinity",
    "-Infinity",
    "NaN",
    "-0",
}


class _Unflattener:
    def __init__(self, data: list[Any]) -> None:
        self._data = data
        self._memo: dict[int, Any] = {}

    def _is_index(self, value: Any) -> bool:
        return (
            isinstance(value, int) and not isinstance(value, bool) and 0 <= value < len(self._data)
        )

    def resolve(self, index: int) -> Any:
        if index in self._memo:
            return self._memo[index]
        value = self._data[index]
        if value is None or isinstance(value, (str, float, bool, int)):
            self._memo[index] = value
            return value
        if isinstance(value, list):
            if value and isinstance(value[0], str) and value[0] in _TAGGED:
                resolved = self._resolve_tagged(value)
                self._memo[index] = resolved
                return resolved
            result: list[Any] = []
            self._memo[index] = result  # antes de preencher: tolera ciclos
            result.extend(self.resolve(v) if self._is_index(v) else v for v in value)
            return result
        if isinstance(value, dict):
            result_dict: dict[str, Any] = {}
            self._memo[index] = result_dict
            for key, item in value.items():
                result_dict[key] = self.resolve(item) if self._is_index(item) else item
            return result_dict
        self._memo[index] = value
        return value

    def _resolve_tagged(self, value: list[Any]) -> Any:
        tag = value[0]
        args = value[1:]
        if tag in {"Reactive", "ShallowReactive", "Ref"}:
            return self.resolve(args[0]) if args and self._is_index(args[0]) else None
        if tag == "Set":
            return [self.resolve(v) if self._is_index(v) else v for v in args]
        if tag == "Map":
            pairs = {}
            for i in range(0, len(args) - 1, 2):
                k = self.resolve(args[i]) if self._is_index(args[i]) else args[i]
                v = self.resolve(args[i + 1]) if self._is_index(args[i + 1]) else args[i + 1]
                pairs[str(k)] = v
            return pairs
        if tag == "Date":
            return args[0] if args else None  # mantém ISO string; simples e suficiente
        if tag == "RegExp":
            return args[0] if args else None
        if tag == "BigInt":
            try:
                return int(args[0]) if args else 0
            except (TypeError, ValueError):
                return args[0] if args else None
        if tag == "Infinity":
            return float("inf")
        if tag == "-Infinity":
            return float("-inf")
        if tag == "NaN":
            return float("nan")
        if tag == "-0":
            return 0
        if tag == "Error":
            return args[0] if args else "Error"
        return [self.resolve(v) if self._is_index(v) else v for v in args]


def unflatten(data: list[Any]) -> Any:
    """Reconstrói a árvore a partir do array plano do devalue (raiz = índice 0)."""
    if not isinstance(data, list) or not data:
        raise ValueError("Payload Nuxt vazio ou inválido.")
    return _Unflattener(data).resolve(0)


def parse_nuxt_data(html: str) -> Any | None:
    """Extrai e descompacta __NUXT_DATA__; None se ausente/ilegível."""
    match = _NUXT_SCRIPT_RE.search(html)
    if not match:
        return None
    try:
        raw = json.loads(match.group(1))
        return unflatten(raw)
    except (ValueError, TypeError, IndexError, KeyError):
        return None


def iter_nodes(root: Any) -> Iterator[Any]:
    """Gera todos os nós (dict/list) da árvore, tolerando ciclos e compartilhamento."""
    seen: set[int] = set()
    stack = [root]
    while stack:
        node = stack.pop()
        if isinstance(node, (dict, list)):
            if id(node) in seen:
                continue
            seen.add(id(node))
            yield node
            if isinstance(node, dict):
                stack.extend(node.values())
            else:
                stack.extend(node)
