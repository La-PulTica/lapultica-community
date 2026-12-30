from app.api.app import create_app

app = create_app(enabled_plugins=["excel_importer"])
