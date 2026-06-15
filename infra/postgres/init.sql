-- PostgreSQL initialization — runs ONCE, only when the data directory is first
-- created (the official image skips it if a volume already exists).
--
-- The entrypoint has ALREADY created the primary role and database from
-- POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB before this script runs, and
-- that role already owns that database with full privileges. So this script must
-- NOT re-create them (a duplicate CREATE DATABASE aborts init under
-- ON_ERROR_STOP and leaves the container unhealthy on first boot).
--
-- Its only job is to provision the OPTIONAL test database used by the pytest
-- suite. Every statement is guarded so a re-run or a pre-existing object is a
-- no-op and never aborts initialization.

SELECT 'CREATE DATABASE thrift_store_test OWNER ' || quote_ident(current_user)
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'thrift_store_test')
\gexec

GRANT ALL PRIVILEGES ON DATABASE thrift_store_test TO current_user;

\connect thrift_store_test
GRANT ALL ON SCHEMA public TO current_user;
