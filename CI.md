# Continuous integration

[CI](.github/workflows/ci.yml) runs on pushes to main or master, pull requests, and manual dispatch. Four independent jobs run in parallel on standard Ubuntu 24.04 runners with read-only repository permissions. A newer run cancels a superseded run for the same event and ref. Restricting the push trigger to the usual default branch names avoids duplicate runs on feature branch pushes with an open pull request. Update that filter if the default branch has a different name. The workflow builds and loads local images on the runner for verification.

| Required check | Responsibility | Timeout |
|---|---|---:|
| Backend and pgvector | Python 3.14.3, hash-locked Linux environment, unit and API tests, security and report tests, migrations, PostgreSQL integration and deterministic evaluation tests, dependency consistency and audit | 15 min |
| Frontend and browser | Node.js 24.13.1, `npm ci`, Playwright-managed Chromium, mocked API browser tests, production build, npm advisory audit | 15 min |
| Docker build and smoke | Both release images, resolved Compose security configuration, migration ordering, non-root users, Python version and binary dependencies, frontend routing and local API health | 20 min |
| Workflow lint and repository hygiene | Checksum-verified actionlint, tracked-path policy, redacted Gitleaks scan of Git history | 8 min |

The integration job uses a new PostgreSQL 17 and pgvector service on a runner-assigned port. The CI-only credentials have no use outside the runner. The job applies the checked-in migrations, then the integration fixtures use temporary schemas. Missing or skipped integration cases fail the job.

Python dependencies and npm downloads use lockfile-keyed caches. Image builds use scoped BuildKit layer caches. Pull requests can read compatible caches, and build cache export errors are tolerated. A rough estimate for a cold hosted run is **4–8 minutes of wall time** after runner allocation. The hosted runtime, cache behavior, and queueing still need measurement.

### Versions and failure criteria

The workflow pins each Action to its verified release commit. The release tags are checkout **7.0.1**, setup-python **7.1.0**, setup-node **7.2.0**, upload-artifact **7.0.2**, setup-buildx **4.4.1**, and build-push **7.4.0**. It also pins actionlint **1.7.12** with its release checksum, Gitleaks **8.30.0** by image digest, and pip-audit **2.10.1**. The PostgreSQL integration service uses a pinned digest. The Docker smoke test uses the existing application Compose configuration.

- Test failures, missing or skipped PostgreSQL integration tests, migration failures, failed builds, and failed container checks block CI.
- Python dependency installation verifies wheel hashes. `pip check` rejects dependency conflicts, and `pip-audit --strict` fails for reported vulnerabilities or audit collection errors. `npm audit --audit-level=moderate` fails for moderate-or-higher advisories and audit errors. Update dependencies through a reviewed code change.
- The repository policy blocks tracked local environment files, private PDFs and dumps, model weights, and common build and tool artifacts. Gitleaks exits nonzero for detected secrets. Review any finding and rotate an exposed credential before publishing. An advisory audit, path policy, or secret scanner covers only its own checks.
- See the failed job's log first. Python JUnit results and browser JUnit results are retained for five days, along with browser failure screenshots and isolated Docker service logs on failure. The workflow uses synthetic input and an explicit artifact allowlist.

### Run equivalent checks locally

Use Bash on a Linux test machine for the same Python wheel lock and Playwright installation as CI. Start from the repository root with Python **3.14.3**, Node.js **24.13.1**, Docker, and Docker Compose available. For Windows, the existing [native development instructions](docs/DEPLOYMENT.md#native-development) describe the native Python environment and Chrome setup.

~~~bash
python3.14 -m venv .venv
source .venv/bin/activate
python -c 'import sys; assert sys.version_info[:3] == (3, 14, 3)'
mkdir -p .ci-output
grep '^pip==' backend/requirements-container.lock > .ci-output/installer.lock
python -m pip install --require-hashes --only-binary=:all: -r .ci-output/installer.lock
python -m pip install --require-hashes --only-binary=:all: -r backend/requirements-ci.lock
python -m pip check
(cd backend && python -m pytest -q tests --ignore=tests/test_postgres.py)
python -m pytest -q evaluation/tests
~~~

Run integration tests against a scratch PostgreSQL container. This example uses loopback port 55493 and temporary storage. It does not use the project's Compose volume.

~~~bash
(
  set -e
  db_name="documind-ci-postgres-$$"
  docker run -d --name "$db_name" --tmpfs /var/lib/postgresql/data \
    -p 127.0.0.1:55493:5432 \
    -e POSTGRES_USER=documind_ci -e POSTGRES_PASSWORD=documind-ci-only -e POSTGRES_DB=documind_ci \
    pgvector/pgvector:pg17-bookworm@sha256:b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd
  trap 'docker stop "$db_name" >/dev/null' EXIT
  for attempt in {1..30}; do
    if docker exec "$db_name" pg_isready -h 127.0.0.1 -U documind_ci -d documind_ci; then break; fi
    sleep 1
  done
  docker exec "$db_name" pg_isready -h 127.0.0.1 -U documind_ci -d documind_ci
  export DATABASE_URL=''
  export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=55493 POSTGRES_USER=documind_ci
  export POSTGRES_PASSWORD=documind-ci-only POSTGRES_DB=documind_ci DOCUMIND_TEST_DATABASE=1
  cd backend
  python -m app.migrate
  python -m pytest -q tests/test_postgres.py --junitxml=../.ci-output/postgres.xml
)
~~~

~~~bash
(
  cd frontend
  npm ci --no-audit --no-fund
  npx --no-install playwright install --with-deps chromium
  DOCUMIND_TEST_BROWSER=chromium npm test
  npm run build
  npm audit --audit-level=moderate
)
docker build -t documind-backend:local backend
docker build -t documind-frontend:local frontend
python scripts/ci_docker_smoke.py
~~~

The smoke script validates both Compose configurations with scratch settings, starts a uniquely named project, and checks the built stack without Ollama. It stops its own services and leaves the scratch volume intact. Use `--port` with another unused loopback port if 18093 is occupied. The default local logs are under `.ci-output/docker`.

Run `actionlint .github/workflows/ci.yml` using the pinned release, and run `python scripts/ci_repository_check.py` in the Git checkout. Audit the installed Python environment with pip-audit in a separate environment.

~~~bash
python3.14 -m venv .ci-output/audit
.ci-output/audit/bin/python -m pip install --only-binary=:all: pip-audit==2.10.1
.ci-output/audit/bin/python -m pip_audit --strict --path "$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
docker run --rm --network none --read-only \
  --env GIT_CONFIG_COUNT=1 --env GIT_CONFIG_KEY_0=safe.directory --env GIT_CONFIG_VALUE_0=/repo \
  --volume "$PWD:/repo:ro" \
  ghcr.io/gitleaks/gitleaks:v8.30.0@sha256:691af3c7c5a48b16f187ce3446d5f194838f91238f27270ed36eef6359a574d9 \
  git --redact=100 --no-banner --log-level=error /repo
~~~

### Live AI evaluation

Routine evaluation tests check data loading, scoring, metrics, configuration, and reports with deterministic fixtures. Browser tests mock the APIs, and the Docker smoke test checks availability and security boundaries. These tests cannot measure answer quality or live model performance. Real-model evaluation is a separate local step with PostgreSQL, the existing local Ollama models, and a fresh output directory. See the [evaluation README](evaluation/README.md) and [held-out evaluation guide](evaluation/PHASE63.md).

~~~powershell
$reportDir = "evaluation/reports/ci-live-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
& .\backend\.venv\Scripts\python.exe -m evaluation.phase63 regression --profiles quotes_verified --output $reportDir
~~~

### After the repository is published

1. Review the files staged for the first commit, particularly `.env`, private PDFs, backups, and evaluation output. Run the hygiene check and Gitleaks on the resulting local history before uploading it.
2. Put the workflow on the default branch. In **Settings → Actions → General**, enable the pinned actions if repository policy restricts them. In **Actions → CI**, inspect the first push run or choose **Run workflow** for the default branch.
3. Confirm all four jobs pass. In the backend log, confirm the integration count is positive with zero skips. Check the browser and Python artifacts, service startup, image cache messages, and audit results. Verify a pull request also receives the four checks. Runner allocation, hosted caching, artifact upload, and fork or repository policies require these hosted runs.
4. Under **Settings → Rules → Rulesets** or **Settings → Branches**, protect the default branch and require the four check names from a successful run. If your repository plan provides branch protection, require pull requests and select the checks emitted by GitHub Actions. [Required status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

