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