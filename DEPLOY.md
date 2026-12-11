# Run and deploy the replay engine

## Verify the three services on your machine

Start Docker Desktop in Linux container mode. Run these commands from the repository in Windows PowerShell.

```powershell
docker compose up --build --wait
docker compose ps
docker compose exec -T api python -m pytest -q
py -3.12 .github/scripts/smoke.py
```

PostgreSQL keeps its data in the `replay_data` volume. Once PostgreSQL accepts connections, the API initializes the tables and seeds the two DEMO revisions. Its `/health` endpoint verifies database access. Compose starts `python -m replay.worker` as a separate process after the API is healthy. Only the API calls setup.

The smoke check makes real HTTP requests. Expect revision 1, ₹99 and zero alerts at 18:30 IST, followed by revision 2, ₹101 and one alert at 18:45 IST. It also checks the revision history at each cutoff, submits a job and waits for its result to match the direct response. Use `docker compose logs api worker` to investigate a failure. To stop the services and retain the database, run `docker compose down`.

GitHub Actions performs these steps on an Ubuntu runner on each push and pull request. A second smoke check restarts the API in public read-only mode, verifies both replays and expects HTTP 403 for revision and job submissions. The run and its logs appear under **Actions → Replay CI**.

## Publish to an existing container host

The web process needs an existing PostgreSQL database, a container host, and an HTTPS route to that host. Store a private `REPLAY_DATABASE_URL` in the host's secret settings. The database account needs permission to create tables and indexes in the application schema and to read and write the application rows. Configure the public service with `REPLAY_READ_ONLY=1`. Visitors can replay and inspect the seeded history, while both POST endpoints reject writes. The worker can share the same database URL.

For a Linux Docker host with an existing HTTPS reverse proxy, put the following settings into a private `/etc/replay/demo.env` file readable by the deploying account. Substitute the connection details from your database, including the provider's TLS settings, for the example value.

```dotenv
REPLAY_DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/DATABASE?sslmode=require
REPLAY_READ_ONLY=1
PORT=8000
```

Build the release checkout on that host and start the worker when the API responds to its health check.

```sh
docker build -t historical-alert-replay:demo .
docker run -d --name replay-api --restart unless-stopped --env-file /etc/replay/demo.env \
  -p 127.0.0.1:8000:8000 historical-alert-replay:demo
curl --fail --silent --show-error --retry 20 --retry-all-errors --retry-delay 2 http://127.0.0.1:8000/health
docker run -d --name replay-worker --restart unless-stopped --env-file /etc/replay/demo.env \
  historical-alert-replay:demo python -m replay.worker
```

Point the existing HTTPS reverse proxy at `127.0.0.1:8000`. On a managed container host, use the image's default command for the web service and `python -m replay.worker` for the background service. Start the web service first. It listens on the platform's `PORT` value or port 8000 by default.

After the host assigns its HTTPS URL, verify the deployed release from the project directory. Replace the example hostname with that URL.

```powershell
py -3.12 .github/scripts/smoke.py --base-url https://your-replay-host.example --read-only
```

Expect both DEMO rows and `Read-only mode: revision and job submissions returned HTTP 403`. The local, writable Compose run above checks the background job end to end.
