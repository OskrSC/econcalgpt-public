# EconCalGPT | MacroMarket Intelligence Suite

Demostración pública de un proyecto de ciencia de datos y economía. Los datos son sintéticos, no cifras ni precios actuales. Las reglas de impacto son hipótesis no calibradas.

## Funcionalidades
Calendario conciliado, sorpresas económicas, impacto condicional, laboratorio CPI, inteligencia de noticias, cotizaciones y calidad de proveedores.

## Ejecutar
Python 3.12:

```shell
python -m pip install -r cloud/requirements.txt
python -m streamlit run cloud/app.py
```

En Streamlit Community Cloud: seleccionar `cloud/app.py`, Python 3.12, sin secretos. El repositorio exportado no incluye la aplicación administrativa, las bases operativas, los workers, Telegram ni el historial Git original. Algunos módulos compartidos contienen adaptadores y funciones de persistencia, pero la interfaz no los invoca para acceder a sistemas externos.

No es asesoría financiera, ni una plataforma de trading en vivo.
