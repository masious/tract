#!/bin/sh
# Runs once, on first start of an empty data volume, as the cluster superuser.
#
# Creates the two roles the system uses and the dev and test databases:
#   owner role  owns both databases; runs migrations and the seed.
#   app role    used by the API. Not superuser, no BYPASSRLS, owns nothing,
#               so Row-Level Security always applies to it.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v owner="$OWNER_DB_USER" -v owner_password="$OWNER_DB_PASSWORD" \
  -v app="$APP_DB_USER" -v app_password="$APP_DB_PASSWORD" \
  -v db="$DB_NAME" -v test_db="$TEST_DB_NAME" <<'SQL'
CREATE ROLE :"owner" LOGIN PASSWORD :'owner_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE :"app" LOGIN PASSWORD :'app_password'
  NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;

CREATE DATABASE :"db" OWNER :"owner";
CREATE DATABASE :"test_db" OWNER :"owner";

REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
REVOKE ALL ON DATABASE :"test_db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO :"app";
GRANT CONNECT ON DATABASE :"test_db" TO :"app";
SQL
