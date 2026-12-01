# Migrações Flask-Migrate / Alembic

Este projeto utiliza `Flask-Migrate` (Alembic) configurado em `app/extensions.py` e inicializado em `app/__init__.py`.

Para inicializar e aplicar migrações em produção (SQLite local ou PostgreSQL gerido):

```bash
export FLASK_APP=run.py
flask db init
flask db migrate -m "Esquema inicial Hustlers Angola"
flask db upgrade
```
