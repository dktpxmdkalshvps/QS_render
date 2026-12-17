"""Restrict every writer to an explicitly named disposable PostgreSQL instance."""
def guard(engine):
    u=engine.url
    if (u.get_backend_name()!="postgresql" or u.host!="127.0.0.1" or u.port!=5432
        or u.database!="qs_ci_source" or u.username!="qs_ci" or u.query):
        raise ValueError("Only disposable CI PostgreSQL is permitted")

