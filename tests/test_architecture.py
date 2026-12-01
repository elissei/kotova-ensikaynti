"""Komponentti käyttää CRM:ää vain rajapinnan kautta."""
import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
COMPONENT = ["web.py", "adapter.py", "search.py", "domain.py"]
CRM_ONLY = {"crm_db", "crm_seed", "crm_api", "sqlite3"}


def test_component_does_not_import_crm_internals():
    for name in COMPONENT:
        tree = ast.parse((APP / name).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[-1])
                imported |= {a.name for a in node.names}
            elif isinstance(node, ast.Import):
                imported |= {a.name.split(".")[-1] for a in node.names}
        assert not imported & CRM_ONLY, f"{name} tuo {imported & CRM_ONLY}"
