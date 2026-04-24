# examen_parcial_arquitectura_datos

![alt text](image.png)

# ITAM Maestría en Ciencia de Datos — Métodos de Gran Escala

## Autores

- **Blanca Azucena Orduña López**

**Repositorio:** https://github.com/azu-ord/examen_parcial_arquitectura_datos



## Descripción del Proyecto

Este repositorio implementa un **pipeline completo de Machine Learning** para predecir ventas en retail usando técnicas de preparación de datos, entrenamiento de modelos y inferencia en batch.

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

---

## Estructura del Repositorio

```
.
├── README.md   