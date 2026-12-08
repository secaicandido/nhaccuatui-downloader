PYTHON ?= python3
PIP ?= $(PYTHON) -m pip

.PHONY: help install test lint coverage check build clean docker run-example

help:  ## Mostra esta ajuda
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

install:  ## Instala em modo editável com dependências de desenvolvimento
	$(PIP) install -e ".[dev]"

test:  ## Roda a suíte (offline, com mocks)
	pytest -q

lint:  ## Roda o ruff
	ruff check .

coverage:  ## Roda testes com relatório de cobertura
	pytest --cov=nhaccuatui_downloader --cov-report=term-missing -q

check:  ## Lint + testes com cobertura (a mesma porta do CI)
	$(MAKE) lint coverage

build:  ## Gera wheel + sdist em dist/
	$(PYTHON) -m pip install build
	$(PYTHON) -m build

docker:  ## Constrói a imagem Docker
	docker build -t nhaccuatui-downloader .

run-example:  ## Exemplo: mostra metadados de uma música (requer rede)
	nhaccuatui-downloader info "https://www.nhaccuatui.com/song/kw18GUIa7Mxb"

clean:  ## Remove artefatos locais
	rm -rf dist build *.egg-info .pytest_cache .ruff_cache htmlcov .coverage
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
