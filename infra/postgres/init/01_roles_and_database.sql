-- Full Book: roles and database. Run once by the Postgres image on first start,
-- as the superuser. Local demo passwords only.
--
--   fullbook_owner  owns every table. Used only by the migration job, which
--                   creates the tables, and by the demo reset job. The app is
--                   never given this role's connection.
--   fullbook_app    the role the app connects as. It can add audit rows and read
--                   them. It cannot change or remove them.
--
-- No table is created here. The one copy of the schema is
-- backend/fullbook/stores/sql/schema.sql, and the migration job runs it
-- (python -m fullbook.stores.migrate, the `migrate` service in compose.yaml).

SELECT 'CREATE ROLE fullbook_owner LOGIN PASSWORD ''fullbook_owner'''
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'fullbook_owner') \gexec

SELECT 'CREATE ROLE fullbook_app LOGIN PASSWORD ''fullbook_app'''
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'fullbook_app') \gexec

SELECT 'CREATE DATABASE fullbook OWNER fullbook_owner'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'fullbook') \gexec

ALTER DATABASE fullbook OWNER TO fullbook_owner;
REVOKE ALL ON DATABASE fullbook FROM PUBLIC;
GRANT CONNECT ON DATABASE fullbook TO fullbook_app;

\connect fullbook

ALTER SCHEMA public OWNER TO fullbook_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO fullbook_app;
