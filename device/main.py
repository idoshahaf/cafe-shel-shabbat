import indicator

try:
    import app
    app.run()
except Exception:
    indicator.failed()
    raise
