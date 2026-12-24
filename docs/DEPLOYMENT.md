# Local deployment and development

Run commands from the workspace root unless a step changes directories. The Dockerized application was verified on Windows x86-64 using Docker Desktop with Linux containers and native Ollama.

## Prerequisites

Install [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) using Linux containers and start [Ollama for Windows](https://ollama.com/download/windows). Use a current Docker Compose release with [Compose file merge support](https://docs.docker.com/reference/compose-file/merge/). Keep Ollama listening on its default loopback address.

~~~powershell
winget install --id Docker.DockerDesktop --exact --source winget
winget install --id Ollama.Ollama --exact --source winget
~~~

Start Docker Desktop and Ollama, then install the two models once.

~~~powershell
ollama pull qwen2.5:1.5b
ollama pull embeddinggemma
ollama list
~~~

Native development and the host-side browser tests use [Python 3.14.3](https://www.python.org/downloads/release/python-3143/), [Node.js 24.13.1](https://nodejs.org/download/release/v24.13.1/), and Chrome or Edge. For versions that WinGet no longer lists, use the linked release installers.

~~~powershell
winget install --id Python.Python.3.14 --exact --version 3.14.3 --source winget
winget install --id OpenJS.NodeJS.LTS --exact --version 24.13.1 --source winget
~~~

From the workspace root in PowerShell, create the local environment file only if it does not already exist.

~~~powershell
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
~~~

Set a unique local `POSTGRES_PASSWORD` in a newly created `.env`. Keep existing credentials for an initialized volume. Changing the value in `.env` alone does not change the password stored by PostgreSQL. Keep the file private.

## Dockerized local application

The base Compose file defines PostgreSQL. The application overlay removes its published port and adds a one-shot migration service, a private FastAPI service, and a static NGINX frontend on `127.0.0.1:8080`. The migration must finish before FastAPI starts, and the frontend health check goes through the API proxy. The backend uses one non-root Python 3.14.3 worker with the existing processing limits. The frontend builds with `npm ci` under Node 24.13.1 and runs as non-root NGINX. The base image digests, Python wheel hashes, and npm lockfile fix the application build inputs.

If switching from native development, stop the native FastAPI and Vite processes in their own terminals. Back up the database before the first switch. Run from the workspace root.

~~~powershell
$stack = @('-f','compose.yaml','-f','compose.app.yaml')
docker compose @stack config --quiet
docker compose @stack build backend frontend
docker compose @stack up -d --no-build --wait --wait-timeout 180
docker compose @stack ps -a
~~~

Open `http://127.0.0.1:8080`, or the configured `FRONTEND_PORT`. Only the frontend port is published. The backend and database use Compose service names on the private project network. NGINX serves SPA refreshes and proxies `/api`, including reports. Use native mode for Swagger.

~~~powershell
curl.exe --fail http://127.0.0.1:8080/api/health
docker compose @stack logs --tail 60 db migrate backend frontend
docker compose @stack stop
docker compose @stack up -d --no-build --wait --wait-timeout 180
~~~

Use `docker compose @stack restart frontend backend` to restart existing application containers. Finish in-progress operations before switching modes. Compose gives PostgreSQL time to checkpoint and FastAPI time to drain requests. After changes to code, build the images again and run `up` so Compose applies the new image and waits for health. If startup fails, inspect `docker compose @stack ps -a` and the `migrate` logs. Fix the reported database or migration issue and rerun `up`. The health endpoint checks HTTP availability. Model operations also require Ollama and the installed models.

### Native Ollama from Docker Desktop

Compose defaults to `http://host.docker.internal:11434`. The backend permits that exact Docker Desktop hostname only through its container setting. Host and Origin checks still permit only local callers. For a custom frontend port, the default trust lists pick up that port automatically. If narrowing the trust lists manually, include `127.0.0.1:8001` for the internal backend health check.

On a Docker Desktop host, check connectivity from the backend network before troubleshooting inference.

~~~powershell
docker compose @stack exec -T backend python -c 'import urllib.request; print(urllib.request.urlopen("http://host.docker.internal:11434/api/version",timeout=5).read().decode())'
docker compose @stack exec -T backend python -c 'import json,urllib.request; print([m["name"] for m in json.load(urllib.request.urlopen("http://host.docker.internal:11434/api/tags",timeout=5))["models"]])'
~~~

If the lookup or connection fails, confirm native Ollama responds at `http://127.0.0.1:11434/api/version` and check Docker Desktop networking or firewall settings. Use native development mode on machines where Docker Desktop cannot reach the loopback listener. Keep Ollama on loopback and use the same two models in both modes. This setup uses one native model service and no separate model storage in Docker.

## Native development

When switching from Dockerized mode, stop the overlay services first. Then restore the native database port using the base Compose file.

~~~powershell
$stack = @('-f','compose.yaml','-f','compose.app.yaml')
docker compose @stack stop
docker compose up -d --wait db
~~~

From the workspace root, set up the backend once and apply migrations.

~~~powershell
Set-Location backend
py -3.14 -m venv .venv
& .\.venv\Scripts\python.exe --version
& .\.venv\Scripts\python.exe -m pip install --upgrade pip==26.3.1
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m app.migrate
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --workers 1 --limit-concurrency 24 --no-access-log --no-proxy-headers
~~~

Check that the Python version printed is 3.14.3. In a second terminal from the workspace root, run the frontend.

~~~powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
~~~

Open `http://127.0.0.1:5173`. Native FastAPI exposes Swagger at `http://127.0.0.1:8001/docs`. Use Ctrl+C in each terminal to stop the processes. `docker compose stop db` stops the database and keeps the volume.

## Database backup and restoration

Both modes use Compose project `documind-ai` and the named volume `documind-ai_postgres_data` by default. Switching modes can recreate the PostgreSQL container to change its port mapping while keeping the same attached volume. Use only one mode at a time for this project. Avoid changing the Compose project name for regular use. A different project name creates a separate volume.

The following uses the base Compose file to address the database service in the default project. Run the backup with PostgreSQL running. The dump is copied out using Compose so PowerShell does not transcode its binary format.

~~~powershell
New-Item -ItemType Directory -Force .\backups | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$dump = "documind-$stamp.dump"
docker compose exec -T db sh -c 'pg_dump --format=custom --no-owner --no-acl -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f "$1"' sh "/tmp/$dump"
if ($LASTEXITCODE -ne 0) { throw 'Database backup failed.' }
docker compose cp "db:/tmp/$dump" ".\backups\$dump"
~~~

Restore to a new, empty database in the same PostgreSQL service. Keep and back up the original database. Choose a unique database name if `documind_restored` already exists.

~~~powershell
docker compose cp ".\backups\$dump" "db:/tmp/$dump"
docker compose exec -T db sh -c 'createdb -U "$POSTGRES_USER" documind_restored'
if ($LASTEXITCODE -ne 0) { throw 'Choose a new database name before restoring.' }
docker compose exec -T db sh -c 'pg_restore --exit-on-error --no-owner --no-acl -U "$POSTGRES_USER" -d documind_restored "$1"' sh "/tmp/$dump"
~~~

After verifying the restored database, set `POSTGRES_DB=documind_restored` in the local environment for the processes you want to use it. Restart those processes and run the migration check. Keep dumps private. Use `stop` for ordinary shutdown, and keep the PostgreSQL volume intact.

## Verification and security

See [continuous integration](../CI.md) for the pinned Linux setup, isolated PostgreSQL tests, browser checks, security audits, and GitHub verification steps.

Run the test suite using the native prerequisites. From the workspace root:

~~~powershell
Push-Location backend
$env:DOCUMIND_TEST_DATABASE = '1'
& .\.venv\Scripts\python.exe -m pytest -q
Pop-Location
& .\backend\.venv\Scripts\python.exe -m pytest evaluation -q
Push-Location frontend
npm.cmd test
npm.cmd run build
Pop-Location
~~~

To reproduce Docker verification, use a new Compose project, a private environment file with separate credentials, and an unused frontend port. Copy `.env.example` to `.env.verify` if it does not exist, set a unique scratch `POSTGRES_PASSWORD`, and set `FRONTEND_PORT=18092` in that file. Use a new project name and a fresh output directory for each run. Leave the normal application project running if desired.

~~~powershell
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$output = "evaluation/reports/docker-check-$stamp"
$check = @('--env-file','.env.verify','-p',"documind-verify-$stamp",'-f','compose.yaml','-f','compose.app.yaml')
docker compose @check build backend frontend
docker compose @check up -d --no-build --wait --wait-timeout 180
& .\backend\.venv\Scripts\python.exe -m evaluation.verify_docker --frontend http://127.0.0.1:18092 --output $output
docker compose @check stop
docker compose @check up -d --no-build --wait --wait-timeout 180
& .\backend\.venv\Scripts\python.exe -m evaluation.verify_docker --frontend http://127.0.0.1:18092 --output $output --after-restart
docker compose @check stop
~~~

The verifier expects an empty library for the first run and preserves the synthetic reports. Normal use is for one trusted user on the local machine. Review the [security boundary](../backend/SECURITY.md) before changing any bind address or sharing the app.
