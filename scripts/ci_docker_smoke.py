"""Verify prebuilt application images with a temporary Compose project and no inference."""

import argparse
import json
import os
import socket
import subprocess
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def command(*args: str, env: dict[str, str], check: bool = True) -> str:
    result = subprocess.run(args, cwd=ROOT, env=env, text=True, capture_output=True)
    if check and result.returncode:
        print(result.stderr)
        result.check_returncode()
    return result.stdout


def validate_config(config: dict, project: str, port: int) -> None:
    services = config["services"]
    assert set(services) == {"db", "migrate", "backend", "frontend"}
    assert config["volumes"]["postgres_data"]["name"] == f"{project}_postgres_data"
    assert not config["volumes"]["postgres_data"].get("external")
    db_volume, = services["db"]["volumes"]
    assert (db_volume["type"], db_volume["source"], db_volume["target"]) == (
        "volume", "postgres_data", "/var/lib/postgresql/data",
    )
    for name in ("db", "migrate", "backend"):
        assert not services[name].get("ports"), f"{name} publishes a host port"
    frontend_port, = services["frontend"]["ports"]
    assert (frontend_port["host_ip"], str(frontend_port["published"]), frontend_port["target"]) == (
        "127.0.0.1", str(port), 8080,
    )
    assert services["frontend"]["read_only"] is True
    for name, service in services.items():
        assert not service.get("privileged") and not service.get("network_mode")
        if name != "db":
            assert "ALL" in service["cap_drop"]
            assert service["security_opt"] == ["no-new-privileges:true"]
            assert not service.get("volumes")
    backend = services["backend"]
    assert backend["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert services["migrate"]["depends_on"]["db"]["condition"] == "service_healthy"
    assert services["frontend"]["depends_on"]["backend"]["condition"] == "service_healthy"
    assert backend["environment"]["DOCUMIND_TRUSTED_ORIGINS"] == f"http://127.0.0.1:{port},http://localhost:{port}"
    assert backend["environment"]["DOCUMIND_TRUSTED_HOSTS"] == f"127.0.0.1:8001,127.0.0.1:{port},localhost:{port}"
    assert backend["environment"]["OLLAMA_URL"] == "http://host.docker.internal:11434"


def check_http(port: int) -> None:
    def get(path: str, headers: dict | None = None) -> tuple[int, dict, bytes]:
        connection = HTTPConnection("127.0.0.1", port, timeout=8)
        try:
            connection.request("GET", path, headers=headers or {})
            response = connection.getresponse()
            return response.status, {key.lower(): value for key, value in response.getheaders()}, response.read()
        finally:
            connection.close()

    for route in ("/", "/workflows"):
        status, headers, body = get(route)
        assert status == 200 and b'id="root"' in body
        assert headers["x-frame-options"] == "DENY" and headers["x-content-type-options"] == "nosniff"
    status, headers, body = get("/api/health", {"Origin": f"http://127.0.0.1:{port}"})
    assert status == 200 and json.loads(body) == {"status": "ok"}
    assert headers.get("x-request-id")
    assert get("/api/documents/stats")[0] == 200
    assert get("/api/health", {"Host": "untrusted.invalid"})[0] == 403
    assert get("/api/health", {"Origin": "https://untrusted.invalid"})[0] == 403
    assert get("/api/health", {"Origin": "http://127.0.0.1:1"})[0] == 403
    assert get("/docs")[0] == 404 and get("/@vite/client")[0] == 404


def smoke(output: Path, port: int) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", port))
    output.mkdir(parents=True, exist_ok=True)
    project = f"documind-ci-{uuid4().hex[:12]}"
    environment = {
        **os.environ, "POSTGRES_USER": "documind_ci", "POSTGRES_DB": "documind_ci",
        "POSTGRES_PASSWORD": "documind-ci-only", "POSTGRES_PORT": "55432", "FRONTEND_PORT": str(port),
    }
    for key in ("DOCUMIND_TRUSTED_HOSTS", "DOCUMIND_TRUSTED_ORIGINS", "OLLAMA_URL", "COMPOSE_PROFILES"):
        environment.pop(key, None)
    with TemporaryDirectory(prefix="documind-ci-") as temporary:
        env_file = Path(temporary) / "empty.env"
        env_file.touch()
        base = ("docker", "compose", "--env-file", str(env_file), "-p", project, "-f", "compose.yaml")
        stack = (*base, "-f", "compose.app.yaml")
        command(*base, "config", "--quiet", env=environment)
        validate_config(json.loads(command(*stack, "config", "--format", "json", env=environment)), project, port)
        metadata = json.loads(command(
            "docker", "image", "inspect", "--format", "{{json .Config}}", "documind-backend:local", env=environment,
        ))
        cmd = metadata["Cmd"]
        assert cmd[cmd.index("--workers") + 1] == "1"
        assert cmd[cmd.index("--limit-concurrency") + 1] == "24"
        assert "--no-proxy-headers" in cmd and "--no-access-log" in cmd
        try:
            command(*stack, "up", "-d", "--no-build", "--wait", "--wait-timeout", "150", env=environment)
            compatibility = (
                "import os,sys,pymupdf,psycopg; assert sys.version_info[:3] == (3,14,3); "
                "assert os.getuid() != 0; assert psycopg.pq.__impl__ == 'binary'"
            )
            command(*stack, "exec", "-T", "backend", "python", "-c", compatibility, env=environment)
            command(*stack, "exec", "-T", "backend", "python", "-m", "pip", "check", env=environment)
            assert int(command(*stack, "exec", "-T", "frontend", "id", "-u", env=environment)) > 0
            migrations = command(
                *stack, "exec", "-T", "db", "psql", "-U", "documind_ci", "-d", "documind_ci",
                "-Atc", "SELECT version FROM schema_migrations ORDER BY version", env=environment,
            )
            assert migrations.splitlines() == sorted(path.name for path in (ROOT / "backend/migrations").glob("*.sql"))
            check_http(port)
            print("Compose, migrations, container users, Python, dependencies and HTTP smoke checks passed.")
        finally:
            log = command(*stack, "logs", "--no-color", "--tail", "80", env=environment, check=False)
            (output / "docker-smoke.log").write_text(log, encoding="utf-8")
            command(*stack, "stop", env=environment)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".ci-output/docker"))
    parser.add_argument("--port", type=int, default=18093)
    args = parser.parse_args()
    smoke(args.output, args.port)
