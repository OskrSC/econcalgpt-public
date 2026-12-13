# EconCalGPT | MacroMarket Intelligence Suite

Demostración pública de un proyecto de ciencia de datos y economía. Los datos son sintéticos, no cifras ni precios actuales. Las reglas de impacto son hipótesis no calibradas.

## Funcionalidades
Calendario conciliado, sorpresas económicas, impacto condicional, laboratorio multiindicador (hasta cinco), inteligencia de noticias con filtros y clusters, cotizaciones y calidad de proveedores.

## Ejecutar
Python 3.12:

```shell
python -m pip install -r cloud/requirements.txt
python -m streamlit run cloud/app.py
```

En Streamlit Community Cloud: seleccionar `cloud/app.py`, Python 3.12, sin secretos. El repositorio exportado no incluye la aplicación administrativa, las bases operativas, los workers, Telegram ni el historial Git original. Algunos módulos compartidos contienen adaptadores y funciones de persistencia, pero la interfaz no los invoca para acceder a sistemas externos.

No es asesoría financiera, ni una plataforma de trading en vivo.

## Integración analítica 23.1
Las vistas públicas recuperan los controles y exportaciones de las interfaces originales. La administración, configuración local y credenciales siguen excluidas.

## Navegación modular
Inicio y cinco módulos: Dashboard macroeconómico, Laboratorio de escenarios, Inteligencia de noticias, Monitor de mercado y Centro de operaciones (demo). El último utiliza un reporte fijo de simulación, no inspecciona la instalación local ni habilita acciones administrativas.
