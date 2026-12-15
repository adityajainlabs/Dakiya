"""Read-only check of your Kipps account: confirms the API key works and prints how
contacts, custom fields and tags look, so app/kipps.py can be matched to the real shape.

    python -m scripts.probe_kipps
"""
import asyncio
import json

from app.kipps import kipps

PATHS = [
    "/tenant/organizations/",
    "/api/v1/contacts/fields-names/",
    "/api/v1/contacts/custom-fields/",
    "/api/v1/contacts/tags/",
    "/api/v1/contacts/contacts/?page_size=1",
]


async def main():
    k = kipps()
    for path in PATHS:
        print(f"\n=== GET {path}")
        try:
            data = await k._req("GET", path)
            print(json.dumps(data, indent=2, default=str)[:2500])
        except Exception as e:
            print("ERROR:", e)


if __name__ == "__main__":
    asyncio.run(main())
