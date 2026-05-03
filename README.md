![logo](screenshots/logo_itam.png)

# ITAM Maestría en Ciencia de Datos — Métodos de Gran Escala

## Autores

- **Blanca Azucena Orduña López**
- **Daniel Miranda Badillo**

**Repositorio:** https://github.com/azu-ord/examen_parcial_arquitectura_datos.git

**URL aplicación:** http://future-sales-alb-1133099785.us-east-1.elb.amazonaws.com/

**Video**: https://drive.google.com/file/d/1FVEHXb8YCK-WGAWKFcopO6QIUrJo4YRM/view?usp=sharing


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
  - **RMSE XGBoost (pipeline AWS nativo): 0.7450 — mejora ~44.0% vs baseline naive**

---

## Flujo de datos

```
Kaggle CSV
    │
    ▼
S3 Bronze  ──► S3 Silver ──► S3 Gold / features_ml
(raw)           (clean)              │
                                     ▼
                               SageMaker Studio
                               XGBoost Training
                                     │
                          ┌──────────┴──────────┐
                          ▼                     ▼
                   S3 Gold / forecasts   S3 Gold / evaluation_metrics
                          │                     │
                          └──────────┬──────────┘
                                     ▼
                             RDS PostgreSQL
                             (primaria + réplica)
                                     │
                             ECS Fargate (Streamlit)
                                     │
                              URL pública
```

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

## Aplicación Desplegada

| | |
|---|---|
| **URL pública** | http://future-sales-alb-1133099785.us-east-1.elb.amazonaws.com/ |
| **Plataforma** | AWS ECS Fargate |
| **Región** | us-east-1 |

> La aplicación estará disponible hasta que el equipo docente confirme la evaluación.

---

## Arquitectura de la Solución

![Arquitectura](screenshots/examen_parcial.drawio.png)

El sistema se divide en dos capas principales:

**Capa de datos y ML (offline):**
- Datos crudos de Kaggle ingestados a **S3 Bronze** vía AWS Glue Catalog
- Transformación Bronze → Silver → Gold con SageMaker Processing
- Feature engineering con lags (1,2,3,6,12 meses) y ventanas móviles (3,6,12 meses)
- Entrenamiento de modelos XGBoost y Naive en SageMaker
- Pronósticos pre-computados almacenados en **S3 Gold** y consultables vía **Amazon Athena**

**Capa de serving (online):**
- Tablas operacionales cargadas en **RDS PostgreSQL** (catálogos, forecasts, métricas, feedback)
- Réplica de lectura de RDS para separar tráfico de consultas del de escrituras
- Aplicación **Streamlit** containerizada en Docker, imagen publicada en **ECR**
- Servicio desplegado en **ECS Fargate** mediante stack de **CloudFormation**
- Credenciales de base de datos gestionadas con **AWS Secrets Manager**

**Decisión de diseño — inferencia pre-computada vs en tiempo real:**
Se optó por pre-computar todos los pronósticos offline y almacenarlos en RDS. Esto garantiza latencia de respuesta < 1 segundo para el usuario final, costo operativo mínimo (sin endpoints de SageMaker activos), y disponibilidad 24/7 sin dependencia del estado de un modelo en memoria.

---

## Modelo de Datos (ERD)

![ERD](screenshots/erd.png)

### Tablas en RDS PostgreSQL

| Tabla | Propósito | Escribe | Consume |
|---|---|---|---|
| `shops` | Catálogo de tiendas | ETL offline | App (lectura) |
| `product_catalog` | Catálogo de productos y categorías | ETL offline | App (lectura) |
| `sales_history` | Ventas históricas meses 22–33 | ETL offline | App — gráficas |
| `forecasts` | Pronósticos mes 34 con IC | ETL offline | App — vista puntual y batch |
| `evaluation_metrics` | RMSE/MAE/MAPE por par shop-item | ETL offline | App — evaluación |
| `feedback` | Observaciones del equipo de negocio | App (escritura) | Equipo ML |
| `flagged_products` | Productos marcados como problemáticos | App (escritura) | Equipo ML |

---

## Tour de la Aplicación

### Pronóstico Puntual
Permite filtrar por categoría, tienda y producto. Muestra forecast con intervalos de confianza, gráfica histórica + proyección, tabla de datos y desglose por tienda o categoría.

![Puntual](screenshots/preview_front_streamlit.png)

### Pronóstico Batch
Dos modos: selección por filtros (categoría/tienda) y carga de CSV con pares shop_id/item_id. Exporta resultados en CSV ordenados por mayor demanda.

![Batch](screenshots/batch_view.png)

### Evaluación de Modelos
KPIs globales, scatter plot Forecast vs Real, RMSE por categoría y top pares con mayor error.

![Evaluacion](screenshots/evaluation_view.png)

### Feedback y Productos Problema
Captura observaciones del equipo de negocio y lista productos identificados como problemáticos para revisión del equipo de ML.

![Feedback](screenshots/feedback_view.png)
![Productos Problema](screenshots/problem_view.png)

---

## Recursos AWS Desplegados

### ECS Fargate — servicio corriendo

![ECS](screenshots/ECS.jpeg)

### CloudFormation — stacks en CREATE_COMPLETE

![CloudFormation](screenshots/stack.jpeg)

### RDS

![RDS](screenshots/RDS.jpeg)

### ECR

![ECR](screenshots/ECR.jpeg)


---

## Estimación de Costos Mensuales

| Servicio | Configuración | Costo est./mes (USD) |
|---|---|---|
| RDS PostgreSQL primaria | db.t3.micro, 20 GB gp3, us-east-1 | ~$15 |
| RDS Read Replica | db.t3.micro | ~$15 |
| ECS Fargate (Streamlit) | 0.25 vCPU, 0.5 GB RAM, 24/7 | ~$5 |
| Amazon S3 (Data Lake) | ~50 GB + requests | ~$3 |
| Glue + Athena | Uso eventual para re-entrenamiento | ~$1 |
| Secrets Manager | 1 secret | < $1 |
| SageMaker Studio — ETL | ml.m5.large, ~20 min (NB01 + NB02) | ~$0.04 por ejecución |
| SageMaker Studio — Training | ml.m5.large, ~30 min (NB03) | ~$0.06 por ejecución |
| **TOTAL estimado (infraestructura activa)** | | **~$40/mes** |
| **TOTAL estimado (POC inactivo)** | Solo S3 + Secrets Manager | **~$3/mes** |

> Para apagar recursos: detener el servicio ECS y poner las instancias RDS en estado `stopped`. El costo baja a ~$3/mes (solo almacenamiento).

---

## Limitaciones y Próximos Pasos

**Limitaciones del MVP:**
- Los pronósticos son estáticos (mes 34 / Nov 2015) — no hay reentrenamiento automático con datos nuevos
- El modelo global XGBoost puede no capturar bien productos con patrones muy atípicos o de lanzamiento reciente
- No hay autenticación de usuarios en la app — cualquier persona con la URL puede acceder

**Próximos pasos para producción:**
- Implementar un pipeline de reentrenamiento mensual automático (SageMaker Pipelines + EventBridge)
- Agregar autenticación (Cognito o similar)
- Modelos por segmento de categoría para productos con alta varianza
- Monitoreo de drift con CloudWatch + alertas SNS

---

## Comandos de Desarrollo y Despliegue


### Requisitos previos
- Python 3.11, [uv](https://github.com/astral-sh/uv), Docker, AWS CLI configurado
- Archivo `.env` con credenciales de RDS (ver `.env.example`)

### Desarrollo local

```bash
# Instalar dependencias en entorno virtual
make install

# Ejecutar la app en local (requiere .env)
make run

# Abrir shell con el entorno virtual activado
make shell
```

### Docker

```bash
# Construir imagen
make docker-build

# Ejecutar contenedor local con health check
make docker-run
```

### Despliegue en AWS

```bash
# Configurar credenciales AWS
make auth

# Crear repositorio ECR y subir imagen
make create-ecr-repo

# Build completo → push ECR → despliegue en ECS Fargate vía CloudFormation
make deploy-fargate
```

### Calidad de código

```bash
# Ejecutar pruebas unitarias
make run-test

# Formatear con black y ruff
make format-black
make format-ruff

# Solo verificar formato (sin modificar archivos)
make format-black-check
make format-ruff-check
```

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
├── .env.example                # Plantilla de variables de entorno
├── frontend/
│   ├── app.py                  # Aplicación Streamlit (5 páginas)
│   └── config.py               # Estilos y header ITAM
├── infra/
│   ├── build_ecs.sh            # Build, push ECR y deploy CloudFormation
│   ├── ecs-fargate-app.yaml    # Stack CloudFormation — ECS Fargate + ALB
│   └── rds-forecast.yaml       # Stack CloudFormation — RDS PostgreSQL
├── notebooks/
│   ├── 01_etl_1c.py            # ETL → S3 Bronze/Silver
│   ├── 02_feature_engineering.py  # Features → S3 Gold
│   ├── 03_modeling_and_forecast.py # XGBoost train/eval/predict
│   └── 04_rds.py               # Carga operacional → RDS
├── docs/
│   ├── arquitectura.drawio
│   ├── arquitectura.png
│   ├── erd.drawio
│   ├── erd.png
│   └── screenshots/
└── tests/
```

---

## USO DE HERRAMIENTAS DE AI EN EL PROYECTO

Se utilizó **Claude Sonnet (Anthropic)** como herramienta de asistencia durante el desarrollo. El equipo la empleó como asistente de programación, no como sustituto del razonamiento ni de las decisiones de ingeniería.

| Área | Uso |
|---|---|
| **Configuración desde AWS** | Apoyo en la estructuración del `config.yaml` para centralizar parámetros del proyecto (bucket, rutas S3, Glue, validaciones) |
| **Lectura de Silver desde Athena** | Consulta sobre cómo leer la capa Silver directamente desde Athena usando `awswrangler` por la limitación de espacio en disco en SageMaker Studio |
| **Features de media móvil y lags** | Consulta sobre el uso de `rolling` con `shift(1)` para evitar data leakage |
| **Optimización de memoria en features** | Apoyo en la implementación de `reduce_dtypes()` para ajustar columnas a `float32` e `int32` y reducir uso de memoria durante el entrenamiento |
| **Carga de features en chunks (notebook 03)** | Consulta sobre cómo cargar Parquets de `features_ml` en chunks con `chunked=True` en `awswrangler` para evitar errores de memoria con 13 M filas en SageMaker |
| **Logs del pipeline** | Integración del log para registrar descripciones, tiempos y conteos por etapa |
| **Diagramas Mermaid notebook 04** | Generación de los diagramas de arquitectura y ERD en formato Mermaid |
| **Diseño y desarrollo del frontend Streamlit** | Apoyo en la implementación de componentes de UI, layout de columnas, lógica de filtros y visualizaciones con Plotly |
| **Estilos CSS** | Asistencia en el diseño del sistema de estilos (cards, topbar, colores ITAM) dentro de `config.py` |
| **Gráficos de evaluación de modelos** | Generación del scatter plot Forecast vs Ventas Reales y el bar chart de RMSE por categoría en la pestaña de Evaluación |
| **Revisión de queries SQL** | Revisión de consultas para agregaciones y filtros dinámicos en las vistas puntual y batch |
| **Documentación** | Generación del esqueleto de este reporte y del `README.md` |

**Lo que NO fue generado por IA:**
- El pipeline de datos (Bronze/Silver/Gold) y los ETLs en SageMaker
- El entrenamiento del modelo XGBoost y el modelo Naive
- La arquitectura de infraestructura (CloudFormation, ECS, RDS)
- El diseño del modelo de datos (ERD y tablas RDS)
- El análisis y las decisiones de diseño del producto


---

## Configuración local

### Prerrequisitos

- Python 3.11
- [uv](https://github.com/astral-sh/uv) (`pip install uv`)
- Docker Desktop corriendo
- AWS CLI (`pip install awscli`)
- Datos guardados en data/raw/ 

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


### 3. Ejecutar el pipeline de datos y ML
```bash

# En SageMaker Studio (en orden):
notebooks/01_etl_1c.ipynb
notebooks/02_feature_engineering.ipynb
notebooks/03_modeling_and_forecast.ipynb

# Desplegar RDS (CloudFormation):
aws cloudformation deploy \
  --template-file infra/rds-forecast.yaml \
  --stack-name itam-rds \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides \
      VpcId=<vpc-id> \
      SubnetIds="<subnet-1>,<subnet-2>" \
      DBPassword=<password>

# Cargar RDS:
notebooks/04_rds.ipynb

```

### 4. Instalar dependencias

```bash
make install
```

Crea un entorno virtual con Python 3.11 e instala las dependencias del frontend (`requirements-app.txt`).

### 5. Correr la app en local

```bash
make run
```

Levanta Streamlit directamente desde el entorno virtual en `http://localhost:8501`.
Requiere conectividad a RDS (acceso público habilitado en el stack de RDS).
Las credenciales de base de datos se leen del `.env` automáticamente.

### 6. Correr la app en contenedor Docker (local)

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