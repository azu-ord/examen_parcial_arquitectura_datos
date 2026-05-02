# ITAM Maestría en Ciencia de Datos — Métodos de Gran Escala

## Autores

- **Blanca Azucena Orduña López**
- **Daniel Miranda Badillo**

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

## Aplicación Desplegada

| | |
|---|---|
| **URL pública** | http://future-sales-alb-1133099785.us-east-1.elb.amazonaws.com/ |
| **Plataforma** | AWS ECS Fargate |
| **Región** | us-east-1 |

> La aplicación estará disponible hasta que el equipo docente confirme la evaluación.

---

## Arquitectura de la Solución

![Arquitectura](examen_parcial.drawio.png)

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

![ERD](docs/erd.png)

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

![Puntual](preview_front_streamlit.png)

### Pronóstico Batch
Dos modos: selección por filtros (categoría/tienda) y carga de CSV con pares shop_id/item_id. Exporta resultados en CSV ordenados por mayor demanda.

![Batch](batch_view.png)

### Evaluación de Modelos
KPIs globales, scatter plot Forecast vs Real, RMSE por categoría y top pares con mayor error.

![Evaluacion](evaluation_view.png)

### Feedback y Productos Problema
Captura observaciones del equipo de negocio y lista productos identificados como problemáticos para revisión del equipo de ML.

![Feedback](feedback_view.png)
![Productos Problema](problem_view.png)

---

## Recursos AWS Desplegados

![ECS](docs/screenshots/aws_ecs.png)
![CloudFormation](docs/screenshots/aws_cfn.png)
![RDS](docs/screenshots/aws_rds.png)
![ECR](docs/screenshots/aws_ecr.png)

---

## Estimación de Costos Mensuales

| Servicio | Configuración | Costo estimado/mes |
|---|---|---|
| ECS Fargate | 0.25 vCPU · 0.5 GB · 1 tarea | ~$8 USD |
| RDS PostgreSQL | db.t3.micro · Multi-AZ off · 20 GB | ~$15 USD |
| RDS Read Replica | db.t3.micro · 20 GB | ~$15 USD |
| S3 | ~10 GB datos + consultas Athena | ~$3 USD |
| ECR | 1 imagen ~500 MB | ~$1 USD |
| Secrets Manager | 1 secret | ~$0.40 USD |
| **Total estimado** | | **~$42 USD/mes** |

> Para apagar recursos: detener el servicio ECS y poner las instancias RDS en estado `stopped`. El costo baja a ~$5/mes (solo almacenamiento).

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
├── Makefile
├── Dockerfile
├── requirements-app.txt
├── .env.example
├── frontend/
│   ├── app.py              # Aplicación Streamlit principal
│   └── config.py           # Estilos CSS y componentes de UI
├── infra/
│   ├── build_ecs.sh        # Script de despliegue ECS
│   └── cloudformation/     # Stacks de CloudFormation
├── notebooks/              # EDA, feature engineering, entrenamiento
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

Se utilizó **Claude Sonnet (Anthropic)** como herramienta de asistencia durante el desarrollo del proyecto, específicamente en las siguientes áreas:

| Área | Uso |
|---|---|
| **Diseño y desarrollo del frontend Streamlit** | Apoyo en la implementación de componentes de UI, layout de columnas, lógica de filtros y visualizaciones con Plotly |
| **Estilos CSS** | Asistencia en el diseño del sistema de estilos (cards, topbar, colores ITAM) dentro de `config.py` |
| **Gráficos de evaluación de modelos** | Generación del scatter plot Forecast vs Ventas Reales y el bar chart de RMSE por categoría en la pestaña de Evaluación |
| **Revisión de queries SQL** | Revisión de consultas para agregaciones y filtros dinámicos en las vistas puntual y batch |

**Lo que NO fue generado por IA:**
- El pipeline de datos (Bronze/Silver/Gold) y los ETLs en SageMaker
- El entrenamiento del modelo XGBoost y el modelo Naive
- La arquitectura de infraestructura (CloudFormation, ECS, RDS)
- El diseño del modelo de datos (ERD y tablas RDS)
- El análisis y decisiones de diseño del producto

El equipo utilizó la herramienta como asistente de programación, no como sustituto del razonamiento y las decisiones de ingeniería.