"""Print the FastAPI OpenAPI document for frontend type generation."""

from __future__ import annotations

import json

from opentrainer.api.app import create_app

if __name__ == "__main__":
    print(json.dumps(create_app().openapi(), ensure_ascii=False, sort_keys=True))
