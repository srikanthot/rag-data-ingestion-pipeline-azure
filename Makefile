.PHONY: setup demo run report ui test lint fmt docker clean

PY ?= python

setup:            ## install with Azure and dev extras
	$(PY) -m pip install -e ".[azure,dev]"

demo:             ## write the sample document drop and run the pipeline
	$(PY) -m ragdq.cli generate
	$(PY) -m ragdq.cli run

run:
	$(PY) -m ragdq.cli run

report:
	$(PY) -m ragdq.cli report

ui:               ## dashboard on http://localhost:8501
	streamlit run ui/streamlit_app.py

test:
	$(PY) -m pytest -q --cov=ragdq --cov-report=term-missing

lint:
	ruff check . && ruff format --check .

fmt:
	ruff check --fix . && ruff format .

docker:
	docker build -t ragdq:latest .

clean:
	rm -rf data .pytest_cache .coverage
