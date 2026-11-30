.PHONY: install lint lint-backend typecheck typecheck-backend test test-backend check-backend build dev-frontend dev-backend check-frontend test-e2e

install:
	pnpm install --frozen-lockfile
	uv sync --frozen --all-packages --group dev

lint: lint-backend
	pnpm --filter frontend lint

lint-backend:
	uv run --frozen --package greenapple-backend ruff check backend
	uv run --frozen --package greenapple-backend ruff format --check backend

typecheck: typecheck-backend
	pnpm --filter frontend typecheck

typecheck-backend:
	uv run --frozen --package greenapple-backend mypy --config-file backend/pyproject.toml backend/app backend/tests

test: test-backend
	pnpm --filter frontend test

test-backend:
	uv run --frozen --package greenapple-backend pytest backend/tests

check-backend: lint-backend typecheck-backend test-backend

build:
	pnpm --filter frontend build

dev-frontend:
	pnpm --filter frontend dev

dev-backend:
	uv run --frozen --package greenapple-backend uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers

.PHONY: check-ios
check-ios:
	cd ios/GreenAppleCore && swift test
	xcodebuild -quiet -project ios/GreenApple.xcodeproj -scheme GreenApple \
		-destination 'generic/platform=iOS Simulator' -derivedDataPath ios/DerivedData \
		CODE_SIGNING_ALLOWED=NO build

check-frontend:
	pnpm --filter frontend format:check
	pnpm --filter frontend lint
	pnpm --filter frontend typecheck
	pnpm --filter frontend test
	pnpm --filter frontend build

# Build first so browser tests always exercise the current production output.
test-e2e: build
	pnpm --filter frontend test:e2e

# Override COMPOSE with the Docker Desktop plugin path if it is not on PATH.
COMPOSE ?= docker compose
.PHONY: infra-up infra-down infra-check
infra-up:
	python3 scripts/init-infra-env.py
	$(COMPOSE) up --build -d --wait --wait-timeout 120

infra-down:
	$(COMPOSE) down

infra-check:
	COMPOSE='$(COMPOSE)' python3 scripts/check-infra.py

.PHONY: dev-worker
dev-worker:
	uv run --frozen --package greenapple-backend python -m app.jobs.worker

BACKUP_ENV_FILE ?= deploy/.env.prod
PROD_COMPOSE = $(COMPOSE) -f deploy/docker-compose.prod.yml --env-file $(BACKUP_ENV_FILE)
.PHONY: prod-build prod-up prod-down prod-logs prod-ps prod-convert-evidence
prod-build:
	$(PROD_COMPOSE) build

# Stop writers before migrations; rerun completed jobs even for config-only releases.
prod-up:
# The pre-rename pei-prod project uses the same pinned volumes: never run both.
	@if docker ps -q --filter label=com.docker.compose.project=pei-prod | grep -q .; then \
		echo 'FAIL the old pei-prod project is still running; stop it first (docs/OPERATIONS.md section 4)'; exit 1; fi
	$(PROD_COMPOSE) stop monitor backup reverse_proxy frontend backend worker
	$(PROD_COMPOSE) rm -f migrate minio-init
	$(PROD_COMPOSE) up -d --wait --wait-timeout 180 frontend backend worker reverse_proxy
# A full backup can exceed the app startup wait; monitor its health separately.
	$(PROD_COMPOSE) up -d --no-deps backup monitor
# The Cloudflare tunnel runs only when deploy/.env.prod sets COMPOSE_PROFILES=tunnel.
	if $(PROD_COMPOSE) config --services | grep -qx tunnel; then $(PROD_COMPOSE) up -d --no-deps tunnel; fi
	$(MAKE) prod-convert-evidence

# Idempotent: converts receipt images still stored in the older three-copy layout.
prod-convert-evidence:
	$(PROD_COMPOSE) exec -T worker python -m app.evidence.convert

prod-down:
	$(PROD_COMPOSE) down

prod-logs:
	$(PROD_COMPOSE) logs --tail 100 -f

prod-ps:
	$(PROD_COMPOSE) ps -a

.PHONY: backup-now backup-status restore-drill test-backup
backup-now:
	@$(PROD_COMPOSE) exec -T backup python /opt/backup/backup.py run

backup-status:
	@$(PROD_COMPOSE) exec -T backup python /opt/backup/backup.py status

restore-drill:
	@COMPOSE='$(COMPOSE)' BACKUP_ENV_FILE='$(BACKUP_ENV_FILE)' bash scripts/restore-drill.sh $(SNAPSHOT)

test-backup:
	uv run --frozen --package greenapple-backend python -m unittest discover -s scripts/backup/tests -v
	uv run --frozen --package greenapple-backend python scripts/backup/tests/check_compose.py

.PHONY: monitor-status monitor-test-alert
monitor-status:
	@$(PROD_COMPOSE) exec -T monitor python -m app.monitoring status

monitor-test-alert:
	@$(PROD_COMPOSE) exec -T monitor python -m app.monitoring test-alert

.PHONY: smoke test-exposure
smoke:
	pnpm --filter frontend exec playwright test --config playwright.smoke.config.ts

test-exposure:
	bash -n scripts/check-exposure.sh
	python3 -m unittest discover -s scripts/tests -v
