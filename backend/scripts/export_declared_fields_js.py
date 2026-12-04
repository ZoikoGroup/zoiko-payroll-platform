"""Write frontend/src/modules/payroll/Payroll_Employees/registryFields.generated.js from declared_profiles (single source)."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
TARGET = ROOT / "frontend/src/modules/payroll/Payroll_Employees/registryFields.generated.js"

if __name__ == "__main__":
    from app.modules.payroll.declared_profiles import render_frontend_specs

    TARGET.write_text(render_frontend_specs(), encoding="utf-8", newline="\n")
    print("wrote", TARGET)
