![logo](screenshots/logo_itam.png)

# Reporte del POC — 1C Company Forecast
### Producto de Datos de Pronóstico de Ventas

---

### ITAM Maestría en Ciencia de Datos — Métodos de Gran Escala
---
### Autores

- **Blanca Azucena Orduña López**

- **Daniel Miranda Badillo**

**Repositorio:** https://github.com/azu-ord/examen_parcial_arquitectura_datos.git

**URL aplicación:** http://future-sales-alb-1133099785.us-east-1.elb.amazonaws.com/

**Video**: https://drive.google.com/file/d/1FVEHXb8YCK-WGAWKFcopO6QIUrJo4YRM/view?usp=sharing

---
## 1. Descripción del Problema de Negocio

1C Company opera 60 tiendas con un catálogo de aproximadamente 22 000 productos. Las decisiones de abastecimiento se tomaban con información desactualizada y dependían de analistas que ejecutaban notebooks manualmente. El COO obtuvo presupuesto para un MVP que empodere a los equipos de planeación, finanzas y operaciones con pronósticos de demanda accesibles para los diferentes roles de la compañía utilizando machine learning. El MPV debe ser entregado en 2 semanas y tiene un presupuesto limitado.

### 1.1 Requisitos extraídos de la voz del cliente

| Stakeholder                     | Necesidad                                               | Requisito técnico derivado             |
| ------------------------------- | ------------------------------------------------------- | -------------------------------------- |
| VP Planeación de Demanda        | Filtrar por tienda/categoría, respuesta en segundos     | RDS + Streamlit con latencia en segundos      |
| Director de Finanzas            | Archivo de pronósticos por categoría, botón de descarga | Modo batch con exportación CSV         |
| Líder de BI                     | Cortes propios sobre pronósticos desde una UI           | Filtros interactivos en Streamlit      |
| COO                             | URL pública sin laptop encendida                        | ECS Fargate con imagen en ECR          |
| CFO                             | Costo acotado, estimación mensual explícita             | db.t3.micro + Fargate 0.25 vCPU        |
| Ingeniero de plataforma         | Logs, conteo de llamadas, trazabilidad                  | `model_run_log` en RDS                 |
| CTO                             | Diagrama limpio, justificación de cada servicio         | README + reporte con draw.io           |
| Ciberseguridad                  | Datos en tablas, no en aplicaciones de cómputo          | RDS como capa operacional              |
| Chief Applied Scientist         | KPIs de error por grupo, ground truth vs predicción     | `evaluation_metrics` en RDS            |
| Líder de Planeación Inventarios | Feedback por producto, lista de productos con problemas | `feedback` + `flagged_products` en RDS |

---

## 2. Arquitectura de la Solución


![Arquitectura](screenshots/examen_parcial.drawio.png)

### 2.1 Flujo de datos end-to-end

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

| Etapa | Servicio | Descripción |
|---|---|---|
| Extract | Kaggle → S3 Bronze | 5 CSVs (2.9 M transacciones) sin transformar |
| Transform | S3 Silver | Limpieza de tipos, filtro de outliers, join items-categorías |
| Aggregate | S3 Gold · Athena CTAS | Ventas mensuales por (shop, item, mes) |
| Features | S3 Gold · SageMaker | Lags 1-3-6-12, promedios móviles , promedios globales |
| Train | SageMaker Studio | XGBoost |
| Predict | S3 Gold / forecasts | 424 124 pares shop×item para mes 34 |
| Serve | RDS PostgreSQL | Pronósticos + métricas |
| App | ECS Fargate | Streamlit con URL pública |

### 2.2 Servicios AWS — justificación de diseño

| Servicio | Rol | Justificación |
|---|---|---|
| **Amazon S3** | Data Lake Bronze / Silver / Gold | Almacenamiento desacoplado del cómputo a bajo costo|
| **Glue Data Catalog** | Metastore de esquemas Parquet | Permite SQL sobre S3 sin mover datos; integración nativa con Athena |
| **Amazon Athena** | CTAS analíticos sobre Gold | Serverless, pago por consulta |
| **SageMaker Studio** | Entrenamiento y feature engineering | Entorno gestionado con acceso directo a S3|
| **Amazon RDS PostgreSQL** | Capa operacional | Latencia baja en consultas por índice vs. Athena (que escanea archivos en S3) |
| **RDS Read Replica** | Lecturas de Streamlit | Aísla lecturas de la app del proceso de carga ETL; replicación asíncrona |
| **AWS Secrets Manager** | Credenciales de RDS | Nunca hardcodeadas en código; rotación futura sin cambiar código |
| **AWS CloudFormation** | IaC RDS + ECS | Reproducibilidad; destrucción limpia al cierre del POC |
| **Amazon ECR** | Registro de imagen Docker | Fuente de verdad de la imagen; integración nativa con ECS |
| **Amazon ECS Fargate** | Runtime Streamlit | Serverless de contenedores; URL pública |

---

## 3. Modelo de Datos

![ERD](screenshots/erd.png)

### 3.1 Descripción de tablas

| Tabla | PK | Filas | Creación | Usuario | Propósito |
|---|---|---|---|---|---|
| `shops` | `shop_id` | 60 | 04_rds | Streamlit | Catálogo de tiendas |
| `product_catalog` | `item_id` | 22 170 | 04_rds | Streamlit | Catálogo de productos con categoría |
| `forecasts` | shop + item + mes + version | 424 124 | 04_rds | Streamlit | Pronósticos pre-computados mes 34 |
| `evaluation_metrics` | shop + item + granularity + período | 424 125 | 04_rds | Streamlit | RMSE / MAE / MAPE por par y global |
| `feedback` | `feedback_id` (auto) | variable | Streamlit | Equipo ML | Comentarios del negocio por producto |
| `flagged_products` | `flagged_id` (auto) | variable | Streamlit | Equipo ML | Productos marcados con problemas |
| `model_run_log` | `run_id` (auto) | 1 por run | 04_rds | Observabilidad | Registro de ejecuciones del pipeline |

---

## 4. Pipeline de Datos y ML

### 4.1 Bronze Layer — datos crudos

Se cargan 5 archivos CSV de Kaggle a S3 Bronze sin transformar. La función `load_bronze()` usa `awswrangler` con `mode='overwrite'` para garantizar idempotencia en re-ejecuciones.

| Dataset | Filas | Columnas clave |
|---|---|---|
| `sales_train` | 2 935 849 | date, shop_id, item_id, item_price, item_cnt_day |
| `items` | 22 170 | item_id, item_name, item_category_id |
| `item_categories` | 84 | item_category_id, item_category_name |
| `shops` | 60 | shop_id, shop_name |
| `test` | 214 200 | shop_id, item_id (pares a predecir) |

### 4.2 Silver Layer — datos limpios

- **`shops`:** strip de espacios en `shop_name`. Columnas: `shop_id`, `shop_name`.
- **`item_categories`:** extracción de categoría general. Nueva columna: `general_category`.
- **`items`:** join con `item_categories` para agregar `item_category_name` y `general_category`. Rename: `category_id a item_category_id`.
- **`sales_train`:** Ajuste tipo fecha, conservarr `item_price` (≥ 0), rango de devoluciones `item_cnt_day` (−100 a 5 000). Particionado por `year/month`.

### 4.3 Gold Layer — ventas mensuales y features ML

Athena CTAS agrega `sales_train` por `(shop_id, item_id, date_block_num)` produciendo `item_cnt_month`, `revenue_month`, `avg_price` y `days_with_sales`. Sobre esta tabla el Notebook 02 construye `features_ml` con 14 420 216 filas particionadas por `date_block_num`.

| Feature | Descripción | Por qué se incluye |
|---|---|---|
| `lag_1`, `lag_2`, `lag_3` | Ventas de los 3 meses anteriores | Captura tendencia reciente |
| `lag_6`, `lag_12` | Ventas de 6 y 12 meses atrás | Captura estacionalidad semestral/anual |
| `rolling_mean_3/6/12` | Media móvil con `shift(1)` | Suaviza ruido; `shift` evita data leakage |
| `rolling_std_3` | Desviación estándar 3 meses | Proxy de variabilidad para intervalos de confianza |
| `item_avg_global` | Media histórica por item (meses 0–32) | Promedio global del nivel de ventas |
| `shop_avg_global` | Media histórica por tienda (meses 0–32) | Captura diferencias de volumen entre tiendas |
| `shop_id`, `item_id` | IDs de tienda y producto | Identidad del par a predecir |
| `item_category_id` | Categoría del producto | Captura patrones de demanda compartidos entre productos del mismo grupo; XGBoost lo consume directamente como entero, sin encoding |

### 4.4 Decisión de inferencia: pre-cómputo offline

Se eligió pre-computar los 424 124 pronósticos en SageMaker y guardarlos en RDS. 

| Criterio | Pre-cómputo| Inferencia in-process |
|---|---|---|
| **Latencia** |Baja | Variable, carga del modelo en cada reinicio del contenedor |
| **Costo** | Un solo job de entrenamiento | Sin costo extra, pero mayor memoria en Fargate |
| **Consistencia** | Mismos números todo el día | Depende del estado del modelo en memoria |
| **Escalabilidad** | 424 124 filas en db.t3.micro | Limitado por RAM del contenedor |


La principal limitación de esta decisión es que si quisiéramos actualizar los pronósticos con datos nuevos, tendríamos que volver a correr el pipeline completo y recargar RDS. Lo consideramos aceptable para el MVP, pero en producción lo ideal sería automatizar ese proceso con un pipeline programado.

### 4.5 Manejo de credenciales con Secrets Manager

El secret `itam/rds/1c-forecast/credentials` almacena `username`, `password`, `dbname` y `port`. El endpoint se agrega manualmente desde los outputs del stack de CloudFormation. Tanto el notebook 04_rds como la app Streamlit llaman a `get_secret()` para construir la URL de conexión en memoria.

---

## 5. Evaluación del Modelo

### 5.1 Configuración del experimento

| Parámetro | Valor |
|---|---|
| Algoritmo | XGBoost Regressor |
| `n_estimators` (máx) | 1 000 (early stopping: 50 rondas) |
| Árboles finales | 29 |
| `learning_rate` | 0.05 |
| `max_depth` | 6 |
| `subsample` / `colsample_bytree` | 0.8 / 0.8 |
| Período de entrenamiento | Meses 1–32 |
| Período de evaluación | Mes 33 — octubre 2015 |
| Período de pronóstico | Mes 34 — noviembre 2015 |
| Target | `item_cnt_month` (ventas mensuales, rango [0, 20]) |
| Features | lags + promedios móviles + promedios globales + shop_id + item_id |

### 5.2 Resultados vs. baseline naive

El baseline naive predice que las ventas del próximo mes son iguales a las del mismo mes del año anterior (`lag_12`), utilizando `lag_1` si `lag_12 = 0`.

| Métrica | Naive (baseline) | XGBoost | Mejora |
|---|---|---|---|
| **RMSE** | 1.3300 | **0.7450** | −44.0% |
| **MAE** | 0.3408 | **0.2451** | −28.1% |
| **MAPE** | 96.28% | **73.61%** | −23.5 pp |

El modelo XGBoost supera al naive en todas las métricas sobre el conjunto de evaluación.

### 5.3 Feature importance

![FEATURES](screenshots/feature_importance.png)

### 5.4 Intervalos de confianza

Los intervalos se calculan usando `rolling_std_3` como proxy de variabilidad. Para pares con varianza cero (ventas constantes de 0 en los últimos 3 meses - ~95.5% de los pares), se aplica un piso mínimo de ±RMSE (0.74 unidades) para evitar intervalos colapsados en la visualización.

---

## 6. Tour de la Aplicación Streamlit

> **URL pública:** http://future-sales-alb-1133099785.us-east-1.elb.amazonaws.com/

La app está organizada en tres secciones en el sidebar: **Consulta**, **Análisis** y **Operaciones**. La navegación usa `st.session_state` para mantener la vista activa sin recargar la página. Las lecturas van a la réplica RDS y los escrituras (feedback, flagged) van a la instancia primaria.

### 6.1 📈 Pronóstico Puntual

![Pronóstico Puntual](screenshots/preview_front_streamlit.png)

El usuario selecciona en cascada: **Categoría → Producto → Tienda**. La app devuelve tres métricas en tarjetas: demanda estimada, intervalo inferior e intervalo superior. Incluye un expander con la explicación de cómo interpretar el pronóstico y la fuente del intervalo de confianza (desviación estándar histórica del par tienda-producto).

### 6.2 Pronóstico Batch

![Pronóstico Batch](screenshots/batch_view.png)

El usuario sube un CSV con columnas `shop_id` e `item_id`. La app consulta la tabla `forecasts` en RDS usando una cláusula `IN` con todos los pares simultáneamente, sin degradar la experiencia del resto de usuarios. El resultado incluye nombre de tienda, nombre de producto, categoría, `forecast_qty`, `forecast_ic_lo` y `forecast_ic_hi`. Descarga disponible en CSV. Incluye botón para descargar un CSV de ejemplo.

### 6.3 Evaluación de Modelos

![Evaluación de Modelos](screenshots/evaluation_view.png)

Tres bloques:
- **Métricas globales** - RMSE, MAE, MAPE del modelo v1.0 con comparación inline contra el baseline naive (RMSE 1.3300) y la mejora porcentual.
- **RMSE promedio por categoría** - tabla con RMSE y MAE agregados por `item_category_name` y conteo de pares, ordenada de mayor a menor error.
- **Top N pares con mayor error** - slider configurable (5–50 pares), muestra nombre de producto, tienda, categoría, RMSE, MAE, ventas reales y forecast. Descarga en CSV.

### 6.4 Feedback de Negocio

![Feedback de Negocio](screenshots/feedback_view.png)

Formulario con validación: correo electrónico, selección en cascada categoría → producto → tienda, campo de texto libre para la observación, y un checkbox para **marcar el producto como problemático** directamente desde el mismo formulario. Al enviar, el comentario se inserta en `feedback` y, si el checkbox está activo, también en `flagged_products`. El caché de productos marcados se invalida automáticamente tras el submit.

### 6.5 Productos Problema

![Productos Problema](screenshots/problem_view.png)

Lista todos los registros de `flagged_products` con tienda, producto, categoría, motivo y fecha, ordenados del más reciente al más antiguo. Incluye contador total de productos marcados, botón de actualización manual del caché y descarga en CSV para el equipo de ML.

---

## 7. Recursos AWS Desplegados

### ECS Fargate — servicio corriendo

![ECS](screenshots/ECS.jpeg)

### CloudFormation - stacks en CREATE_COMPLETE

![CloudFormation](screenshots/stack.jpeg)

### RDS

![RDS](screenshots/RDS.jpeg)

### ECR

![ECR](screenshots/ECR.jpeg)

---

## 8. Consideraciones de Costo y Operación

### 8.1 Estimación mensual (POC activo)

| Servicio | Configuración | Costo est./mes (USD) |
|---|---|---|
| RDS PostgreSQL primaria | db.t3.micro, 20 GB gp3, us-east-1 | ~$15 |
| RDS Read Replica | db.t3.micro | ~$15 |
| ECS Fargate (Streamlit) | 0.25 vCPU, 0.5 GB RAM, 24/7 | ~$5 |
| Amazon S3 (Data Lake) | ~50 GB + requests | ~$3 |
| Glue + Athena | Uso eventual para re-entrenamiento | ~$1 |
| Secrets Manager | 1 secret | < $1 |
| SageMaker Studio - ETL | ml.m5.large, ~20 min (NB01 + NB02) | ~$0.04 por ejecución |
| SageMaker Studio - Training | ml.m5.large, ~30 min (NB03) | ~$0.06 por ejecución |
| **TOTAL estimado (infraestructura activa)** | | **~$40/mes** |
| **TOTAL estimado (POC inactivo)** | Solo S3 + Secrets Manager | **~$3/mes** |

> La instancia `ml.m5.large` ($0.115/hora en us-east-1) se usa tanto para ETL como para entrenamiento. El costo por ejecución completa del pipeline (NB01 + NB02 + NB03 ≈ 50 min) es aproximadamente **$0.10**. Marginal frente al costo fijo mensual de RDS y Fargate.

Apagar RDS y ECS cuando el POC no esté en demostración activa reduce el costo a **~$3/mes**. CloudFormation permite recrear toda la infraestructura en ~10 minutos.

### 8.2 Procedimiento de apagado al cierre

- **ECS:** reducir `desired count` a 0 en el servicio, o eliminar el CloudFormation stack.
- **RDS:** eliminar el stack `itam-1c-forecast-rds` (`DeletionPolicy: Delete` en el template).
- **ECR:** mantener la imagen; el costo de almacenamiento es mínimo (~$0.10/GB).
- **S3:** el bucket es permanente; eliminar solo si ya no se necesita el Data Lake.
- **SageMaker Studio:** apagar kernels y dominio entre sesiones de desarrollo.

---

## 9. Reproducibilidad - Comandos del Proyecto

### 9.1 Requisitos previos
- Python 3.11, [uv](https://github.com/astral-sh/uv), Docker, AWS CLI configurado
- Archivo `.env` con credenciales de RDS (ver `.env.example`)

### 9.2 Desarrollo local

```bash
make install      # Crea .venv e instala dependencias
make run          # Ejecuta Streamlit en http://localhost:8501
make run-test     # Corre pruebas unitarias con pytest
make format-black # Formatea código con black
make format-ruff  # Formatea código con ruff
```

### 9.3 Docker

```bash
make docker-build  # Construye imagen future-sales:latest
make docker-run    # Ejecuta contenedor local con health check
```

### 9.4 Despliegue en AWS

```bash
make auth           # Configura credenciales AWS
make create-ecr-repo  # Crea repo ECR y sube imagen
make deploy-fargate   # Build → push ECR → CloudFormation ECS
```

---

## 10. Limitaciones y Próximos Pasos

### 10.1 Limitaciones del MVP

**Datos hasta octubre 2015.** El modelo no captura tendencias post-2015. Para producción se necesitaría un pipeline de ingestión continua de datos nuevos.

**Un solo modelo global.** XGBoost entrena sobre todos los pares shop×item. Productos con comportamiento muy diferente como nuevos lanzamientos o ventas especiales de temporada podrían necesitar modelos especializados.

**Pronóstico a un solo mes.** El MVP predice únicamente el mes 34.

**Sin re-entrenamiento automático.** El pipeline se ejecuta manualmente desde SageMaker Studio.

### 10.2 Próximos pasos hacia producción

**Pipeline de ingestión continua**. Automatizar el flujo ETL → features → training → carga RDS usando SageMaker Pipelines, eliminando la necesidad de ejecutar los notebooks manualmente cada vez que lleguen datos nuevos.

**SageMaker Model Registry.** Versionamiento formal del modelo con aprobación antes de promover a producción.

**Modelos por segmento.** Agrupar productos por `general_category` y entrenar modelos especializados para categorías con alta estacionalidad.

**Monitoreo de drift.** CloudWatch métricas sobre el RMSE en producción; alerta si degrada más del 20% vs. el baseline.


---

## 11. Uso de Herramientas de IA en el Proyecto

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
