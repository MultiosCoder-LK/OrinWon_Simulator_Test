import json
from collections.abc import Callable
from typing import Any


class Json:
    def __init__(self, value: Any, dumps: Callable[[Any], str] = json.dumps) -> None:
        self._value = value
        self._dumps = dumps

    def text(self) -> str:
        return self._dumps(self._value)


class Jsonb(Json):
    pass
