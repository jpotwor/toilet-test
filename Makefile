PYTHON ?= python3.14
VENV ?= .venv
VENV_PYTHON = $(VENV)/bin/python
ENV_FILE ?= .env
export ENV_FILE

.PHONY: venv pip install upgrade-pip run init-db db create-user add-definitions add-questions

define load_env
set -e; if [ -n "$$ENV_FILE" ]; then \
	case "$$ENV_FILE" in /*) env_path="$$ENV_FILE";; *) env_path="./$$ENV_FILE";; esac; \
	if [ ! -f "$$env_path" ] || [ ! -r "$$env_path" ]; then \
		printf 'Cannot read environment file: %s\n' "$$env_path" >&2; exit 1; \
	fi; \
	$(1) \
	set -a; . "$$env_path"; set +a; \
fi
endef

venv:
	@test -x $(VENV_PYTHON) -a -f $(VENV)/bin/activate || $(PYTHON) -m venv $(VENV)

pip: venv
	$(VENV_PYTHON) -m pip --version >/dev/null 2>&1 || $(VENV_PYTHON) -m ensurepip --upgrade

upgrade-pip: pip
	$(VENV_PYTHON) -m pip install --upgrade pip

install: pip
	$(VENV_PYTHON) -m pip install -r backend/requirements.txt

run: install
	@$(load_env); exec "$(VENV_PYTHON)" -m uvicorn main:app --app-dir backend --reload

init-db: install
	@$(call load_env,chmod 600 -- "$$env_path";); exec "$(VENV_PYTHON)" backend/database.py

db: install
	@$(call load_env,chmod 600 -- "$$env_path";); exec "$(VENV_PYTHON)" backend/database.py --reset

create-user: install
	@$(load_env); exec "$(VENV_PYTHON)" backend/create_user.py

add-definitions: install
	@$(load_env); exec "$(VENV_PYTHON)" backend/add_definitions.py

add-questions: install
	@$(load_env); exec "$(VENV_PYTHON)" backend/add_questions.py

