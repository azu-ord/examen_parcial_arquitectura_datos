# Makefile for the project. It defines build and run commands for the application.

# Declaración de tareas como phony para evitar conflictos con archivos del mismo nombre
.PHONY: lint lint-report format format-check tree help

help:
	@echo "Comandos disponibles:"


# streamlit
run:
	@echo "Iniciando la aplicación Streamlit..."
	uv run streamlit run frontend/app.py

.PHONY: run-test
run-test:s
	@echo "Ejecutando pruebas con pytest..."	
	uv run pytest -v

# Tarea para formatear código con black
format-black:
	uv run black src/

# Tarea para verificar formato con black sin modificar archivos
format-black-check:
	uv run black --check --diff src/

# Lista solo archivos que necesitan formato (sin diff)
format-black-list:
	uv run black --check src/ || true

# Tarea para formatear con ruff
format-ruff:
	uv run ruff format src/

# Tarea para verificar formato con ruff sin modificar archivos
format-ruff-check:
	uv run ruff check --output-format=full src/ || true