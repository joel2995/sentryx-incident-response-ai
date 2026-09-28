# Requires GNU make (Git Bash / WSL on Windows). Each target is also a plain command you can run directly.
.PHONY: install data index train api ui test eval lint diagram docker all

install:   ; pip install -r requirements.txt
data:      ; python scripts/build_dataset.py
index:     ; python scripts/build_index.py
train:     ; python scripts/train_models.py
api:       ; uvicorn app.main:app --reload --port 8000
ui:        ; streamlit run ui/Home.py
test:      ; pytest
eval:      ; python -m app.evaluation.run_eval
lint:      ; ruff check app tests scripts ui
diagram:   ; python scripts/make_architecture_diagram.py
docker:    ; docker compose up --build
all: data index train test eval
