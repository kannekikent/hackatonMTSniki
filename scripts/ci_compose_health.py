"""B01 platform smoke only; does not claim agent integration."""
import json
from urllib.request import urlopen

for address in ("http://127.0.0.1:8000/health", "http://127.0.0.1:5173/health"):
    with urlopen(address, timeout=10) as response:
        assert response.status == 200 and json.load(response) == {"status": "ok"}, address
with urlopen("http://127.0.0.1:5173/", timeout=10) as response:
    assert response.status == 200 and b'<div id="root">' in response.read(), "frontend root"
print("B01 API + PostgreSQL + frontend proxy smoke passed")
