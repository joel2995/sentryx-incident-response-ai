# Requires GNU make (Git Bash / WSL on Windows). Each target is also a plain command you can run directly.
.PHONY: install etl data index train analytics api web test eval llm-check lint docs docker all

install:   ; pip install -r requirements.txt && cd web && npm install
etl:       ; python -m pipelines.itsm_etl
data:      ; python scripts/build_dataset.py
index:     ; python scripts/build_index.py
train:     ; python scripts/train_models.py
analytics: ; python -m pipelines.analytics
api:       ; uvicorn app.main:app --reload --port 8000
web:       ; cd web && npm run dev
test:      ; pytest
eval:      ; python -m app.evaluation.run_eval --gate
llm-check: ; python scripts/check_llm.py
lint:      ; ruff check app tests scripts pipelines mcp_server
docs:      ; python scripts/make_architecture_diagram.py && python scripts/make_architecture_design_pdf.py && python scripts/make_tester_walkthrough_pdf.py && python scripts/make_documentation_pdf.py
docker:    ; docker compose up --build
all: etl index train analytics test eval
