"""Verify the already running, isolated Docker application through its frontend."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import httpx

from .local import ROOT, make_pdf
from .verify_frontend import verify_report_files
from .verify_workflow import POLICY_A, POLICY_B


def validated_frontend(value: str) -> str:
    url = urlsplit(value)
    if (
        url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port
        or url.username or url.password or url.query or url.fragment or url.path not in ("", "/")
    ):
        raise argparse.ArgumentTypeError("Use the isolated frontend URL, such as http://127.0.0.1:18092.")
    return f"http://127.0.0.1:{url.port}"


def write_json(path: Path, data: dict) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


def snapshot(client: httpx.Client) -> dict:
    return {
        "documents": client.get("/api/documents").raise_for_status().json(),
        "statistics": client.get("/api/documents/stats").raise_for_status().json(),
        "workflows": client.get("/api/workflows").raise_for_status().json(),
    }


def verify(frontend: str, output: Path) -> None:
    with httpx.Client(base_url=frontend, timeout=45, trust_env=False) as client:
        assert client.get("/api/documents").raise_for_status().json() == [], "Use an empty verification volume."
        assert client.get("/api/workflows").raise_for_status().json() == [], "Use an empty verification volume."
        root = client.get("/").raise_for_status()
        health = client.get("/api/health", headers={"Origin": frontend}).raise_for_status()
        for response in (root, health):
            assert response.headers.get_list("x-frame-options") == ["DENY"]
            assert response.headers.get_list("x-content-type-options") == ["nosniff"]
        assert health.json() == {"status": "ok"} and health.headers["x-request-id"]
        assert client.get("/api/health", headers={"Host": "untrusted.invalid"}).status_code == 403
        assert client.get("/api/health", headers={"Origin": "https://untrusted.invalid"}).status_code == 403
        assert client.get("/api/health", headers={"Origin": "http://127.0.0.1:1"}).status_code == 403
        assert client.get("/api/health", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert all(client.get(path).status_code == 404 for path in ("/docs", "/openapi.json", "/@vite/client"))
        output.mkdir(parents=True, exist_ok=False)
        for side, pages in (("A", POLICY_A), ("B", POLICY_B)):
            (output / f"Synthetic Policy {side}.pdf").write_bytes(make_pdf(pages))
        subprocess.run(
            ["node", "tests/live-workflows.mjs", frontend, str(output)],
            cwd=ROOT / "frontend", check=True, env={**os.environ, "DOCUMIND_LIVE_FRONTEND_URL": frontend},
        )
        results = json.loads((output / "browser-results.json").read_text(encoding="utf-8"))
        verify_report_files(output, results)
        state = snapshot(client)
        assert state["statistics"] == {"document_count": 2, "indexed_page_count": 12, "indexed_chunk_count": 12}
        assert len(state["workflows"]) == 2
        policy_a = next(item for item in state["documents"] if item["filename"] == "Synthetic Policy A.pdf")
        started = perf_counter()
        search = client.post("/api/search", json={
            "document_id": policy_a["document_id"], "query": "How many paid annual leave days do employees receive?",
        }).raise_for_status().json()
        results["semantic_search_ms"] = round((perf_counter() - started) * 1000)
        assert any(item["page_number"] == 1 and "20 paid annual leave days" in item["content"] for item in search)
        results["statistics"] = state["statistics"]
        results["security"] = {
            "frame_and_mime_headers": True, "untrusted_host_and_origins_rejected": True,
            "cross_site_rejected": True, "development_routes_hidden": True,
        }
        write_json(output / "pre-restart.json", state)
        write_json(output / "verification.json", results)
        print(json.dumps(results, indent=2))


def verify_restart(frontend: str, output: Path) -> None:
    before = json.loads((output / "pre-restart.json").read_text(encoding="utf-8"))
    results = json.loads((output / "verification.json").read_text(encoding="utf-8"))
    with httpx.Client(base_url=frontend, timeout=45, trust_env=False) as client:
        assert before == snapshot(client), "The stored documents or workflow results changed."
        for item in results["exports"]:
            workflow = results[item["workflow"].lower()]["workflow_id"]
            response = client.get(f"/api/workflows/{workflow}/export", params={"format": item["format"]})
            assert response.raise_for_status().content
            expected = hashlib.sha256((output / item["filename"]).read_bytes()).digest()
            assert hashlib.sha256(response.content).digest() == expected
    data = {"document_count": len(before["documents"]), "workflows": len(before["workflows"]),
            "identical_downloads": len(results["exports"])}
    write_json(output / "persistence.json", data)
    print(json.dumps(data, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frontend", required=True, type=validated_frontend)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--after-restart", action="store_true")
    args = parser.parse_args()
    operation = verify_restart if args.after_restart else verify
    operation(args.frontend, args.output.resolve())


if __name__ == "__main__":
    main()
