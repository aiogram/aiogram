.DEFAULT_GOAL := lint

package_dir := aiogram
tests_dir := tests
scripts_dir := scripts
examples_dir := examples
benchmarks_dir := benchmarks
differential_dir := differential
code_dir := $(package_dir) $(tests_dir) $(scripts_dir) $(examples_dir) $(benchmarks_dir) $(differential_dir)
reports_dir := reports

redis_connection := redis://localhost:6379
mongo_connection := mongodb://mongo:mongo@localhost:27017

# =================================================================================================
# Environment
# =================================================================================================

.PHONY: clean
clean:
	rm -rf `find . -name __pycache__`
	rm -f `find . -type f -name '*.py[co]' `
	rm -f `find . -type f -name '*~' `
	rm -f `find . -type f -name '.*~' `
	rm -rf `find . -name .pytest_cache`
	rm -rf *.egg-info
	rm -f report.html
	rm -f .coverage
	rm -rf {build,dist,site,.cache,.mypy_cache,.ruff_cache,reports}

.PHONY: install
install: clean
	uv sync --locked --all-extras --group dev --group test
	uv run pre-commit install

# =================================================================================================
# Code quality
# =================================================================================================

# CI runs the two halves in separate jobs: lint-python in Lint, lint-rust in Rust (tests.yml)
.PHONY: lint
lint: lint-python lint-rust

.PHONY: lint-python
lint-python:
	uv run ruff format --check --diff $(package_dir) $(tests_dir) $(scripts_dir) $(examples_dir) $(benchmarks_dir) $(differential_dir)
	uv run ruff check --show-fixes --preview $(package_dir) $(examples_dir) $(benchmarks_dir) $(differential_dir)
	uv run mypy --native-parser --num-workers 8 $(package_dir)
	# aiogram/types/custom.py has a `sys.platform == "win32"` branch that mypy prunes as
	# unreachable on Linux; this second pass type-checks it.
	uv run mypy --native-parser --num-workers 8 --platform win32 $(package_dir)
	# side scripts share names across adapters (sides/aiogram3/smoke.py, sides/aiogram4/smoke.py)
	uv run mypy --native-parser --explicit-package-bases $(differential_dir)
	$(MAKE) stubtest
	$(MAKE) typing
	uv run pre-commit run --all-files --show-diff-on-failure

# the restriction lints (unwrap_used, expect_used, panic, todo, unimplemented) are denied in
# Cargo.toml [workspace.lints.clippy]; clippy.toml allows them in tests only
.PHONY: lint-rust
lint-rust:
	cargo fmt --all --check
	cargo clippy --locked --workspace --all-targets -- -D warnings
	# the bench-only build (B-02): its global allocator replaces the decode tests' one
	cargo clippy --locked -p aiogram-core --all-targets --features alloc-stats -- -D warnings

# aiogram/_core/*.pyi is hand-written (PD-36, as pydantic-core does); stubtest checks it against
# the built extension. It walks the stub package, so it checks the root and every native
# submodule (aiogram._core.conv, ...); naming a submodule again fails as a duplicate module.
# Exceptions, if ever needed, go in an --allowlist file with a reason.
.PHONY: stubtest
stubtest:
	uv run python -m mypy.stubtest aiogram._core

# tests/typing/ holds mypy-only `assert_type` cases (never collected by pytest)
.PHONY: typing
typing:
	uv run mypy $(package_dir) $(tests_dir)/typing

.PHONY: lint-workflows
lint-workflows:
	uv run scripts/check_action_refs.py
	uvx zizmor --config .github/zizmor.yml .
	uvx --from actionlint-py actionlint

.PHONY: reformat
reformat:
	uv run ruff format $(code_dir)
	uv run ruff check --fix $(code_dir)

# =================================================================================================
# Tests
# =================================================================================================
.PHONY: test-run-services
test-run-services:
	@#docker-compose -f tests/docker-compose.yml -p aiogram3-dev up -d

.PHONY: test
test: test-run-services
	uv run pytest --cov=aiogram tests/ --redis $(redis_connection) --mongo $(mongo_connection)

.PHONY: test-coverage
test-coverage: test-run-services
	mkdir -p $(reports_dir)/tests/
	uv run pytest --cov=aiogram --html=$(reports_dir)/tests/index.html tests/ --redis $(redis_connection) --mongo $(mongo_connection)
	uv run coverage html -d $(reports_dir)/coverage

.PHONY: test-coverage-view
test-coverage-view:
	uv run coverage html -d $(reports_dir)/coverage
	uv run python -c "import webbrowser; webbrowser.open('file://$(shell pwd)/reports/coverage/index.html')"

# =================================================================================================
# Benchmarks
# =================================================================================================

# a release build of the native extension, then every case; extra flags go through args,
# e.g. `make bench args="--out benchmarks/results/local.json"`. The build counts native allocations
# (`alloc-stats`, B-02); `make bench features=` builds without it, to check its cost on timings.
bench_features ?= alloc-stats
features ?= $(bench_features)
.PHONY: bench
bench:
	uvx --from 'maturin>=1.14,<2' maturin develop --uv --release $(if $(features),--features $(features))
	uv run --no-sync python -m benchmarks run --cases all $(args)

# =================================================================================================
# Docs
# =================================================================================================

locales := uk_UA
locale_targets := $(addprefix docs-serve-, $(locales))
locales_pot := _build/gettext
docs_dir := docs

docs-gettext:
	uv run --extra docs bash -c 'cd $(docs_dir) && make gettext'
	uv run --extra docs bash -c 'cd $(docs_dir) && sphinx-intl update -p $(locales_pot) $(addprefix -l , $(locales))'
.PHONY: docs-gettext

docs-serve:
	uv run --extra docs sphinx-autobuild --watch aiogram/ --watch CHANGES.rst --watch README.rst docs/ docs/_build/ $(OPTS)
.PHONY: docs-serve

$(locale_targets): docs-serve-%:
	$(MAKE) docs-serve OPTS="-D language=$(subst docs-serve-,,$@)"
.PHONY: $(locale_targets)

# =================================================================================================
# Project
# =================================================================================================

# the native extension (crates/aiogram-core): `dev` is a fast debug build (`bench` builds the release one)
.PHONY: dev
dev:
	uvx --from 'maturin>=1.14,<2' maturin develop --uv

.PHONY: build
build: clean
	uv build

.PHONY: bump
bump:
	uv run python scripts/bump_version.py $(args)
	uv run python scripts/bump_versions.py
	cargo update --workspace
	uv lock

update-api:
	uv run butcher parse
	uv run butcher refresh
	uv run butcher apply all
	@$(MAKE) bump

.PHONY: towncrier-build
towncrier-build:
	uv run --extra docs towncrier build --yes

.PHONY: towncrier-draft
towncrier-draft:
	uv run --extra docs towncrier build --draft

.PHONY: towncrier-draft-github
towncrier-draft-github:
	mkdir -p dist
	uv run --extra docs towncrier build --draft | pandoc - -o dist/release.md

.PHONY: prepare-release
prepare-release: bump towncrier-build

.PHONY: release
release:
	git add .
	git commit -m "Release $(shell uv run python -c 'from aiogram import __version__; print(__version__)')"
	git tag v$(shell uv run python -c 'from aiogram import __version__; print(__version__)')
