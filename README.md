# FairToy

Flag a supplier or factory for child labor and see every toy it reaches, part by part. Each finisher sees only its own data.

## Run

You need Docker with the compose plugin. Nothing else.

```sh
docker compose up --build
```

This starts PostgreSQL, creates the tables, loads the data in `toy_data/`, then serves the API and the web app. When the log shows the `web` container started, open:

**http://localhost:8080**

Pick a finisher and press Continue. There is no password, but a token is issued everytime. The API's own documentation is at http://localhost:8080/api/v1/docs.

## Stop

```sh
docker compose down        # stop; the data is kept
docker compose down -v     # stop and delete the data; the next start loads it again
```

## If a port is taken

The app uses port 8080 and the database port 5432 on your machine. To use others:

```sh
WEB_PORT=8081 DB_PORT=5433 docker compose up --build
```

## More

- Running the tests and working on the code: [docs/development.md](docs/development.md)
- What the system does and why: [docs/spec.md](docs/spec.md)
- All documents: [docs/index.md](docs/index.md)
