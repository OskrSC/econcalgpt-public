"""Run the real Streamlit AppTest on a local or exported public entrypoint."""
import argparse
import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

MODULES = (
    "Inicio", "Dashboard macroeconómico", "Laboratorio de escenarios",
    "Inteligencia de noticias", "Monitor de mercado", "Centro de operaciones (demo)",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    entry = args.root.resolve() / "cloud/app.py"
    if not entry.is_file():
        raise SystemExit("Public entrypoint not found")
    app = AppTest.from_file(str(entry)).run(timeout=30)
    checked = []

    def check(name: str) -> None:
        if app.exception or app.error or not app.main.warning:
            raise SystemExit(f"Smoke test failed: {name}")
        checked.append(name)

    for module in MODULES:
        app.sidebar.radio[0].set_value(module).run(timeout=30)
        check(module)
        if module == "Dashboard macroeconómico":
            for view in ("Calendario", "Sorpresas", "Impacto", "Fuentes oficiales", "Proveedores"):
                app.sidebar.radio[1].set_value(view).run(timeout=30)
                check(f"Macro / {view}")
        elif module == "Inteligencia de noticias":
            for view in ("Noticias", "Grupos", "Descubrimiento"):
                app.sidebar.radio[1].set_value(view).run(timeout=30)
                check(f"Noticias / {view}")
        elif module == "Laboratorio de escenarios":
            app.multiselect[0].set_value(["US_CPI_MOM", "US_NFP"]).run(timeout=30)
            check("Escenarios / multiindicador")
        elif module == "Monitor de mercado":
            app.sidebar.multiselect[0].set_value(["EURUSD"]).run(timeout=30)
            check("Mercado / EURUSD")
        elif module == "Centro de operaciones (demo)":
            for view in ("Workers", "Notificaciones", "Bases de datos", "Proveedores", "Configuración"):
                app.sidebar.radio[1].set_value(view).run(timeout=30)
                check(f"Operaciones / {view}")
    print(json.dumps({"status": "passed", "checked": checked, "count": len(checked)}))


if __name__ == "__main__":
    main()
