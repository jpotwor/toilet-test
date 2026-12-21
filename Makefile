PYTHON ?= python3.14
VENV ?= .venv
VENV_PYTHON = $(VENV)/bin/python

.PHONY: venv pip install upgrade-pip run

venv:
	@test -x $(VENV_PYTHON) -a -f $(VENV)/bin/activate || $(PYTHON) -m venv $(VENV)

pip: venv
	$(VENV_PYTHON) -m pip --version >/dev/null 2>&1 || $(VENV_PYTHON) -m ensurepip --upgrade

upgrade-pip: pip
	$(VENV_PYTHON) -m pip install --upgrade pip

install: pip
	$(VENV_PYTHON) -m pip install -r backend/requirements.txt

run: install
	$(VENV_PYTHON) -m uvicorn main:app --app-dir backend --reload

