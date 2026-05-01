# examen_parcial_arquitectura_datos

![alt text](image.png)

# ITAM Maestría en Ciencia de Datos — Métodos de Gran Escala

## Autores

- **Blanca Azucena Orduña López**

**Repositorio:** https://github.com/azu-ord/examen_parcial_arquitectura_datos



## Descripción del Proyecto

Este proyecto consiste en el desarrollo de un producto de datos para el pronóstico de ventas de 1C Company, desplegado como una aplicación web accesible y funcional para usuarios de negocio

### Caso de uso
Predecir ventas futuras de productos en diferentes tiendas basándose en datos históricos.

### Objetivo
Desarrollar un modelo escalable, testeable y containerizado que permita:

- **Preparación de datos** con validación automática
- **Entrenamiento flexible** con múltiples modelos y hiperparámetros configurables
- **Inferencia en batch** sobre nuevos datos
- **Calidad de código** mediante linting, formateo y pruebas unitarias

### Datos
- **Fuente:** Kaggle — [Predict Future Sales](https://www.kaggle.com/c/competitive-data-science-predict-future-sales)

- **Métricas de desempeño:**
  - **RMSE XGBoost (SageMaker BYOC): 0.9474 — mejora ~3.56% vs baseline**
  - **RMSE XGBoost (pipeline AWS nativo): 0.7407 — mejora ~44.3% vs baseline naive**

---

## Pipeline de Modelado

### Features utilizadas (`FEATURE_COLS`)

| Feature | Tipo | Descripción |
|---|---|---|
| `lag_1`, `lag_2`, `lag_3` | Lag | Ventas de los 3 meses anteriores (exactas) |
| `lag_6`, `lag_12` | Lag | Ventas de 6 y 12 meses atrás (aproximadas en inferencia) |
| `rolling_mean_3`, `rolling_mean_6`, `rolling_mean_12` | Rolling | Media móvil de 3, 6 y 12 meses (shift 1 para evitar leakage) |
| `rolling_std_3` | Rolling | Desviación estándar de 3 meses |
| `item_avg_global` | Global | Promedio histórico de ventas por item (meses 0–32) |
| `shop_avg_global` | Global | Promedio histórico de ventas por tienda (meses 0–32) |
| `shop_id`, `item_id` | Identidad | ID de tienda e item |
| `item_category_id` | Categórico | Categoría del item — captura patrones compartidos entre productos del mismo grupo |

> `item_category_id` se agregó como feature para que el modelo capture patrones de demanda compartidos entre productos de la misma categoría. XGBoost lo consume directamente como entero, sin necesidad de encoding.

### Splits

| Split | Meses | Filas |
|---|---|---|
| Train | 1–32 | 13,571,968 |
| Eval | 33 | 424,124 |
| Predict | 34 | 424,124 |

### Tablas Gold generadas

| Tabla | Partición | Descripción |
|---|---|---|
| `features_ml` | `date_block_num` | Features de entrenamiento e inferencia |
| `forecasts` | `date_block_num` | Pronósticos mes 34 con intervalos de confianza |
| `evaluation_metrics` | `eval_period` | Métricas por par shop-item sobre mes 33 |

---

## Estructura del Repositorio

```
.
├── README.md
├── Dockerfile                  # Imagen Docker de la app Streamlit
├── Makefile                    # Comandos de desarrollo y despliegue
├── config.yaml                 # Configuración centralizada (AWS, RDS, ETL)
├── requirements.txt            # Dependencias completas (notebooks + ML)
├── requirements-app.txt        # Dependencias del frontend Streamlit
├── pyproject.toml              # Metadata del proyecto Python
├── auth.sh                     # Script de autenticación AWS
├── frontend/
│   ├── app.py                  # Aplicación Streamlit (5 páginas)
│   └── config.py               # Estilos y header ITAM
├── infra/
│   ├── build_ecs.sh            # Build, push ECR y deploy CloudFormation
│   ├── ecs-fargate-app.yaml    # Stack CloudFormation — ECS Fargate + ALB
│   └── rds-forecast.yaml       # Stack CloudFormation — RDS PostgreSQL
└── notebooks/
    ├── 01_etl_1c.py            # ETL → S3 Bronze/Silver
    ├── 02_feature_engineering.py  # Features → S3 Gold
    ├── 03_modeling_and_forecast.py # XGBoost train/eval/predict
    └── 04_rds.py               # Carga operacional → RDS
```

---

## Configuración local

### Prerrequisitos

- Python 3.11
- [uv](https://github.com/astral-sh/uv) (`pip install uv`)
- Docker Desktop corriendo
- AWS CLI (`pip install awscli`)

### 1. Credenciales AWS

Cada usuario configura sus propias credenciales. Las credenciales se guardan en `~/.aws/credentials` y nunca se suben al repositorio.

```bash
make auth
```

El script pide Access Key ID y Secret Access Key, fija la región `us-east-1` y verifica la autenticación con `aws sts get-caller-identity`.

### 2. Variables de entorno

Crea un archivo `.env` en la raíz del proyecto (ya está en `.gitignore`):

```bash
DB_NAME=forecast_db
DB_USER=itam
DB_PASSWORD=<password>

DB_HOST_PRIMARY=<endpoint-rds-primary>
DB_HOST_REPLICA=<endpoint-rds-replica>
RDS_SG_ID=<sg-id-rds>
SECRET_ARN=<arn-secrets-manager>
```

Los valores de `DB_HOST_PRIMARY`, `DB_HOST_REPLICA`, `RDS_SG_ID` y `SECRET_ARN` se obtienen de los outputs del stack CloudFormation de RDS (`infra/rds-forecast.yaml`).

### 3. Instalar dependencias

```bash
make install
```

Crea un entorno virtual con Python 3.11 e instala las dependencias del frontend (`requirements-app.txt`).

### 4. Correr la app en local

```bash
make run
```

Levanta Streamlit directamente desde el entorno virtual en `http://localhost:8501`.
Requiere conectividad a RDS (acceso público habilitado en el stack de RDS).
Las credenciales de base de datos se leen del `.env` automáticamente.

### 5. Correr la app en contenedor Docker (local)

Útil para verificar que la imagen funciona correctamente antes de desplegar en Fargate.

```bash
make docker-build
```

Construye la imagen Docker etiquetada como `future-sales:latest` usando `requirements-app.txt`.

```bash
make docker-run
```

Levanta el contenedor en `http://localhost:8501`. El comando:
- Inyecta las variables del `.env` al contenedor (`--env-file .env`)
- Monta `~/.aws` como volumen de solo lectura para que boto3 acceda a Secrets Manager
- Valida el health check (`/_stcore/health`) antes de mostrar los logs
- Se detiene con `Ctrl+C` y limpia el contenedor automáticamente

> Para probar cambios en el frontend antes de un deploy: `make docker-build && make docker-run`

---

## Comandos disponibles

```bash
make help              # Lista todos los comandos
```

| Comando | Descripción |
|---------|-------------|
| `make install` | Crea venv Python 3.11 e instala dependencias |
| `make run` | Corre la app Streamlit en local |
| `make auth` | Configura credenciales AWS |
| `make docker-build` | Construye la imagen Docker |
| `make docker-run` | Corre el contenedor localmente con health check |
| `make deploy-fargate` | Build → push ECR → deploy ECS Fargate en AWS |
| `make run-test` | Ejecuta pruebas con pytest |
| `make format-black` | Formatea código con black |
| `make format-ruff` | Formatea código con ruff |

---

## Despliegue en AWS

### Prerrequisitos

- `make auth` completado
- Docker Desktop corriendo
- `.env` con todos los valores del stack RDS

### Primera vez

**Paso 1 — Desplegar RDS** (solo si no está desplegado):

```bash
aws cloudformation deploy \
  --template-file infra/rds-forecast.yaml \
  --stack-name itam-rds \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides \
      VpcId=<vpc-id> \
      SubnetIds="<subnet-1>,<subnet-2>" \
      DBPassword=<password>
```

Tomar los outputs del stack y llenar el `.env`.

**Paso 2 — Desplegar la app en ECS Fargate:**

```bash
make deploy-fargate
```

El script (`infra/build_ecs.sh`) ejecuta automáticamente:
1. Crea repositorio ECR (idempotente)
2. Build de imagen Docker con `--platform linux/amd64`
3. Push a ECR con tag `GIT_SHA` y `latest`
4. Obtiene VPC y subnets del default VPC
5. Despliega stack CloudFormation `future-sales-app`
6. Imprime la URL pública de la app

**Paso 3 — Conectar ECS con RDS** (solo la primera vez):

Al terminar el deploy, el script imprime un comando `aws ec2 authorize-security-group-ingress`. Ejecutarlo una sola vez para permitir que ECS alcance RDS en el puerto 5432.

### Versiones siguientes

```bash
make deploy-fargate
```

CloudFormation detecta el cambio de imagen y hace rolling update sin downtime.

### Diagnóstico

```bash
# Ver eventos del servicio ECS
aws ecs describe-services \
  --cluster future-sales-cluster \
  --services future-sales \
  --region us-east-1 \
  --query 'services[0].events[:10]'

# Ver logs del contenedor
aws logs tail /ecs/future-sales --follow --region us-east-1
```