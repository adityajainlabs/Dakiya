"""Read-only check of your Kipps account: confirms the API key works and shows how
contacts, custom fields and tags look, so app/kipps.py can be matched to the real shape.

    python -m scripts.probe_kipps                 # list endpoints + request schemas
    python -m scripts.probe_kipps 919XXXXXXXXX    # also show that contact's details

Everything is also saved to probe_output.txt (git-ignored). It only makes GET calls.
"""
import asyncio
import json
import sys

from app.kipps import kipps
from app.utils import normalize_phone

PATHS = [
    "/tenant/organizations/",
    "/api/v1/contacts/fields-names/",
    "/api/v1/contacts/custom-fields/",
    "/api/v1/contacts/tags/",
    "/api/v1/contacts/contacts/?page_size=1",
]
# Endpoints whose request body we need to know exactly (fixes the VERIFY notes in app/kipps.py)
SCHEMA_PATHS = [
    "/api/v1/contacts/contacts/",
    "/api/v1/contacts/contacts/{id}/",
    "/integrations/whatsapp-agent/send-template/",
    "/campaign/webhook/{campaign_uuid}/inbound/",
]

out: list[str] = []


def show(title: str, data) -> None:
    text = f"\n=== {title}\n" + (data if isinstance(data, str) else json.dumps(data, indent=2, default=str))
    print(text[:3000])
    out.append(text)


def _resolve(schema: dict, node, depth: int = 0):
    """Inline $ref'd components so the request body is readable."""
    if depth > 6:
        return node
    if isinstance(node, dict):
        if "$ref" in node:
            name = node["$ref"].split("/")[-1]
            return {name: _resolve(schema, schema["components"]["schemas"].get(name, {}), depth + 1)}
        return {k: _resolve(schema, v, depth + 1) for k, v in node.items()}
    if isinstance(node, list):
        return [_resolve(schema, v, depth + 1) for v in node]
    return node


async def main():
    k = kipps()
    for path in PATHS:
        try:
            show(f"GET {path}", await k._req("GET", path))
        except Exception as e:
            show(f"GET {path}", f"ERROR: {e}")

    if len(sys.argv) > 1:
        phone = normalize_phone(sys.argv[1])
        try:
            show(f"GET contact {phone}", await k.get_contact(phone))
        except Exception as e:
            show(f"GET contact {phone}", f"ERROR: {e}")

    try:
        schema = await k._req("GET", "/api/schema/?format=json")
        for path in SCHEMA_PATHS:
            ops = (schema or {}).get("paths", {}).get(path)
            if not ops:
                show(f"SCHEMA {path}", "not found in schema")
                continue
            for method, op in ops.items():
                if method in ("post", "patch", "put"):
                    body = (op.get("requestBody") or {}).get("content", {}).get("application/json", {}).get("schema")
                    show(f"SCHEMA {method.upper()} {path}", _resolve(schema, body or {}))
    except Exception as e:
        show("SCHEMA", f"ERROR: {e}")

    with open("probe_output.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    print("\nSaved to probe_output.txt")


if __name__ == "__main__":
    asyncio.run(main())
