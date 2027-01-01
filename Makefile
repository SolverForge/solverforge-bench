# SolverForge Bench Makefile
# Benchmark build and validation workflow.

# ============== Colors & Symbols ==============
GREEN := \033[92m
EMERALD := \033[38;2;16;185;129m
CYAN := \033[96m
YELLOW := \033[93m
RED := \033[91m
GRAY := \033[90m
BOLD := \033[1m
RESET := \033[0m

CHECK := OK
CROSS := FAIL
ARROW := =>
PROGRESS := ..

# ============== Project Metadata ==============
VERSION := $(shell sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)

HOST_PYTHON ?= python3.14
VENV ?= $(CURDIR)/.venv
PYTHON ?= $(VENV)/bin/python3
PIP ?= $(VENV)/bin/pip
SOLVERFORGE_PY_REQUIREMENT := solverforge==0.8.2
DATABASE_URL ?= $(if $(BENCH_DATABASE_URL),$(BENCH_DATABASE_URL),postgresql://postgres@localhost/solverforge_bench)
SQLX ?= sqlx
DB_RESET_FLAGS ?= -y -f
BENCH_ARGS ?=
BENCH_CONFIG ?=
NIGHTLY_ARGS ?=
# Terminal presentation: auto (default) = live dashboard on a terminal,
# machine output when redirected. Override with plain|verbose|quiet|live.
BENCH_DISPLAY ?= auto
DISPLAY_CTL := "$(PYTHON)" scripts/run_benchmark_display.py
BENCH_DISPLAY_FLAG := $(if $(filter-out auto,$(BENCH_DISPLAY)),--display $(BENCH_DISPLAY),)
DISPLAY_LAUNCHER := $(DISPLAY_CTL) $(BENCH_DISPLAY_FLAG)
# Build-step output: V=1 streams raw tool output; the default logs to
# $(BUILD_LOG_DIR) and prints one ok/fail line per step.
V ?= 0
BUILD_LOG_DIR ?= logs/build
PRESENTATION_OUT ?= build/presentation
GUARDRAIL_ARGS ?=
SOLVERFORGE_PY_GUARDRAIL_ARGS ?=
SOLVERFORGE_PY_GUARDRAIL_OUTPUT_DIR ?= build/solverforge-py-guardrails
BENCH_CONFIG_ARG = $(if $(BENCH_CONFIG),--config "$(BENCH_CONFIG)",)
NIGHTLY_CONFIG_ARG = $(if $(findstring --config,$(NIGHTLY_ARGS)),,$(if $(BENCH_CONFIG),--config "$(BENCH_CONFIG)",--config "benchmark.nightly.example.toml"))
BENCH_DB_ARGS := --postgres-url "$(DATABASE_URL)"
BENCH_PYTHONPATH := src:list-variable/cvrp/src:scalar-variable/employee-scheduling/src:scalar-variable/job-shop-scheduling/src:huge-scale/hospital-scale/src:huge-scale/delivery-scale/src
BENCH_CPU ?=
# Each suite defaults to its own physical core: the first logical CPU lscpu
# lists for each core, in core order. Hyperthread siblings share execution
# units and caches, so two suites on siblings slow each other down. A host
# with fewer physical cores than the suite asks for stops with an error.
BENCH_CORE_CPUS := $(shell lscpu -p=CPU,CORE 2>/dev/null | awk -F, '$$1 ~ /^[0-9]/ && !seen[$$2]++ {print $$1}')
bench_core_cpu = $(or $(word $(1),$(BENCH_CORE_CPUS)),$(error physical core $(1) not found (lscpu lists: $(or $(BENCH_CORE_CPUS),none)); set BENCH_CPU or the suite's *_BENCH_CPU))
CVRP_BENCH_CPU ?= $(if $(BENCH_CPU),$(BENCH_CPU),$(call bench_core_cpu,1))
EMPLOYEE_BENCH_CPU ?= $(if $(BENCH_CPU),$(BENCH_CPU),$(call bench_core_cpu,2))
JOBSHOP_BENCH_CPU ?= $(if $(BENCH_CPU),$(BENCH_CPU),$(call bench_core_cpu,3))
HOSPITAL_SCALE_BENCH_CPU ?= $(if $(BENCH_CPU),$(BENCH_CPU),$(call bench_core_cpu,4))
DELIVERY_SCALE_BENCH_CPU ?= $(if $(BENCH_CPU),$(BENCH_CPU),$(call bench_core_cpu,5))
BENCH_LOCK_DIR ?= /tmp
CVRP_BENCH_LOCK ?= $(BENCH_LOCK_DIR)/solverforge-bench-cpu-$(CVRP_BENCH_CPU).lock
EMPLOYEE_BENCH_LOCK ?= $(BENCH_LOCK_DIR)/solverforge-bench-cpu-$(EMPLOYEE_BENCH_CPU).lock
JOBSHOP_BENCH_LOCK ?= $(BENCH_LOCK_DIR)/solverforge-bench-cpu-$(JOBSHOP_BENCH_CPU).lock
HOSPITAL_SCALE_BENCH_LOCK ?= $(BENCH_LOCK_DIR)/solverforge-bench-cpu-$(HOSPITAL_SCALE_BENCH_CPU).lock
DELIVERY_SCALE_BENCH_LOCK ?= $(BENCH_LOCK_DIR)/solverforge-bench-cpu-$(DELIVERY_SCALE_BENCH_CPU).lock
BENCH_ENV_COMMON := OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONPATH=$(BENCH_PYTHONPATH) $(if $(filter-out auto,$(BENCH_DISPLAY)),BENCH_DISPLAY=$(BENCH_DISPLAY),)
PINNED_CVRP_BENCH = taskset -c $(CVRP_BENCH_CPU) env $(BENCH_ENV_COMMON) BENCH_CPU=$(CVRP_BENCH_CPU) BENCH_LOCK=$(CVRP_BENCH_LOCK)
PINNED_EMPLOYEE_BENCH = taskset -c $(EMPLOYEE_BENCH_CPU) env $(BENCH_ENV_COMMON) BENCH_CPU=$(EMPLOYEE_BENCH_CPU) BENCH_LOCK=$(EMPLOYEE_BENCH_LOCK)
PINNED_JOBSHOP_BENCH = taskset -c $(JOBSHOP_BENCH_CPU) env $(BENCH_ENV_COMMON) BENCH_CPU=$(JOBSHOP_BENCH_CPU) BENCH_LOCK=$(JOBSHOP_BENCH_LOCK)
PINNED_HOSPITAL_SCALE_BENCH = taskset -c $(HOSPITAL_SCALE_BENCH_CPU) env $(BENCH_ENV_COMMON) BENCH_CPU=$(HOSPITAL_SCALE_BENCH_CPU) BENCH_LOCK=$(HOSPITAL_SCALE_BENCH_LOCK)
PINNED_DELIVERY_SCALE_BENCH = taskset -c $(DELIVERY_SCALE_BENCH_CPU) env $(BENCH_ENV_COMMON) BENCH_CPU=$(DELIVERY_SCALE_BENCH_CPU) BENCH_LOCK=$(DELIVERY_SCALE_BENCH_LOCK)
# The thread study pins every thread count, 1 included, to the same CPU set:
# one logical CPU per physical core by default, so threads never share a core.
THREAD_STUDY_CPUS ?= 4,6,8,10
THREAD_STUDY_CONFIG ?= benchmark.thread-study.toml
THREAD_STUDY_DIR ?= build/thread-study
THREAD_STUDY_LOCK ?= $(BENCH_LOCK_DIR)/solverforge-bench-thread-study.lock
PINNED_THREAD_STUDY := taskset -c $(THREAD_STUDY_CPUS) env $(BENCH_ENV_COMMON) BENCH_CPU=$(THREAD_STUDY_CPUS) BENCH_LOCK=$(THREAD_STUDY_LOCK)

CVRP_ROOT := list-variable/cvrp
CVRP_SOLVERFORGE_DIR := $(CVRP_ROOT)/src/cvrp_bench/solver/solverforge
CVRP_TIMEFOLD_POM := $(CVRP_ROOT)/src/cvrp_bench/solver/timefold/pom.xml
CVRP_ORTOOLS_DIR := $(CVRP_ROOT)/src/cvrp_bench/solver/ortools
CVRP_OPTIMARU_DIR := $(CVRP_ROOT)/src/cvrp_bench/solver/optimaru

EMPLOYEE_ROOT := scalar-variable/employee-scheduling
EMPLOYEE_SOLVERFORGE_DIR := $(EMPLOYEE_ROOT)/src/employee_scheduling_bench/solver/solverforge_nrp
EMPLOYEE_TIMEFOLD_POM := $(EMPLOYEE_ROOT)/src/employee_scheduling_bench/solver/timefold/pom.xml
EMPLOYEE_ORTOOLS_DIR := $(EMPLOYEE_ROOT)/src/employee_scheduling_bench/solver/ortools
EMPLOYEE_OPTIMARU_DIR := $(EMPLOYEE_ROOT)/src/employee_scheduling_bench/solver/optimaru
JOBSHOP_ROOT := scalar-variable/job-shop-scheduling
JOBSHOP_SOLVERFORGE_DIR := $(JOBSHOP_ROOT)/src/job_shop_bench/solver/solverforge_jssp
JOBSHOP_TIMEFOLD_POM := $(JOBSHOP_ROOT)/src/job_shop_bench/solver/timefold/pom.xml
JOBSHOP_ORTOOLS_DIR := $(JOBSHOP_ROOT)/src/job_shop_bench/solver/ortools
JOBSHOP_OPTIMARU_DIR := $(JOBSHOP_ROOT)/src/job_shop_bench/solver/optimaru
HOSPITAL_SCALE_ROOT := huge-scale/hospital-scale
HOSPITAL_SCALE_SOLVERFORGE_DIR := $(HOSPITAL_SCALE_ROOT)/src/hospital_scale_bench/solver/solverforge_hospital
HOSPITAL_SCALE_TIMEFOLD_POM := $(HOSPITAL_SCALE_ROOT)/src/hospital_scale_bench/solver/timefold/pom.xml
HOSPITAL_SCALE_ORTOOLS_DIR := $(HOSPITAL_SCALE_ROOT)/src/hospital_scale_bench/solver/ortools
HOSPITAL_SCALE_OPTIMARU_DIR := $(HOSPITAL_SCALE_ROOT)/src/hospital_scale_bench/solver/optimaru
DELIVERY_SCALE_ROOT := huge-scale/delivery-scale
DELIVERY_SCALE_SOLVERFORGE_DIR := $(DELIVERY_SCALE_ROOT)/src/delivery_scale_bench/solver/solverforge_deliveries
DELIVERY_SCALE_TIMEFOLD_POM := $(DELIVERY_SCALE_ROOT)/src/delivery_scale_bench/solver/timefold/pom.xml
DELIVERY_SCALE_ORTOOLS_DIR := $(DELIVERY_SCALE_ROOT)/src/delivery_scale_bench/solver/ortools
DELIVERY_SCALE_OPTIMARU_DIR := $(DELIVERY_SCALE_ROOT)/src/delivery_scale_bench/solver/optimaru
DASH_ROOT := dash
ORTOOLS_VERSION ?= 9.15.6755
ORTOOLS_ARCHIVE ?= or-tools_amd64_opensuse-leap_cpp_v$(ORTOOLS_VERSION).tar.gz
ORTOOLS_URL ?= https://github.com/google/or-tools/releases/download/v9.15/$(ORTOOLS_ARCHIVE)
ORTOOLS_ROOT ?= $(CURDIR)/build/ortools/or-tools_x86_64_openSUSE-15.6_cpp_v$(ORTOOLS_VERSION)
# optimaru: the open-source (Apache-2.0) sdist of one pinned release, compiled
# locally into each suite's native adapter. Built from source on purpose: the
# adapters run the published engine code on this machine, never a prebuilt
# wheel and never optimaru's hosted API.
OPTIMARU_VERSION ?= 0.19.1
OPTIMARU_SDIST ?= optimaru-$(OPTIMARU_VERSION).tar.gz
OPTIMARU_SDIST_URL ?= https://files.pythonhosted.org/packages/73/cc/142a79bb2515d8a97c7e8314c29be687947d451dbc55d0b93c54e52aa984/$(OPTIMARU_SDIST)
OPTIMARU_SDIST_SHA256 ?= d7f8046a0ab6430f2d85c3368bcc68269db5a198421439025b03372a76885a69
OPTIMARU_ROOT ?= $(CURDIR)/build/optimaru/optimaru-$(OPTIMARU_VERSION)
OPTIMARU_CMAKE_ARGS = -DCMAKE_BUILD_TYPE=Release -DCMAKE_MODULE_PATH="$(CURDIR)/cmake" -DOPTIMARU_ROOT="$(OPTIMARU_ROOT)"
JAVA_HOME_FOR_MAVEN ?= $(shell dirname "$$(dirname "$$(readlink -f "$$(command -v java)")")")
MAVEN_ENV := JAVA_HOME="$(JAVA_HOME_FOR_MAVEN)" PATH="$(JAVA_HOME_FOR_MAVEN)/bin:$(PATH)"

.PHONY: \
	help banner venv install-python-deps build-cvrp build-cvrp-python-deps build-cvrp-solverforge build-cvrp-timefold build-cvrp-ortools build-cvrp-optimaru \
	build-employee-scheduling build-employee-scheduling-solverforge build-employee-scheduling-timefold build-employee-scheduling-ortools build-employee-scheduling-optimaru \
	build-job-shop-scheduling build-job-shop-scheduling-solverforge build-job-shop-scheduling-timefold build-job-shop-scheduling-ortools build-job-shop-scheduling-optimaru \
	bench-cvrp bench-cvrp-db bench-cvrp-quick bench-cvrp-quick-db \
	bench-cvrp-solverforge bench-cvrp-solverforge-db \
	bench-cvrp-solverforge-quick bench-cvrp-solverforge-quick-db \
	bench-employee-scheduling bench-employee-scheduling-db \
	bench-employee-scheduling-quick bench-employee-scheduling-quick-db \
	bench-employee-scheduling-solverforge bench-employee-scheduling-solverforge-db \
	bench-employee-scheduling-solverforge-quick bench-employee-scheduling-solverforge-quick-db \
	bench-job-shop-scheduling bench-job-shop-scheduling-db \
	bench-job-shop-scheduling-quick bench-job-shop-scheduling-quick-db \
	bench-job-shop-scheduling-solverforge bench-job-shop-scheduling-solverforge-db \
	bench-job-shop-scheduling-solverforge-quick bench-job-shop-scheduling-solverforge-quick-db \
	build-hospital-scale build-hospital-scale-solverforge build-hospital-scale-timefold build-hospital-scale-ortools build-hospital-scale-optimaru \
	bench-hospital-scale bench-hospital-scale-db bench-hospital-scale-quick bench-hospital-scale-quick-db \
	build-delivery-scale build-delivery-scale-solverforge build-delivery-scale-timefold build-delivery-scale-ortools build-delivery-scale-optimaru \
	bench-delivery-scale bench-delivery-scale-db bench-delivery-scale-quick bench-delivery-scale-quick-db \
	bench-nightly-db bench-nightly-manual \
	reaudit-legacy-publication \
	verify-benchmark-contracts verify-benchmark-presentation verify-reference-catalogs preview-presentation refresh-reference-sources load-reference-catalogs verify-fair-start verify-fair-start-rows verify-solverforge-config-parity verify-stock-solverforge-guardrails \
	verify-solverforge-py-guardrail-contract verify-solverforge-py-smoke verify-solverforge-py-comparison verify-solverforge-py-release \
	validate-cvrp validate-employee-scheduling validate-employee-model-parity validate-job-shop-scheduling \
	validate-hospital-scale validate-hospital-scale-model-parity \
	validate-delivery-scale validate-delivery-scale-model-parity \
	thread-study thread-study-report \
	db-check db-create db-migrate db-reset normalize-results \
	dash-setup dash-server dash-warehouse-check dash-smoke dash-test

# ============== Default Target ==============
.DEFAULT_GOAL := help

# $(call status,message) prints a progress line.
status = @printf -- "$(CYAN)$(ARROW)$(RESET) %s\n" "$(1)"

# $(call step,name,command) runs one build step quietly: a cyan header, an
# ok/fail line, and the tool output captured to $(BUILD_LOG_DIR) (last 25
# lines shown on failure). V=1 streams the raw output instead. The comma-free
# commands below are a hard constraint of $(call).
define step
@mkdir -p "$(CURDIR)/$(BUILD_LOG_DIR)"; \
step_log="$(CURDIR)/$(BUILD_LOG_DIR)/$(strip $(1)).log"; \
if [ "$(V)" = "1" ]; then \
	printf -- "$(CYAN)$(ARROW)$(RESET) %s\n" "$(strip $(1))"; \
	$(2); \
elif ( $(2) ) >"$$step_log" 2>&1; then \
	printf -- "  $(GREEN)ok$(RESET)    %s\n" "$(strip $(1))"; \
else \
	step_rc=$$?; \
	printf -- "  $(RED)fail$(RESET)  %s — last output:\n" "$(strip $(1))"; \
	tail -n 25 "$$step_log" || true; \
	printf -- "  $(GRAY)full log: $$step_log$(RESET)\n"; \
	exit $$step_rc; \
fi
endef

# $(call help_item,target,description) prints one help row.
help_item = printf -- "  $(GREEN)%-48s$(RESET) %s\n" "$(1)" "$(2)"
help_section = printf -- "\n$(CYAN)$(BOLD)%s$(RESET)\n" "$(1)"

help: banner
	@$(call help_section,Setup)
	@$(call help_item,install-python-deps,Create or refresh the root .venv)
	@$(call help_item,venv,Create the root .venv only)
	@$(call help_section,CVRP)
	@$(call help_item,validate-cvrp,Validate bundled .vrp/.sol pairs)
	@$(call help_item,build-cvrp,Build all CVRP solver integrations)
	@$(call help_item,bench-cvrp-quick[-db],Quick CVRP sample run)
	@$(call help_item,bench-cvrp-solverforge-quick[-db],SolverForge-only CVRP smoke run)
	@$(call help_item,bench-cvrp[-db],Full CVRP suite)
	@$(call help_section,Employee scheduling)
	@$(call help_item,validate-employee-scheduling,Validate INRC2 datasets)
	@$(call help_item,validate-employee-model-parity,Check validator/solver model parity)
	@$(call help_item,build-employee-scheduling,Build all employee solver integrations)
	@$(call help_item,bench-employee-scheduling-quick[-db],Quick INRC2 sample run)
	@$(call help_item,bench-employee-scheduling-solverforge-quick[-db],SolverForge-only smoke run)
	@$(call help_item,bench-employee-scheduling[-db],Full employee-scheduling suite)
	@$(call help_section,Job-shop scheduling)
	@$(call help_item,validate-job-shop-scheduling,Validate JSPLIB manifest and parser)
	@$(call help_item,build-job-shop-scheduling,Build all JSSP solver integrations)
	@$(call help_item,bench-job-shop-scheduling-quick[-db],Quick JSPLIB run)
	@$(call help_item,bench-job-shop-scheduling-solverforge-quick[-db],SolverForge-only smoke run)
	@$(call help_item,bench-job-shop-scheduling[-db],Full job-shop suite)
	@$(call help_section,Huge-scale)
	@$(call help_item,validate-hospital-scale[-model-parity],Check hospital corpus / model parity)
	@$(call help_item,build-hospital-scale,Build hospital-scale integrations)
	@$(call help_item,bench-hospital-scale[-quick][-db],Hospital-scale run (300s budget))
	@$(call help_item,validate-delivery-scale[-model-parity],Check delivery corpus / model parity)
	@$(call help_item,build-delivery-scale,Build delivery-scale integrations)
	@$(call help_item,bench-delivery-scale[-quick][-db],Delivery-scale run (300s budget))
	@$(call help_section,Nightly and studies)
	@$(call help_item,bench-nightly-manual,Run the nightly cron configuration with console output)
	@$(call help_item,bench-nightly-db,Build everything and persist all suites)
	@$(call help_item,thread-study,SolverForge 1/2/4 move-thread study)
	@$(call help_item,thread-study-report,Regenerate the thread-study report)
	@$(call help_section,Verification gates)
	@$(call help_item,verify-benchmark-contracts,Harness contract tests)
	@$(call help_item,verify-benchmark-presentation,Render the presentation fixtures and check them)
	@$(call help_item,preview-presentation,Animate a synthetic run through the live dashboard)
	@$(call help_item,verify-fair-start,Static fair-start check)
	@$(call help_item,verify-fair-start-rows RUN_ID=<uuid>,Fair-start check on persisted rows)
	@$(call help_item,verify-solverforge-config-parity,Native/Python config parity)
	@$(call help_item,verify-reference-catalogs,Reference catalogs reproduce from source)
	@$(call help_item,refresh-reference-sources,Re-read official references from upstream)
	@$(call help_item,verify-stock-solverforge-guardrails,Stock SolverForge guardrails)
	@$(call help_item,verify-solverforge-py-guardrail-contract,solverforge-py guardrail contract)
	@$(call help_item,verify-solverforge-py-smoke,solverforge-py smoke gate)
	@$(call help_item,verify-solverforge-py-comparison,solverforge-py comparison gate)
	@$(call help_item,verify-solverforge-py-release,solverforge-py release gate)
	@$(call help_section,Warehouse)
	@$(call help_item,db-check / db-create / db-migrate / db-reset,Manage the PostgreSQL warehouse)
	@$(call help_item,load-reference-catalogs,Load reference catalogs into the warehouse)
	@$(call help_item,reaudit-legacy-publication,Re-audit legacy publishable runs)
	@$(call help_item,normalize-results INPUT=... OUTPUT=...,Normalize result CSVs via Polars)
	@$(call help_section,Dashboard)
	@$(call help_item,dash-setup / dash-server,Set up / serve the Rails dashboard)
	@$(call help_item,dash-warehouse-check / dash-smoke / dash-test,Dashboard checks)
	@$(call help_section,Terminal presentation)
	@$(call help_item,BENCH_DISPLAY=auto|live|plain|verbose|quiet,Choose the terminal presentation)
	@$(call help_item,V=1,Stream raw build output instead of ok/fail steps)
	@printf -- "\n$(GRAY)Variables: BENCH_ARGS  BENCH_CONFIG  NIGHTLY_ARGS  BENCH_CPU  BENCH_DISPLAY  V  DATABASE_URL$(RESET)\n\n"

# ============== Banner ==============
banner:
	@printf -- "$(EMERALD)$(BOLD)  ____        _                _____\n"
	@printf -- " / ___|  ___ | |_   _____ _ __|  ___|__  _ __ __ _  ___\n"
	@printf -- " \\___ \\\\ / _ \\\\| \\\\ \\\\ / / _ \\\\ '__| |_ / _ \\\\| '__/ _\` |/ _ \\\\\n"
	@printf -- "  ___) | (_) | |\\\\ V /  __/ |  |  _| (_) | | | (_| |  __/\n"
	@printf -- " |____/ \\\\___/|_| \\_/ \\___|_|  |_|  \\___/|_|  \\__, |\\___|\n"
	@printf -- "                                             |___/$(RESET)\n"
	@printf -- "  $(GRAY)v$(VERSION)$(RESET) $(EMERALD)Benchmark Build System$(RESET)\n\n"

verify-fair-start: banner venv
	"$(PYTHON)" scripts/verify_fair_start.py

verify-benchmark-contracts: banner venv
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_benchmark_contracts.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_thread_study.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_solver_output_contracts.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_presentation_formatting.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_presentation_metrics.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_presentation_summary.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_presentation_dashboard.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_presentation_pty.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_presentation_launcher.py
	PYTHONPATH=scripts "$(PYTHON)" scripts/test_verify_stock_solverforge_guardrails.py
	PYTHONPATH=. "$(PYTHON)" scripts/test_reaudit_legacy_publication.py
	PYTHONPATH=src "$(PYTHON)" scripts/test_git_provenance.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_reference_catalog.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_reference_catalogs_contract.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_warehouse_references.py
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/test_warehouse_pins.py

# Visual verification of the terminal presentation: deterministic fixture
# scenarios rendered at every supported width; no solver runs, no warehouse.
verify-benchmark-presentation: banner venv
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/render_presentation_fixtures.py --check --out $(PRESENTATION_OUT)

# Animated preview of the live dashboard with synthetic fixture data: no
# solver runs, nothing recorded. Interactive terminals only.
preview-presentation: banner venv
	@BENCH_DISPLAY=live "$(PYTHON)" scripts/preview_presentation.py

verify-reference-catalogs: banner venv
	$(call status,Verifying reference catalogs reproduce from their pinned sources)
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/generate_reference_catalog.py jssp --check
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/generate_reference_catalog.py cvrp --check
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/generate_reference_catalog.py employee --check

refresh-reference-sources: banner
	$(call status,Refreshing official reference sources from upstream)
	python3 scripts/refresh_reference_sources.py $(REFRESH_ARGS)

load-reference-catalogs: banner venv
	$(call status,Loading official reference catalogs into the warehouse)
	"$(PYTHON)" scripts/load_reference_catalog.py --database-url "$(DATABASE_URL)"

verify-fair-start-rows: banner venv
	@test -n "$(RUN_ID)" || (echo "RUN_ID is required" >&2; exit 2)
	"$(PYTHON)" scripts/verify_fair_start.py --run-id "$(RUN_ID)" --database-url "$(DATABASE_URL)"

reaudit-legacy-publication: banner venv
	"$(PYTHON)" scripts/reaudit_legacy_publication.py --database-url "$(DATABASE_URL)"

verify-solverforge-config-parity: banner venv
	"$(PYTHON)" scripts/verify_solverforge_config_parity.py

verify-solverforge-py-guardrail-contract: banner venv
	"$(PYTHON)" scripts/test_verify_solverforge_py_guardrails.py

verify-stock-solverforge-guardrails: banner venv verify-fair-start verify-solverforge-config-parity build-job-shop-scheduling build-cvrp-solverforge build-employee-scheduling-solverforge
	$(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/verify_stock_solverforge_guardrails.py $(GUARDRAIL_ARGS)

verify-solverforge-py-smoke: banner install-python-deps verify-fair-start verify-solverforge-config-parity verify-solverforge-py-guardrail-contract build-cvrp-solverforge build-employee-scheduling-solverforge build-job-shop-scheduling-solverforge
	$(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/verify_solverforge_py_guardrails.py --mode smoke --output-dir "$(SOLVERFORGE_PY_GUARDRAIL_OUTPUT_DIR)" $(SOLVERFORGE_PY_GUARDRAIL_ARGS)

verify-solverforge-py-comparison: banner install-python-deps verify-fair-start verify-solverforge-config-parity verify-solverforge-py-guardrail-contract build-cvrp-solverforge build-employee-scheduling-solverforge build-job-shop-scheduling-solverforge
	$(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/verify_solverforge_py_guardrails.py --mode comparison --output-dir "$(SOLVERFORGE_PY_GUARDRAIL_OUTPUT_DIR)" $(SOLVERFORGE_PY_GUARDRAIL_ARGS)

verify-solverforge-py-release: banner install-python-deps verify-benchmark-contracts verify-fair-start verify-solverforge-config-parity \
	verify-solverforge-py-guardrail-contract \
	validate-cvrp validate-employee-scheduling validate-employee-model-parity \
	validate-job-shop-scheduling build-cvrp-solverforge \
	build-employee-scheduling-solverforge build-job-shop-scheduling-solverforge
	"$(PYTHON)" -m compileall -q src list-variable/cvrp/src scalar-variable/employee-scheduling/src scalar-variable/job-shop-scheduling/src huge-scale/hospital-scale/src huge-scale/delivery-scale/src scripts
	$(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/verify_solverforge_py_guardrails.py --mode release --output-dir "$(SOLVERFORGE_PY_GUARDRAIL_OUTPUT_DIR)" $(SOLVERFORGE_PY_GUARDRAIL_ARGS)

venv:
	@if [ -x "$(PYTHON)" ]; then \
		current="$$("$(PYTHON)" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"; \
		expected="$$("$(HOST_PYTHON)" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"; \
		if [ "$$current" != "$$expected" ]; then \
			rm -rf "$(VENV)"; \
		fi; \
	fi
	@if [ ! -x "$(PYTHON)" ]; then \
		"$(HOST_PYTHON)" -m venv "$(VENV)"; \
	fi

install-python-deps: banner venv
	$(call step,install-solverforge-py,PIP_DISABLE_PIP_VERSION_CHECK=1 "$(PIP)" install --force-reinstall --no-deps --only-binary=:all: "$(SOLVERFORGE_PY_REQUIREMENT)")
	$(call step,install-bench-editable,PIP_DISABLE_PIP_VERSION_CHECK=1 "$(PIP)" install -e .)

db-check: banner
	@printf -- "$(CYAN)$(ARROW)$(RESET) checking warehouse connection\n"
	psql "$(DATABASE_URL)" -c "select current_user, current_database(), version();"

db-create: banner
	$(call step,db-create,$(SQLX) database create --database-url "$(DATABASE_URL)")

db-migrate: db-create
	$(call step,db-migrate,$(SQLX) migrate run --source migrations --database-url "$(DATABASE_URL)")

db-reset: banner
	$(call step,db-reset,$(SQLX) database reset --source migrations --database-url "$(DATABASE_URL)" $(DB_RESET_FLAGS))

$(ORTOOLS_ROOT)/lib64/cmake/ortools/ortoolsConfig.cmake:
	$(call step,download-ortools,mkdir -p build/ortools \
	  && curl -L --fail --retry 3 -o build/ortools/$(ORTOOLS_ARCHIVE) "$(ORTOOLS_URL)" \
	  && tar -xzf build/ortools/$(ORTOOLS_ARCHIVE) -C build/ortools)

$(OPTIMARU_ROOT)/PKG-INFO:
	$(call step,download-optimaru,mkdir -p build/optimaru \
	  && curl -L --fail --retry 3 -o build/optimaru/$(OPTIMARU_SDIST) "$(OPTIMARU_SDIST_URL)" \
	  && echo "$(OPTIMARU_SDIST_SHA256)  build/optimaru/$(OPTIMARU_SDIST)" | sha256sum --check --strict \
	  && tar -xzf build/optimaru/$(OPTIMARU_SDIST) -C build/optimaru \
	  && test -f "$@")

build-cvrp: banner install-python-deps build-cvrp-timefold build-cvrp-solverforge build-cvrp-ortools build-cvrp-optimaru

build-cvrp-python-deps: install-python-deps

build-cvrp-timefold: banner
	$(call step,cvrp-timefold,$(MAVEN_ENV) mvn -f $(CVRP_TIMEFOLD_POM) package -q)

build-cvrp-ortools: banner $(ORTOOLS_ROOT)/lib64/cmake/ortools/ortoolsConfig.cmake
	$(call step,cvrp-ortools,cmake -S $(CVRP_ORTOOLS_DIR) -B build/cvrp-ortools -DCMAKE_PREFIX_PATH="$(ORTOOLS_ROOT)" -DORTOOLS_ROOT="$(ORTOOLS_ROOT)" \
	  && cmake --build build/cvrp-ortools --parallel \
	  && mkdir -p $(CVRP_ORTOOLS_DIR)/target \
	  && cp build/cvrp-ortools/cvrp_ortools $(CVRP_ORTOOLS_DIR)/target/)

build-cvrp-optimaru: banner $(OPTIMARU_ROOT)/PKG-INFO
	$(call step,cvrp-optimaru,cmake -S $(CVRP_OPTIMARU_DIR) -B build/cvrp-optimaru $(OPTIMARU_CMAKE_ARGS) \
	  && cmake --build build/cvrp-optimaru --parallel \
	  && mkdir -p $(CVRP_OPTIMARU_DIR)/target \
	  && cp build/cvrp-optimaru/cvrp_optimaru $(CVRP_OPTIMARU_DIR)/target/)

build-cvrp-solverforge: banner install-python-deps verify-solverforge-config-parity
	$(call step,cvrp-solverforge,cd $(CURDIR)/$(CVRP_SOLVERFORGE_DIR) && PIP_DISABLE_PIP_VERSION_CHECK=1 maturin develop --release --locked --pip-path "$(PIP)")

bench-cvrp: build-cvrp
	$(DISPLAY_LAUNCHER) -- $(PINNED_CVRP_BENCH) "$(PYTHON)" scripts/run_benchmark.py cvrp $(BENCH_CONFIG_ARG) $(BENCH_ARGS)

bench-cvrp-db: build-cvrp db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_CVRP_BENCH) "$(PYTHON)" scripts/run_benchmark.py cvrp $(BENCH_CONFIG_ARG) $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-cvrp-quick: build-cvrp
	$(DISPLAY_LAUNCHER) -- $(PINNED_CVRP_BENCH) "$(PYTHON)" scripts/run_benchmark.py cvrp $(BENCH_CONFIG_ARG) --run-kind quick --num-instances 3 --time-limits 1 10 $(BENCH_ARGS)

bench-cvrp-quick-db: build-cvrp db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_CVRP_BENCH) "$(PYTHON)" scripts/run_benchmark.py cvrp $(BENCH_CONFIG_ARG) --run-kind quick --num-instances 3 --time-limits 1 10 $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-cvrp-solverforge: build-cvrp-solverforge
	$(DISPLAY_LAUNCHER) -- $(PINNED_CVRP_BENCH) "$(PYTHON)" scripts/run_benchmark.py cvrp $(BENCH_CONFIG_ARG) --solver solverforge $(BENCH_ARGS)

bench-cvrp-solverforge-db: build-cvrp-solverforge db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_CVRP_BENCH) "$(PYTHON)" scripts/run_benchmark.py cvrp $(BENCH_CONFIG_ARG) --solver solverforge $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-cvrp-solverforge-quick: build-cvrp-solverforge
	$(DISPLAY_LAUNCHER) -- $(PINNED_CVRP_BENCH) "$(PYTHON)" scripts/run_benchmark.py cvrp $(BENCH_CONFIG_ARG) --run-kind quick --solver solverforge --num-instances 3 --time-limits 1 10 $(BENCH_ARGS)

bench-cvrp-solverforge-quick-db: build-cvrp-solverforge db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_CVRP_BENCH) "$(PYTHON)" scripts/run_benchmark.py cvrp $(BENCH_CONFIG_ARG) --run-kind quick --solver solverforge --num-instances 3 --time-limits 1 10 $(BENCH_DB_ARGS) $(BENCH_ARGS)

# ============== Thread Study ==============
# Native SolverForge against itself across move-thread counts. Results stay in
# local CSVs and a markdown report; they never enter the warehouse rankings.
thread-study: build-cvrp-solverforge build-employee-scheduling-solverforge
	mkdir -p $(THREAD_STUDY_DIR)
	$(DISPLAY_LAUNCHER) -- $(PINNED_THREAD_STUDY) "$(PYTHON)" scripts/run_benchmark.py cvrp --config "$(THREAD_STUDY_CONFIG)" --output $(THREAD_STUDY_DIR)/cvrp.csv $(BENCH_ARGS)
	$(DISPLAY_LAUNCHER) -- $(PINNED_THREAD_STUDY) "$(PYTHON)" scripts/run_benchmark.py employee-scheduling --config "$(THREAD_STUDY_CONFIG)" --output $(THREAD_STUDY_DIR)/employee-scheduling.csv $(BENCH_ARGS)
	$(MAKE) thread-study-report

thread-study-report: banner
	PYTHONPATH=$(BENCH_PYTHONPATH) "$(PYTHON)" scripts/thread_study_report.py $(THREAD_STUDY_DIR)/*.csv --output $(THREAD_STUDY_DIR)/report.md

validate-cvrp: banner
	cd $(CVRP_ROOT) && PYTHONPATH=src "$(PYTHON)" scripts/validate_all.py

build-employee-scheduling: banner install-python-deps build-employee-scheduling-timefold build-employee-scheduling-solverforge build-employee-scheduling-ortools build-employee-scheduling-optimaru

build-employee-scheduling-timefold: banner
	$(call step,employee-timefold,$(MAVEN_ENV) mvn -f $(EMPLOYEE_TIMEFOLD_POM) package -q)

build-employee-scheduling-optimaru: banner $(OPTIMARU_ROOT)/PKG-INFO
	$(call step,employee-scheduling-optimaru,cmake -S $(EMPLOYEE_OPTIMARU_DIR) -B build/employee-scheduling-optimaru $(OPTIMARU_CMAKE_ARGS) \
	  && cmake --build build/employee-scheduling-optimaru --parallel \
	  && mkdir -p $(EMPLOYEE_OPTIMARU_DIR)/target \
	  && cp build/employee-scheduling-optimaru/employee_scheduling_optimaru $(EMPLOYEE_OPTIMARU_DIR)/target/)

build-employee-scheduling-ortools: banner $(ORTOOLS_ROOT)/lib64/cmake/ortools/ortoolsConfig.cmake
	$(call step,employee-scheduling-ortools,cmake -S $(EMPLOYEE_ORTOOLS_DIR) -B build/employee-scheduling-ortools -DCMAKE_PREFIX_PATH="$(ORTOOLS_ROOT)" -DORTOOLS_ROOT="$(ORTOOLS_ROOT)" \
	  && cmake --build build/employee-scheduling-ortools --parallel \
	  && mkdir -p $(EMPLOYEE_ORTOOLS_DIR)/target \
	  && cp build/employee-scheduling-ortools/employee_scheduling_ortools $(EMPLOYEE_ORTOOLS_DIR)/target/)

build-employee-scheduling-solverforge: banner install-python-deps verify-solverforge-config-parity
	$(call step,employee-solverforge,cd $(CURDIR)/$(EMPLOYEE_SOLVERFORGE_DIR) && maturin build --release --locked -i "$(PYTHON)" \
	  && PIP_DISABLE_PIP_VERSION_CHECK=1 "$(PIP)" install --force-reinstall $$(ls -t $(CURDIR)/$(EMPLOYEE_SOLVERFORGE_DIR)/target/wheels/*.whl | head -1))

bench-employee-scheduling: build-employee-scheduling
	$(DISPLAY_LAUNCHER) -- $(PINNED_EMPLOYEE_BENCH) "$(PYTHON)" scripts/run_benchmark.py employee-scheduling $(BENCH_CONFIG_ARG) --dataset-set canonical --time-limits 1 10 60 $(BENCH_ARGS)

bench-employee-scheduling-db: build-employee-scheduling db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_EMPLOYEE_BENCH) "$(PYTHON)" scripts/run_benchmark.py employee-scheduling $(BENCH_CONFIG_ARG) --dataset-set canonical --time-limits 1 10 60 $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-employee-scheduling-quick: build-employee-scheduling
	$(DISPLAY_LAUNCHER) -- $(PINNED_EMPLOYEE_BENCH) "$(PYTHON)" scripts/run_benchmark.py employee-scheduling $(BENCH_CONFIG_ARG) --run-kind quick --datasets n005w4 --time-limits 1 10 $(BENCH_ARGS)

bench-employee-scheduling-quick-db: build-employee-scheduling db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_EMPLOYEE_BENCH) "$(PYTHON)" scripts/run_benchmark.py employee-scheduling $(BENCH_CONFIG_ARG) --run-kind quick --datasets n005w4 --time-limits 1 10 $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-employee-scheduling-solverforge: build-employee-scheduling-solverforge
	$(DISPLAY_LAUNCHER) -- $(PINNED_EMPLOYEE_BENCH) "$(PYTHON)" scripts/run_benchmark.py employee-scheduling $(BENCH_CONFIG_ARG) --solver solverforge --dataset-set canonical --time-limits 1 10 60 $(BENCH_ARGS)

bench-employee-scheduling-solverforge-db: build-employee-scheduling-solverforge db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_EMPLOYEE_BENCH) "$(PYTHON)" scripts/run_benchmark.py employee-scheduling $(BENCH_CONFIG_ARG) --solver solverforge --dataset-set canonical --time-limits 1 10 60 $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-employee-scheduling-solverforge-quick: build-employee-scheduling-solverforge
	$(DISPLAY_LAUNCHER) -- $(PINNED_EMPLOYEE_BENCH) "$(PYTHON)" scripts/run_benchmark.py employee-scheduling $(BENCH_CONFIG_ARG) --run-kind quick --solver solverforge --datasets n005w4 --time-limits 1 10 $(BENCH_ARGS)

bench-employee-scheduling-solverforge-quick-db: build-employee-scheduling-solverforge db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_EMPLOYEE_BENCH) "$(PYTHON)" scripts/run_benchmark.py employee-scheduling $(BENCH_CONFIG_ARG) --run-kind quick --solver solverforge --datasets n005w4 --time-limits 1 10 $(BENCH_DB_ARGS) $(BENCH_ARGS)

# Share the cron lock without redirecting the benchmark output.
bench-nightly-manual:
	flock -n /tmp/solverforge-bench-nightly.lock $(MAKE) bench-nightly-db BENCH_CONFIG=benchmark.nightly.toml

# The nightly runs in two waves. The huge-scale suites run first, each on its
# own physical core; the public-instance suites start only after both have
# finished, again one physical core each. A failed wave still lets the next one
# run, and the recipe exits with the first non-zero status.
bench-nightly-db: build-cvrp build-employee-scheduling build-job-shop-scheduling build-hospital-scale build-delivery-scale db-migrate
	status=0; \
	display_journal=$$($(DISPLAY_CTL) start-renderer); \
	if [ -n "$$display_journal" ]; then \
		export BENCH_DISPLAY_JOURNAL="$$display_journal"; \
		trap '$(DISPLAY_CTL) stop-renderer --journal "$$display_journal"' EXIT; \
	fi; \
	$(DISPLAY_LAUNCHER) -- $(PINNED_HOSPITAL_SCALE_BENCH) "$(PYTHON)" scripts/run_benchmark.py hospital-scale $(NIGHTLY_CONFIG_ARG) $(BENCH_DB_ARGS) $(NIGHTLY_ARGS) & \
	hospital_scale_pid=$$!; \
	$(DISPLAY_LAUNCHER) -- $(PINNED_DELIVERY_SCALE_BENCH) "$(PYTHON)" scripts/run_benchmark.py delivery-scale $(NIGHTLY_CONFIG_ARG) $(BENCH_DB_ARGS) $(NIGHTLY_ARGS) & \
	delivery_scale_pid=$$!; \
	wait $$hospital_scale_pid || { rc=$$?; [ $$status -ne 0 ] || status=$$rc; }; \
	wait $$delivery_scale_pid || { rc=$$?; [ $$status -ne 0 ] || status=$$rc; }; \
	$(DISPLAY_LAUNCHER) -- $(PINNED_CVRP_BENCH) "$(PYTHON)" scripts/run_benchmark.py cvrp $(NIGHTLY_CONFIG_ARG) $(BENCH_DB_ARGS) $(NIGHTLY_ARGS) & \
	cvrp_pid=$$!; \
	$(DISPLAY_LAUNCHER) -- $(PINNED_EMPLOYEE_BENCH) "$(PYTHON)" scripts/run_benchmark.py employee-scheduling $(NIGHTLY_CONFIG_ARG) $(BENCH_DB_ARGS) $(NIGHTLY_ARGS) & \
	employee_pid=$$!; \
	$(DISPLAY_LAUNCHER) -- $(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/run_benchmark.py job-shop-scheduling $(NIGHTLY_CONFIG_ARG) $(BENCH_DB_ARGS) $(NIGHTLY_ARGS) & \
	jobshop_pid=$$!; \
	wait $$cvrp_pid || { rc=$$?; [ $$status -ne 0 ] || status=$$rc; }; \
	wait $$employee_pid || { rc=$$?; [ $$status -ne 0 ] || status=$$rc; }; \
	wait $$jobshop_pid || { rc=$$?; [ $$status -ne 0 ] || status=$$rc; }; \
	exit $$status

validate-employee-scheduling: banner
	cd $(EMPLOYEE_ROOT) && PYTHONPATH=../../src:../../list-variable/cvrp/src:src "$(PYTHON)" scripts/validate_all.py

validate-employee-model-parity: banner
	cd $(EMPLOYEE_ROOT) && PYTHONPATH=../../src:../../list-variable/cvrp/src:src "$(PYTHON)" scripts/verify_model_parity.py

normalize-results: banner
	test -n "$(INPUT)"
	test -n "$(OUTPUT)"
	"$(PYTHON)" scripts/normalize_results.py --input "$(INPUT)" --output "$(OUTPUT)" $(ARGS)


build-job-shop-scheduling: banner install-python-deps build-job-shop-scheduling-solverforge build-job-shop-scheduling-timefold build-job-shop-scheduling-ortools build-job-shop-scheduling-optimaru

build-job-shop-scheduling-solverforge: banner install-python-deps verify-solverforge-config-parity
	$(call step,jobshop-solverforge,cd $(CURDIR)/$(JOBSHOP_SOLVERFORGE_DIR) && maturin build --release --locked -i "$(PYTHON)" \
	  && PIP_DISABLE_PIP_VERSION_CHECK=1 "$(PIP)" install --force-reinstall $$(ls -t $(CURDIR)/$(JOBSHOP_SOLVERFORGE_DIR)/target/wheels/*.whl | head -1))

build-job-shop-scheduling-timefold: banner
	$(call step,jobshop-timefold,$(MAVEN_ENV) mvn -f $(JOBSHOP_TIMEFOLD_POM) package -q)

build-job-shop-scheduling-optimaru: banner $(OPTIMARU_ROOT)/PKG-INFO
	$(call step,job-shop-scheduling-optimaru,cmake -S $(JOBSHOP_OPTIMARU_DIR) -B build/job-shop-scheduling-optimaru $(OPTIMARU_CMAKE_ARGS) \
	  && cmake --build build/job-shop-scheduling-optimaru --parallel \
	  && mkdir -p $(JOBSHOP_OPTIMARU_DIR)/target \
	  && cp build/job-shop-scheduling-optimaru/job_shop_scheduling_optimaru $(JOBSHOP_OPTIMARU_DIR)/target/)

build-job-shop-scheduling-ortools: banner $(ORTOOLS_ROOT)/lib64/cmake/ortools/ortoolsConfig.cmake
	$(call step,job-shop-scheduling-ortools,cmake -S $(JOBSHOP_ORTOOLS_DIR) -B build/job-shop-scheduling-ortools -DCMAKE_PREFIX_PATH="$(ORTOOLS_ROOT)" -DORTOOLS_ROOT="$(ORTOOLS_ROOT)" \
	  && cmake --build build/job-shop-scheduling-ortools --parallel \
	  && mkdir -p $(JOBSHOP_ORTOOLS_DIR)/target \
	  && cp build/job-shop-scheduling-ortools/job_shop_scheduling_ortools $(JOBSHOP_ORTOOLS_DIR)/target/)

bench-job-shop-scheduling: build-job-shop-scheduling
	$(DISPLAY_LAUNCHER) -- $(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/run_benchmark.py job-shop-scheduling $(BENCH_CONFIG_ARG) --dataset-set canonical --time-limits 1 10 60 $(BENCH_ARGS)

bench-job-shop-scheduling-db: build-job-shop-scheduling db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/run_benchmark.py job-shop-scheduling $(BENCH_CONFIG_ARG) --dataset-set canonical --time-limits 1 10 60 $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-job-shop-scheduling-quick: build-job-shop-scheduling
	$(DISPLAY_LAUNCHER) -- $(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/run_benchmark.py job-shop-scheduling $(BENCH_CONFIG_ARG) --run-kind quick --dataset-set quick --time-limits 1 10 $(BENCH_ARGS)

bench-job-shop-scheduling-quick-db: build-job-shop-scheduling db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/run_benchmark.py job-shop-scheduling $(BENCH_CONFIG_ARG) --run-kind quick --dataset-set quick --time-limits 1 10 $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-job-shop-scheduling-solverforge: build-job-shop-scheduling-solverforge
	$(DISPLAY_LAUNCHER) -- $(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/run_benchmark.py job-shop-scheduling $(BENCH_CONFIG_ARG) --solver solverforge --dataset-set canonical --time-limits 1 10 60 $(BENCH_ARGS)

bench-job-shop-scheduling-solverforge-db: build-job-shop-scheduling-solverforge db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/run_benchmark.py job-shop-scheduling $(BENCH_CONFIG_ARG) --solver solverforge --dataset-set canonical --time-limits 1 10 60 $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-job-shop-scheduling-solverforge-quick: build-job-shop-scheduling-solverforge
	$(DISPLAY_LAUNCHER) -- $(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/run_benchmark.py job-shop-scheduling $(BENCH_CONFIG_ARG) --run-kind quick --solver solverforge --dataset-set quick --time-limits 1 10 $(BENCH_ARGS)

bench-job-shop-scheduling-solverforge-quick-db: build-job-shop-scheduling-solverforge db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_JOBSHOP_BENCH) "$(PYTHON)" scripts/run_benchmark.py job-shop-scheduling $(BENCH_CONFIG_ARG) --run-kind quick --solver solverforge --dataset-set quick --time-limits 1 10 $(BENCH_DB_ARGS) $(BENCH_ARGS)

validate-job-shop-scheduling: banner
	cd $(JOBSHOP_ROOT) && PYTHONPATH=../../src:src "$(PYTHON)" scripts/validate_all.py

build-hospital-scale: banner install-python-deps build-hospital-scale-solverforge build-hospital-scale-timefold build-hospital-scale-ortools build-hospital-scale-optimaru

build-hospital-scale-solverforge: banner install-python-deps
	$(call step,hospital-solverforge,cd $(CURDIR)/$(HOSPITAL_SCALE_SOLVERFORGE_DIR) && maturin build --release --locked -i "$(PYTHON)" \
	  && PIP_DISABLE_PIP_VERSION_CHECK=1 "$(PIP)" install --force-reinstall $$(ls -t $(CURDIR)/$(HOSPITAL_SCALE_SOLVERFORGE_DIR)/target/wheels/*.whl | head -1))

build-hospital-scale-timefold: banner
	$(call step,hospital-timefold,$(MAVEN_ENV) mvn -f $(HOSPITAL_SCALE_TIMEFOLD_POM) package -q)

build-hospital-scale-ortools: banner $(ORTOOLS_ROOT)/lib64/cmake/ortools/ortoolsConfig.cmake
	$(call step,hospital-scale-ortools,cmake -S $(HOSPITAL_SCALE_ORTOOLS_DIR) -B build/hospital-scale-ortools -DCMAKE_PREFIX_PATH="$(ORTOOLS_ROOT)" -DORTOOLS_ROOT="$(ORTOOLS_ROOT)" \
	  && cmake --build build/hospital-scale-ortools --parallel \
	  && mkdir -p $(HOSPITAL_SCALE_ORTOOLS_DIR)/target \
	  && cp build/hospital-scale-ortools/hospital_scale_ortools $(HOSPITAL_SCALE_ORTOOLS_DIR)/target/)

build-hospital-scale-optimaru: banner $(OPTIMARU_ROOT)/PKG-INFO
	$(call step,hospital-scale-optimaru,cmake -S $(HOSPITAL_SCALE_OPTIMARU_DIR) -B build/hospital-scale-optimaru $(OPTIMARU_CMAKE_ARGS) \
	  && cmake --build build/hospital-scale-optimaru --parallel \
	  && mkdir -p $(HOSPITAL_SCALE_OPTIMARU_DIR)/target \
	  && cp build/hospital-scale-optimaru/hospital_scale_optimaru $(HOSPITAL_SCALE_OPTIMARU_DIR)/target/)

bench-hospital-scale: build-hospital-scale
	$(DISPLAY_LAUNCHER) -- $(PINNED_HOSPITAL_SCALE_BENCH) "$(PYTHON)" scripts/run_benchmark.py hospital-scale $(BENCH_CONFIG_ARG) --dataset-set canonical --time-limits 300 $(BENCH_ARGS)

bench-hospital-scale-db: build-hospital-scale db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_HOSPITAL_SCALE_BENCH) "$(PYTHON)" scripts/run_benchmark.py hospital-scale $(BENCH_CONFIG_ARG) --dataset-set canonical --time-limits 300 $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-hospital-scale-quick: build-hospital-scale
	$(DISPLAY_LAUNCHER) -- $(PINNED_HOSPITAL_SCALE_BENCH) "$(PYTHON)" scripts/run_benchmark.py hospital-scale $(BENCH_CONFIG_ARG) --run-kind quick --dataset-set quick --time-limits 300 $(BENCH_ARGS)

bench-hospital-scale-quick-db: build-hospital-scale db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_HOSPITAL_SCALE_BENCH) "$(PYTHON)" scripts/run_benchmark.py hospital-scale $(BENCH_CONFIG_ARG) --run-kind quick --dataset-set quick --time-limits 300 $(BENCH_DB_ARGS) $(BENCH_ARGS)

validate-hospital-scale: banner
	PYTHONPATH=src:$(HOSPITAL_SCALE_ROOT)/src "$(PYTHON)" $(HOSPITAL_SCALE_ROOT)/scripts/generate_instances.py --check
	PYTHONPATH=src:$(HOSPITAL_SCALE_ROOT)/src "$(PYTHON)" $(HOSPITAL_SCALE_ROOT)/scripts/validate_all.py

validate-hospital-scale-model-parity: banner
	PYTHONPATH=src:$(HOSPITAL_SCALE_ROOT)/src "$(PYTHON)" $(HOSPITAL_SCALE_ROOT)/scripts/verify_model_parity.py

build-delivery-scale: banner install-python-deps build-delivery-scale-solverforge build-delivery-scale-timefold build-delivery-scale-ortools build-delivery-scale-optimaru

build-delivery-scale-solverforge: banner install-python-deps
	$(call step,delivery-solverforge,cd $(CURDIR)/$(DELIVERY_SCALE_SOLVERFORGE_DIR) && maturin build --release --locked -i "$(PYTHON)" \
	  && PIP_DISABLE_PIP_VERSION_CHECK=1 "$(PIP)" install --force-reinstall $$(ls -t $(CURDIR)/$(DELIVERY_SCALE_SOLVERFORGE_DIR)/target/wheels/*.whl | head -1))

build-delivery-scale-timefold: banner
	$(call step,delivery-timefold,$(MAVEN_ENV) mvn -f $(DELIVERY_SCALE_TIMEFOLD_POM) package -q)

build-delivery-scale-ortools: banner $(ORTOOLS_ROOT)/lib64/cmake/ortools/ortoolsConfig.cmake
	$(call step,delivery-scale-ortools,cmake -S $(DELIVERY_SCALE_ORTOOLS_DIR) -B build/delivery-scale-ortools -DCMAKE_PREFIX_PATH="$(ORTOOLS_ROOT)" -DORTOOLS_ROOT="$(ORTOOLS_ROOT)" \
	  && cmake --build build/delivery-scale-ortools --parallel \
	  && mkdir -p $(DELIVERY_SCALE_ORTOOLS_DIR)/target \
	  && cp build/delivery-scale-ortools/delivery_scale_ortools $(DELIVERY_SCALE_ORTOOLS_DIR)/target/)

build-delivery-scale-optimaru: banner $(OPTIMARU_ROOT)/PKG-INFO
	$(call step,delivery-scale-optimaru,cmake -S $(DELIVERY_SCALE_OPTIMARU_DIR) -B build/delivery-scale-optimaru $(OPTIMARU_CMAKE_ARGS) \
	  && cmake --build build/delivery-scale-optimaru --parallel \
	  && mkdir -p $(DELIVERY_SCALE_OPTIMARU_DIR)/target \
	  && cp build/delivery-scale-optimaru/delivery_scale_optimaru $(DELIVERY_SCALE_OPTIMARU_DIR)/target/)

bench-delivery-scale: build-delivery-scale
	$(DISPLAY_LAUNCHER) -- $(PINNED_DELIVERY_SCALE_BENCH) "$(PYTHON)" scripts/run_benchmark.py delivery-scale $(BENCH_CONFIG_ARG) --dataset-set canonical --time-limits 300 $(BENCH_ARGS)

bench-delivery-scale-db: build-delivery-scale db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_DELIVERY_SCALE_BENCH) "$(PYTHON)" scripts/run_benchmark.py delivery-scale $(BENCH_CONFIG_ARG) --dataset-set canonical --time-limits 300 $(BENCH_DB_ARGS) $(BENCH_ARGS)

bench-delivery-scale-quick: build-delivery-scale
	$(DISPLAY_LAUNCHER) -- $(PINNED_DELIVERY_SCALE_BENCH) "$(PYTHON)" scripts/run_benchmark.py delivery-scale $(BENCH_CONFIG_ARG) --run-kind quick --dataset-set quick --time-limits 300 $(BENCH_ARGS)

bench-delivery-scale-quick-db: build-delivery-scale db-migrate
	$(DISPLAY_LAUNCHER) -- $(PINNED_DELIVERY_SCALE_BENCH) "$(PYTHON)" scripts/run_benchmark.py delivery-scale $(BENCH_CONFIG_ARG) --run-kind quick --dataset-set quick --time-limits 300 $(BENCH_DB_ARGS) $(BENCH_ARGS)

validate-delivery-scale: banner
	PYTHONPATH=src:$(DELIVERY_SCALE_ROOT)/src "$(PYTHON)" $(DELIVERY_SCALE_ROOT)/scripts/generate_instances.py --check
	PYTHONPATH=src:$(DELIVERY_SCALE_ROOT)/src "$(PYTHON)" $(DELIVERY_SCALE_ROOT)/scripts/validate_all.py

validate-delivery-scale-model-parity: banner
	PYTHONPATH=src:$(DELIVERY_SCALE_ROOT)/src "$(PYTHON)" $(DELIVERY_SCALE_ROOT)/scripts/verify_model_parity.py

# ============== Dashboard ==============
# Read-only Rails dashboard over the benchmark warehouse. Rails keeps its own
# framework metadata in dash/storage SQLite files; it never writes benchmark
# rows and never runs warehouse migrations.

dash-setup: banner
	"$(MAKE)" -C $(DASH_ROOT) BENCH_DATABASE_URL="$(DATABASE_URL)" setup

dash-server: banner
	"$(MAKE)" -C $(DASH_ROOT) BENCH_DATABASE_URL="$(DATABASE_URL)" server

dash-warehouse-check: banner
	"$(MAKE)" -C $(DASH_ROOT) BENCH_DATABASE_URL="$(DATABASE_URL)" warehouse-check

dash-smoke: banner
	"$(MAKE)" -C $(DASH_ROOT) BENCH_DATABASE_URL="$(DATABASE_URL)" smoke

dash-test: banner
	"$(MAKE)" -C $(DASH_ROOT) BENCH_DATABASE_URL="$(DATABASE_URL)" test
