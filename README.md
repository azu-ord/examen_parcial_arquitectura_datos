# Reporte del POC — 1C Company Forecast

### Producto de Datos de Pronóstico de Ventas
---
### ITAM Maestría en Ciencia de Datos — Métodos de Gran Escala

---
### Autores
- **Blanca Azucena Orduña López** 
- **Daniel Miranda Badillo**

**Repositorio:** https://github.com/azu-ord/examen_parcial_arquitectura_datos.git

---
## ¿Qué hace este producto?

Convierte los datos históricos de ventas de 1C Company (60 tiendas, 22 000 productos, 34 meses) en pronósticos de demanda para el mes siguiente, accesibles desde una aplicación web.

El equipo de planeación de inventarios puede:
- Consultar el pronóstico de cualquier tienda o producto en segundos
- Descargar pronósticos por categoría en batch.
- Dejar comentarios y marcar productos con predicciones sospechosas.
- Ver métricas de evaluación del modelo.

---

## Arquitectura de la solución

imagen arquitectura

### Flujo de datos end-to-end

```
Kaggle CSV
    │
    ▼
S3 Bronze  ──► S3 Silver ──► S3 Gold/features_ml
(raw)           (clean)           │
                                  ▼
                            SageMaker Studio
                            XGBoost Training
                                  │
                         ┌────────┴────────┐
                         ▼                 ▼
                  S3 Gold/forecasts   S3 Gold/evaluation_metrics
                         │                 │
                         └────────┬────────┘
                                  ▼
                          RDS PostgreSQL
                          (primaria + réplica)
                                  │
                          ECS Fargate (Streamlit)
                                  │
                           URL pública
```

### Servicios AWS utilizados

| Etapa     | Servicio              | Descripción                                                  |
| --------- | --------------------- | ------------------------------------------------------------ |
| Extract   | Kaggle → S3 Bronze    | 5 CSVs (2.9 M transacciones) sin transformar                 |
| Transform | S3 Silver             | Limpieza de tipos, filtro de outliers, join items-categorías |
| Aggregate | S3 Gold · Athena CTAS | Ventas mensuales por (shop, item, mes)                       |
| Features  | S3 Gold · SageMaker   | Lags 1-3-6-12, promedios móviles , promedios globales        |
| Train     | SageMaker Studio      | XGBoost                                                      |
| Predict   | S3 Gold / forecasts   | 424,124 pares shop×item para mes 34                          |
| Serve     | RDS PostgreSQL        | Pronósticos + métricas                                       |
| App       | ECS Fargate           | Streamlit con URL pública                                    |

---

## Diagrama Entidad-Relación (ERD)

Imagen diagrama

### Modelo de datos RDS

| Tabla                | Fuente    | Filas     | Origen          | Lo utiliza              |
| -------------------- | --------- | --------- | --------------- | ----------------------- |
| `shops`              | S3 Silver | 60        | Notebook 04_rds | Streamlit (filtros)     |
| `product_catalog`    | S3 Silver | 22,170    | Notebook 04_rds | Streamlit (filtros)     |
| `forecasts`          | S3 Gold   | 424,124   | Notebook 04_rds | Streamlit (pronósticos) |
| `evaluation_metrics` | S3 Gold   | 424,125   | Notebook 04_rds | Streamlit (evaluación)  |
| `feedback`           | --        | variable  | Streamlit       | Equipo ML               |
| `flagged_products`   | --        | variable  | Streamlit       | Equipo ML               |
| `model_run_log`      | --        | 1 por run | Notebook 04_rds | Observabilidad          |

---

## Pipeline de datos y ML

### Notebooks

| #   | Notebook                         | Capa producida                            |
| --- | -------------------------------- | ----------------------------------------- |
| 01  | `01_etl_1c.ipynb`                | Bronze + Silver                           |
| 02  | `02_feature_engineering.ipynb`   | Gold / `features_ml`                      |
| 03  | `03_modeling_and_forecast.ipynb` | Gold / `forecasts` + `evaluation_metrics` |
| 04  | `04_rds.ipynb`                   | RDS PostgreSQL                            |

### Decisión de inferencia: pre-cómputo offline

Se eligió pre-computar los 424 124 pronósticos en SageMaker y guardarlos en RDS. 

| Criterio          | Pre-cómputo                  | Inferencia in-process                                      |
| ----------------- | ---------------------------- | ---------------------------------------------------------- |
| **Latencia**      | Baja                         | Variable, carga del modelo en cada reinicio del contenedor |
| **Costo**         | Un solo job de entrenamiento | Sin costo extra, pero mayor memoria en Fargate             |
| **Consistencia**  | Mismos números todo el día   | Depende del estado del modelo en memoria                   |
| **Escalabilidad** | 424,124 filas en db.t3.micro | Limitado por RAM del contenedor                            |

La principal limitación de esta decisión es que si quisiéramos actualizar los pronósticos con datos nuevos, tendríamos que volver a correr el pipeline completo y recargar RDS. Lo consideramos aceptable para el MVP, pero en producción lo ideal sería automatizar ese proceso con un pipeline programado.

---

## Evaluación del modelo

| Métrica | Naive (baseline) | XGBoost    | Mejora   |
| ------- | ---------------- | ---------- | -------- |
| RMSE    | 1.3300           | **0.7450** | −44.0%   |
| MAE     | 0.3408           | **0.2451** | −28.1%   |
| MAPE    | 96.28%           | **73.61%** | −23.5 pp |

- **Período de evaluación:** mes 33 (octubre 2015)
- **Período de pronóstico:** mes 34 (noviembre 2015)
- **Pares evaluados:** 424,124 (shop × item activos)
- **Early stopping:** 29 árboles (de un máximo de 1 000)

> El modelo supera al naive en todas las métricas sobre el conjunto de evaluación.

---

## Aplicación Streamlit

> **URL de la app:** http://future-sales-alb-1133099785.us-east-1.elb.amazonaws.com/


Imagen app

### Vistas implementadas

La app está organizada en tres secciones en el sidebar. Las lecturas van a la réplica RDS y las instancias de feedback/flagged van a la instancia primaria.

- **📈 Pronóstico Puntual** : selección en cascada Categoría → Producto → Tienda. Muestra demanda estimada e intervalo de confianza inferior/superior.
- **📦 Pronóstico Batch** : carga de CSV con pares `shop_id`/`item_id`. Consulta en batch y descarga de resultados en CSV.
- **📊 Evaluación de modelos** : KPIs globales (RMSE/MAE/MAPE) vs. naive baseline, RMSE promedio por categoría, y top N pares con mayor error.
- **💬 Feedback negocio** : formulario con correo, categoría, tienda y producto; checkbox para marcar el producto como problemático directamente desde el mismo formulario.
- **🛠️ Productos Problema** : lista de productos flaggeados con tienda, motivo y fecha; descarga en CSV para el equipo de ML.

---

## Ejecución

### Prerrequisitos

```bash
# 1. Clonar el repo
git clone <URL_REPO>
cd proyecto_parcial

# 2. Instalar dependencias
pip install -r requirements.txt

# 3. Configurar bucket en config.yaml
# aws.s3_bucket: "itam-1c-forecast-TU_NOMBRE"

# 4. Descargar datos de Kaggle
export KAGGLE_API_TOKEN=KGAT_xxxxxxxx
pip install kaggle -q
kaggle datasets download -d ndarshan2797/english-converted-datasets -p data/raw/ --unzip
```

### Ejecutar el pipeline

```bash
# En SageMaker Studio (en orden):
notebooks_finales/01_etl_1c.ipynb
notebooks_finales/02_feature_engineering.ipynb
notebooks_finales/03_modeling_and_forecast.ipynb

# Desplegar RDS (CloudFormation):
aws cloudformation deploy \
  --template-file rds-forecast.yaml \
  --stack-name itam-1c-forecast-rds \
  --parameter-overrides DBPassword=<password>

# Cargar RDS:
notebooks_finales/04_rds.ipynb

# Desplegar app (CloudFormation):
# Instrucciones Dani#########
```

---

## Estimación de costo mensual

| Servicio | Instancia / Uso | Costo estimado/mes |
|----------|----------------|-------------------|
| RDS PostgreSQL primaria | db.t3.micro, 20 GB gp3 | ~$15 |
| RDS Read Replica | db.t3.micro | ~$15 |
| ECS Fargate (Streamlit) | 0.25 vCPU, 0.5 GB | ~$5 |
| S3 (Data Lake) | ~50 GB + requests | ~$3 |
| Glue + Athena | Uso eventual para re-entrenamiento | ~$1 |
| Secrets Manager | 1 secret | < $1 |
| SageMaker Studio — ETL | ml.m5.large, ~20 min (NB01 + NB02) | ~$0.04 por ejecución |
| SageMaker Studio — Training | ml.m5.large, ~30 min (NB03) | ~$0.06 por ejecución |
| **Total estimado (infraestructura activa)** | | **~$40/mes** |
| **Total estimado (POC inactivo)** | Solo S3 + Secrets Manager | **~$3/mes** |

> Destruir RDS y ECS cuando no se use activamente reduce el costo a ~$3/mes. CloudFormation permite recrear toda la infraestructura en ~10 minutos.

---

## Estructura del repositorio

```
.
└── examen_parcial_arquitectura_datos
    ├── Dockerfile
    ├── Makefile
    ├── README.md
    ├── auth.sh
    ├── config.yaml
    ├── data
    │   └── batch_tests
    │       ├── shop_items.csv
    │       └── shop_items_2.csv
    ├── frontend
    │   ├── __init__.py
    │   ├── app.py
    │   └── config.py
    ├── infra
    │   ├── build_ecs.sh
    │   ├── ecs-fargate-app.yaml
    │   └── rds-forecast.yaml
    ├── main.py
    ├── notebooks
    │   ├── 01_etl_1c.ipynb
    │   ├── 01_etl_1c.py
    │   ├── 02_feature_engineering.ipynb
    │   ├── 02_feature_engineering.py
    │   ├── 03_modeling_and_forecast.ipynb
    │   ├── 03_modeling_and_forecast.py
    │   ├── 04_rds.ipynb
    │   └── 04_rds.py
    ├── pyproject.toml
    ├── rds-forecast.yaml
    ├── reporte.md
    ├── requirements-app.txt
    ├── requirements.txt
    └── uv.lock
```

---
 
## Recursos desplegados

### 1 ECS Fargate — servicio Streamlit corriendo



## 2 CloudFormation — stacks en CREATE_COMPLETE



### 3 ECR — imagen Docker publicada


### 4 RDS — instancia disponible + réplica


### 5 Endpoint público en el browser


---
## Uso de herramientas de IA en el proyecto

| **Configuración desde AWS**                   | Apoyo en la estructuración del `config.yaml` para centralizar parámetros del proyecto (bucket, rutas S3, Glue, validaciones)                                                              |
| --------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Lectura de Silver desde Athena**            | Consulta sobre cómo leer la capa Silver directamente desde Athena usando `awswrangler` por la limitación de espacio en disco en SageMaker Studio.                                         |
| **Features de media móvil y lags**            | Consulta sobre el uso de `rolling` (medias móviles) con `shift(1)` para evitar data leakage                                                                                               |
| **Optimización de memoria en features**       | Apoyo en la implementación de `reduce_dtypes()` para ajustar las columnas a `float32` e `int32`, para reducir el uso de memoria de features durante el entrenamiento.                     |
| **Carga de features en chunks (notebook 03)** | Consulta sobre cómo cargar los Parquets de `features_ml` en chunks usando `chunked=True` en `awswrangler` para evitar errores de memoria al cargar los 13 millones de filas en SageMaker. |
| **Logs del pipeline**                         | Integración del log  para registrar descripciones, tiempos y conteos por etapa.                                                                                                           |
| **Diagramas Mermaid notebook 04**             | Generación de los diagramas de arquitectura y ERD en formato Mermaid                                                                                                                      |
| **Documentación**                             | Generación del esqueleto de este reporte y del `README.md`.                                                                                                                               |
