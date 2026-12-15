from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

REPO = Path(__file__).resolve().parents[1]
BUILDINGS = REPO / "configs" / "buildings"
GOLDEN = REPO / "tests" / "golden"


@cache
def protocol_validator() -> Draft202012Validator:
    schemas = {
        name: json.loads((REPO / "schemas" / name).read_text("utf-8"))
        for name in ("protocol.schema.json", "elevator-contract.schema.json", "trace.schema.json")
    }
    registry: Registry[Any] = Registry().with_resources(
        (n, Resource.from_contents(s)) for n, s in schemas.items()
    )
    return Draft202012Validator(schemas["protocol.schema.json"], registry=registry)
