# EconCalGPT — MacroMarket Intelligence Suite

**Macroeconomic Intelligence · Financial Analytics · Data Science**

EconCalGPT es una plataforma modular de inteligencia económica y financiera desarrollada en Python, orientada al análisis de indicadores macroeconómicos, conciliación de datos de múltiples proveedores, evaluación de sorpresas económicas, análisis condicional del impacto sobre activos financieros e inteligencia de noticias.

## Funcionalidades principales

- Calendario económico multiproveedor.
- Catálogo de 100 indicadores económicos y 107 activos financieros.
- Motor de sorpresas económicas con evidencia temporal explícita.
- Sistema de 303 reglas de impacto financiero condicional.
- Laboratorio de escenarios macroeconómicos.
- Clasificación, agrupación y evaluación de relevancia de noticias.
- Análisis de cotizaciones y reacciones de mercado.
- Evaluación de calidad y latencia de proveedores.
- Arquitectura local de persistencia, notificaciones y automatización.

## Arquitectura tecnológica

Python, Streamlit, SQLAlchemy, SQLite, Pydantic, HTTPX, Alembic y Pytest.

El proyecto aplica principios de arquitectura modular, separación de responsabilidades, persistencia transaccional, validación temporal, idempotencia y pruebas automatizadas.

## Demostración pública

La aplicación pública utiliza exclusivamente datos sintéticos reproducibles. No requiere credenciales ni realiza operaciones financieras, consultas a proveedores reales o envíos de notificaciones.

El aplicativo constituye una demostración de capacidades en economía aplicada, ciencia de datos, ingeniería de software y análisis cuantitativo de mercados financieros.

**Estado:** Release Candidate del MVP.

## Ejecutar
Python 3.12:

```shell
python -m pip install -r cloud/requirements.txt
python -m streamlit run cloud/app.py
```

En Streamlit Community Cloud: seleccionar `cloud/app.py`, Python 3.12, sin secretos. El repositorio exportado no incluye la aplicación administrativa, las bases operativas, los workers, Telegram ni el historial Git original. Algunos módulos compartidos contienen adaptadores y funciones de persistencia, pero la interfaz no los invoca para acceder a sistemas externos.

No es asesoría financiera, ni una plataforma de trading en vivo.
