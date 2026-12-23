# `.lunova.yml` reference

Lives at the repo root. Read by the shared workflow with `yq`. Unknown keys are ignored.

| key | required | meaning |
|---|---|---|
| `site` | yes | Unique site id: lowercase letters/digits/hyphens, 2-41 chars, starts with a letter. Reserved: default, caddy, registry, lunova, admin, root, deploy, ops. A site is bound to the first repo AND branch that registers it. |
| `type` | yes | `static`, `spa`, `node`, `python`, `go`, `laravel`, `docker`, `service` |
| `domains` | yes (not for `service`) | List of hostnames. Each needs a DNS A record to the server IP before TLS can be issued. A domain can belong to one site only. |
| `root` | static/spa | Folder to serve inside the release (e.g. `dist`). Default: release root. |
| `start` | node/python (go: optional) | Command that listens on `127.0.0.1:$PORT`. For `go` it defaults to `./main`, the binary CI builds. No `'`, `%` or newlines. Example: `node server.js`, `.venv/bin/gunicorn app:app -b 127.0.0.1:$PORT`. |
| `php` / `node` | no | `php` (laravel): runtime and CI build version, `"8.3"` (default), `"8.4"` or `"8.5"`; changing it on a registered site moves it to that PHP-FPM pool on the next deploy. `node`: version for the CI build (setup-node). |
| `go` | no | `go` sites: Go version for the CI build (`"1.23"`); default is the `go` line of `go.mod`. The binary is built in CI (`CGO_ENABLED=0 go build -o main .`, linux/amd64) and uploaded with the project's `public/`, `resources/` and `storage/`. See stacks.md. |
| `build` | no | Commands CI runs before upload. If omitted: laravel = `composer install --no-dev ...`; node/spa/static = `npm ci` + `npm run build --if-present` when `package.json` exists. |
| `hooks` | no | Commands run **on the server inside the new release before it goes live**. A failure aborts the release and the live site is unchanged. Omit for per-type defaults, `[]` for none. Defaults: laravel = migrate, config/route/view/event cache, storage:link; node = `npm ci --omit=dev`; python = venv + pip install. |
| `health_path` | no | Path that must return 2xx/3xx after switching. Default `/`. Failing = automatic rollback. |
| `exclude` | no | Extra rsync excludes. Always excluded: `.git`, `.github`, `.env`, `.env.*`, `.lunova.yml`, `node_modules` (unless `include_node_modules`). |
| `include_node_modules` | no | Upload `node_modules` built in CI instead of installing on the server. |
| `database` | no | `mysql` (MariaDB), `postgres` (installed on first use) or `sqlite`. The server creates the database and user and **generates the password**, then injects `DB_*` into the app environment. Sealed env values for `DB_*` are refused; developers never see or choose the password. Idempotent: credentials are kept on every deploy. |
| `packages` | no | Extra apt packages the project needs (e.g. `ffmpeg`). PHP extensions (from `composer.lock`) and the database engine/driver are installed automatically, so most projects list nothing. System, security, container and web-server packages are refused. |
| `queue` | no | Laravel only. `true` = a queue worker (`queue:work`) runs as a service for the site and is restarted on each release. Use with `QUEUE_CONNECTION=database`. |
| `scheduler` | no | Laravel only. `true` = `php artisan schedule:run` runs every minute (systemd timer). |
| `container_port` / `dockerfile` / `context` | docker | `container_port` (required): port the app listens on inside the container. `dockerfile` (default `Dockerfile`) and `context` (default `.`) select what CI builds. `env`, `volumes`, `memory_mb` work as for `service`. `database:` is refused. See stacks.md. |
| `image` | service | Exact `<name>:<tag>` (never `latest`). Must be on the server's allow-list (`/etc/lunova/containers.json`), otherwise the deploy is refused. |
| `container_port` / `host_port` | service | Port inside the container / port on the server. The container is published on `127.0.0.1:<host_port>` ONLY, so only things on the server (the hub) reach it. `host_port` is picked automatically when omitted. |
| `env` | service | Fixed non-secret environment, `KEY: value`. Secrets go in `.lunova/env.sealed` like any site. |
| `volumes` | service | Named data volumes, `name:/path/in/container` (at most 4). Kept across releases, rollbacks and `unregister`. Host paths can never be mounted. |
| `public` | service | Optional `host`, `user` (default `lunova`), `paths` (default: the Signal linking paths). Publishes ONLY allow-listed admin paths of the container (`/v1/qrcodelink`, `/v1/register`, `/v1/accounts`, `/v1/about`, `/v1/health`) on that HTTPS name behind basic auth, so the account can be set up from a browser. Message traffic (send/receive/groups) is never public. The password is the sealed env value `LUNOVA_PUBLIC_PASSWORD` (16+ characters, never in git, never passed to the container). Needs a DNS A record to the server. |
| `memory_mb` | service | Memory limit (default 512, capped by ops). |
| `tenancy` | no | Laravel multi-tenancy: `root_domain`, `platform_host`, `wildcard` (bool), `tls_cert` (origin certificate name). Serves the platform host and `*.<root_domain>` from one app root with the origin certificate in `/etc/caddy/certs`. A wildcard is accepted only with `wildcard: true` and `tls_cert`; the only wildcard allowed is `*.<root_domain>`. Installed by workflow mode `tenancy-setup`. See `tenancy.md`. |
| `seeders` | no | Laravel. Class names `reset-db` may run (`[]` = `migrate:fresh` only). Without the key, `reset-db` is refused. |
| `tasks` | no | Laravel. `name: "namespaced:artisan-command args"`; the only commands `run` / `bootstrap-admin` may execute (`bootstrap-admin` uses the task named `super_admin`). Placeholders: `{email}`, `{name}` only. Never a shell. |
| `http_only` | no | Serve over plain HTTP (no certificate). Testing only. |

## Server paths (for reference, not editable)
`/srv/sites/<site>/releases/<id>` (immutable) · `current` (symlink) · `shared/.env` (built on the server, see below) · `shared/storage` (Laravel storage, persists across releases).

## Environment variables (no GitHub secrets)
The server builds the app's `.env` itself, in this order of precedence:
1. **Database credentials** (`DB_*`), generated and injected by the server. Always win.
2. **Sealed values** the developer provided, committed as `.lunova/env.sealed` (encrypted with the server's public key by `scripts/lunova-seal`; only the server can read it, so it is safe in git). Applying it is a merge: only the listed keys change, the rest are kept. A given file is applied once (by hash).
3. **Server defaults** for Laravel: `APP_ENV=production`, `APP_DEBUG=false`, `APP_URL=https://<first domain>`, a generated `APP_KEY`.
4. **`.env.example`** from the repo, for every key not set above.
`shared/.env` is mode 600. Node/Python services receive it via systemd `EnvironmentFile` plus `PORT` and `HOST`.
To change a value later: seal a patch containing just that key and push. To see what is set (names only, never values) run the workflow in `status` mode.
