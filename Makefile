# Makefile for the project. It defines build and run commands for the application.

APP_IMAGE := future-sales:latest
ECR_REGION := us-east-1
CODE_PATHS := main.py frontend

.PHONY: help shell run docker-build docker-run auth create-ecr-repo deploy-fargate run-test format-black format-black-check format-black-list format-ruff format-ruff-check

help:
	@echo "Comandos disponibles:"
	@echo "  make shell             - Abre una shell con .venv activado"
	@echo "  make run               - Ejecuta la app de Streamlit en local"
	@echo "  make docker-build      - Construye la imagen Docker"
	@echo "  make docker-run        - Ejecuta la imagen Docker y valida health"
	@echo "  make auth              - Ejecuta autenticación AWS (auth.sh)"
	@echo "  make create-ecr-repo   - Crea repositorio ECR y sube imagen"
	@echo "  make deploy-fargate    - Build, push ECR y despliega en ECS Fargate (AWS)"
	@echo "  make run-test          - Ejecuta pruebas con pytest"
	@echo "  make format-black      - Formatea con black"
	@echo "  make format-black-check- Verifica formato con black"
	@echo "  make format-black-list - Lista archivos con formato pendiente"
	@echo "  make format-ruff       - Formatea con ruff"
	@echo "  make format-ruff-check - Verifica formato con ruff"

shell:
	@echo "Abriendo shell con entorno virtual activado..."
	@. .venv/bin/activate && exec $$SHELL

run:
	@echo "Iniciando la aplicación Streamlit..."
	uv run streamlit run frontend/app.py

# docker build
docker-build:
	@echo "Construyendo imagen en Docker..."
	docker build -t $(APP_IMAGE) .

# docker run
docker-run:
	@echo "Ejecutando la aplicación en Docker..."
	@docker rm -f future-sales-app >/dev/null 2>&1 || true
	@docker run --rm -d --name future-sales-app -p 8501:8501 $(APP_IMAGE)
	@echo "Aplicación en ejecución en http://localhost:8501"
	@echo "Validando health check..."
	@for i in 1 2 3 4 5 6 7 8 9 10; do \
		curl -fsS http://localhost:8501/_stcore/health >/dev/null && break; \
		sleep 2; \
	done
	@curl -fsS http://localhost:8501/_stcore/health && echo "\nHealthy check OK"
	@echo "Mostrando logs del contenedor (Ctrl+C para detener y limpiar)..."
	@trap 'echo ""; echo "Deteniendo contenedor future-sales-app..."; docker stop future-sales-app >/dev/null 2>&1 || true; exit 0' INT TERM; \
		docker logs -f future-sales-app

# auth
auth:
	@echo "Autenticando con AWS CLI..."
	@bash auth.sh
	@printf "Autenticación completada.\n"

deploy-fargate:
	@echo "Desplegando en ECS Fargate (build → push ECR → CloudFormation)..."
	@bash infra/build_ecs.sh

create-ecr-repo:
	@echo "Creando repositorio ECR en AWS..."
	aws ecr create-repository \
		--repository-name future-sales \
		--region us-east-1
# 	Construir el URI del repositorio ECR
	ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
	ECR_URI="${ACCOUNT_ID}.dkr.ecr.us-east-1.amazonaws.com/future-sales"
	@echo "Repositorio ECR creado: ${ECR_URI}"
# 	Autenticarse en ECR
	aws ecr get-login-password --region us-east-1 | \
    docker login --username AWS --password-stdin \
    "${ACCOUNT_ID}.dkr.ecr.us-east-1.amazonaws.com"
	echo "Autenticación en ECR completada."
# 	# tag and push
	docker tag future-sales:latest "${ECR_URI}:latest"
	docker push "${ECR_URI}:latest"
	@echo "Imagen Docker subida a ECR: ${ECR_URI}:latest"
	@echo "Repositorio ECR listo para usar: ${ECR_URI}:latest"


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