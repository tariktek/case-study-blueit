ifeq ($(OS),Windows_NT)
PY := .venv/Scripts/python.exe
else
PY := .venv/bin/python
endif
export PYTHONUTF8 := 1

.PHONY: setup data eval agent-eval app test

setup:
	python -m venv .venv
	$(PY) -m pip install -q -e ".[dev]"

data:
	$(PY) -m aquatwin.simulate

eval:
	$(PY) -m aquatwin.evaluate

agent-eval:
	$(PY) -m aquatwin.agent_eval

app:
	$(PY) -m streamlit run app/streamlit_app.py

test:
	$(PY) -m pytest -q
