# Deploying KicTarce with Dokploy

KicTarce can be deployed as a **Docker Compose** service in Dokploy using the
root-level [`docker-compose.dokploy.yml`](../docker-compose.dokploy.yml). That
stack builds the image from the repository, runs as a non-root user, mounts
KiCad projects read-only, publishes a configurable host port (default
`0.0.0.0:8091`, for direct/Tailscale access) and exposes container port `8000`
on `dokploy-network` for Traefik/Dokploy domain routing.

## 1. Prepare the KiCad projects directory on the server (optional)

This step is optional if you plan to load projects later from the viewer UI
(**Add project**). Otherwise put the projects (or a parent directory containing
multiple projects) somewhere on the Dokploy host, for example
`/srv/kictarce-projects`.

```bash
sudo mkdir -p /srv/kictarce-projects
# copy/clone/rsync your KiCad projects here, e.g.:
# sudo git clone <your-projects-repo> /srv/kictarce-projects
```

The container runs as UID/GID `10001`, so the mounted files must be readable by
that user. Directories need execute permission and files need read permission:

```bash
sudo chmod -R a+rX /srv/kictarce-projects
```

If your files use restrictive permissions, either use ACLs or choose a shared
group/ownership:

```bash
# Option 1: ACL (if available)
sudo setfacl -R -m u:10001:rX /srv/kictarce-projects

# Option 2: ownership (only if appropriate for your server)
sudo chown -R 10001:10001 /srv/kictarce-projects
```

`VIEWER_PROJECTS_DIR` can point to one project or to a parent directory; the
scanner recursively finds directories containing `.kicad_pro` or `.kicad_sch`
(up to 6 levels deep).

Projects can also be added later from the viewer UI using **Add project**
(Git clone or ZIP upload). Those projects are stored in the internal folder
`/data/projects`, backed by the persistent `kictarce-data` Docker volume. The
image includes `git` for Git imports.

## 2. Add the project in Dokploy

1. In Dokploy, create a project (for example **KicTarce**).
2. Add a new **Compose** service (Docker Compose deployment) connected to the
   Git repository:
   - Repository: `kapacheuski/kictarce`
   - Branch: `dev` (or `main` once `dev` has been merged to `main`)
   - Compose path: `docker-compose.dokploy.yml`
   - Compose / build type: Docker Compose
3. In the **Environment** tab add:

   ```env
   VIEWER_WATCH=1
   KICTARCE_AUTH=on
   # Optional published host port for direct/Tailscale access (default 0.0.0.0:8091)
   KICTARCE_PORT=8091
   KICTARCE_ADMIN_USERNAME=admin
   KICTARCE_ADMIN_PASSWORD=change-me-to-a-strong-password
   ```

   `KICTARCE_ADMIN_PASSWORD` bootstraps the first administrator in
   `/data/auth.db` (persisted in the `kictarce-data` volume). Change the
   password from the account menu after first login. You can alternatively set
   `KICTARCE_ADMIN_PASSWORD_HASH` (generate with
   `python -m app.auth_cli hash-password`). Authentication is on unless
   `KICTARCE_AUTH=off` is set explicitly; with auth on and no users yet the web
   UI shows a first-time setup form to create the first administrator (or set
   `KICTARCE_ADMIN_PASSWORD` to bootstrap it automatically). With
   `KICTARCE_AUTH=off`, admin and mutating
   requests are refused for everything except direct loopback requests, so the
   GitHub dialog and imports do not work behind Traefik — keep auth on.
   `KICTARCE_TRUSTED_PROXIES` (default loopback + private ranges, which covers
   Traefik on `dokploy-network`) decides whose `X-Forwarded-For` is used for
   login throttling.
   `VIEWER_PROJECTS_DIR` is optional. If you already have KiCad projects on
   the server, add `VIEWER_PROJECTS_DIR=/srv/kictarce-projects`; if you leave
   it unset the stack still starts (the read-only host mount defaults to
   `/srv/kictarce-projects`) and you can load projects later from the viewer
   UI using **Add project** (Git clone or ZIP upload). `VIEWER_WATCH=0`
   disables live file watching if you do not want it.

   Optional **GitHub auto-sync** for projects imported from Git. Credentials
   are normally configured in the viewer **GitHub** dialog after login; the
   environment variables below are optional alternatives to the dialog:

   ```env
   # seconds between checks; 0 disables background polling (manual sync still works)
   KICTARCE_GITHUB_POLL_INTERVAL=60
   # Optional alternative to the dialog: personal access token
   # KICTARCE_GITHUB_TOKEN=github_pat_...
   # Optional alternative to the dialog: GitHub App
   # (Repository contents: Read-only, Metadata: Read-only)
   # KICTARCE_GITHUB_APP_ID=123456
   # KICTARCE_GITHUB_APP_INSTALLATION_ID=789012
   # Put the downloaded .pem in the persistent /data volume (e.g. /data/github-app.pem)
   # KICTARCE_GITHUB_APP_PRIVATE_KEY_PATH=/data/github-app.pem
   ```

   After deploy, open **GitHub** in the viewer top bar to see tracked repos,
   test the connection, or paste a token. GitHub App credentials can also be
   entered directly in that dialog: enter the numeric App ID (installation ID
   optional) and upload the downloaded `.pem` file from your computer via
   **Choose .pem** → **Save App** (no shell copy needed). KicTarce validates the
   key and stores it atomically at `/data/github-app.pem` with mode `0600` in
   the private `kictarce-data` volume; it is never returned by the API or
   written to `.git/config`. To place the `.pem` manually on the server instead:

   ```bash
   sudo docker cp /path/to/private-key.pem \
     kictrace-server-ssrrqt-kictarce-1:/data/github-app.pem
   sudo docker exec -u root kictrace-server-ssrrqt-kictarce-1 \
     sh -c 'chown 10001:10001 /data/github-app.pem && chmod 600 /data/github-app.pem'
   ```

   Then set `KICTARCE_GITHUB_APP_ID` and
   `KICTARCE_GITHUB_APP_PRIVATE_KEY_PATH=/data/github-app.pem` (and optionally
   `KICTARCE_GITHUB_APP_INSTALLATION_ID`) before redeploying, or simply enter
   the App ID in the GitHub dialog and click **Save App** without selecting a
   file. Use the **Available repositories** section in that dialog to list
   repos accessible to the App/token and add one with a single click. Pushed
   commits are pulled into the internal projects folder and open viewers
   refresh automatically.

4. Click **Deploy** (or **Rebuild** if the repository is already connected).
   Dokploy will build the bundled frontend, build the runtime image, and start
   the `kictarce` service.

## 3. Access the viewer

The stack publishes host port `KICTARCE_PORT` (default `8091`, on
`KICTARCE_BIND`, default `0.0.0.0`) and also exposes container port `8000` on
`dokploy-network` for a Dokploy domain/Traefik route. You can use either:

- direct access: `http://SERVER_IP:8091/` or `http://<tailscale-hostname>:8091/`
  (set `KICTARCE_BIND=127.0.0.1` in the Environment tab to disable direct
  network access and keep only the Traefik domain), or
- a Dokploy domain as below (recommended for HTTPS / public access).

### Route a Dokploy domain to the container

In the Dokploy **Domains** tab for the Compose service:

1. Click **Add Domain**.
2. Enter your hostname, for example `kictarce.example.com`.
3. Set:
   - Service Name: `kictarce`
   - Container Port: `8000`
   - Path: `/`
4. Enable HTTPS / Let's Encrypt (or your DNS/Cloudflare setup).
5. Save and redeploy if Dokploy asks to apply the new routing.

> **Security note:** application login is implemented (SQLite users/sessions,
> scrypt password hashes, HttpOnly cookies, admin/viewer roles). Keep a strong
> admin password, use HTTPS when exposed outside a private network, and keep
> Tailscale/VPN or Cloudflare Access in front for defense in depth. Sessions
> live in `/data/auth.db`; `KICTARCE_COOKIE_SECURE` defaults to auto-detection
> from HTTPS / `X-Forwarded-Proto`.
>
> User management CLI inside the container:
> ```bash
> docker compose exec kictarce python -m app.auth_cli list-users
> docker compose exec kictarce python -m app.auth_cli set-password admin
> docker compose exec kictarce python -m app.auth_cli add-user alice --role viewer
> ```


## 4. Verify deployment

- Dokploy service status should show **running/healthy**.
- Open your configured domain.

```bash
curl -f https://kictarce.example.com/api/health
```

Expected response contains `"status":"ok"`.

## 5. Updating KicTarce

- Configure the GitHub webhook / **Auto Deploy** in Dokploy if you want pushes
  to trigger a rebuild and redeploy.
- Otherwise click **Deploy / Rebuild** in Dokploy after pulling changes.
- Rebuilding the KicTarce image is only needed when KicTarce code changes.
  Changes to KiCad project files in `/srv/kictarce-projects` are picked up live
  through the read-only bind mount (when `VIEWER_WATCH=1`).

## Troubleshooting

- **No projects found:** add projects from the viewer UI (**Add project**), or
  if you use a host projects directory check `VIEWER_PROJECTS_DIR` is an
  absolute path on the Dokploy host and that files are readable by UID `10001`:
  ```bash
  sudo -u '#10001' ls /srv/kictarce-projects
  ```
- **Container healthy / no requests in logs:** the host can reach the app
  internally (healthcheck), but browser traffic is not reaching this container.
  - Direct/Tailscale access `http://host:8091/`: verify the compose stack has
    `ports: - "${KICTARCE_BIND:-0.0.0.0}:${KICTARCE_PORT:-8091}:8000"` and that
    `KICTARCE_BIND` is not set to `127.0.0.1` when connecting remotely.
  - Domain access (no requests in container logs): the container is not
    reachable by Traefik. The stack attaches `kictarce` to the external
    `dokploy-network` and sets `traefik.docker.network=dokploy-network`. Make
    sure the Dokploy domain routes to service `kictarce` on port `8000`, then
    redeploy the Compose stack so the network/labels are applied. Check
    Dokploy's Traefik logs for 404/504 errors.
- **Authentication / first deploy:** if authentication is on (the default)
  without any users, the web UI shows a first-time setup form to create the
  first administrator. Set `KICTARCE_ADMIN_USERNAME` and
  `KICTARCE_ADMIN_PASSWORD` to bootstrap one automatically, or create users via
  `docker compose exec kictarce python -m app.auth_cli add-user ... --role admin`.
- **Container unhealthy:** inspect Dokploy deployment logs. The healthcheck
  calls `http://127.0.0.1:8000/api/health` inside the container.
- **HTML loads but API/SSE fails:** make sure the Dokploy domain routes to
  service `kictarce`, port `8000`. Traefik normally streams SSE; if you put
  another reverse proxy in front, disable response buffering for `/api/events`
  and use long read timeouts.
- **Out of memory on large boards:** increase the memory limit for the service
  in Dokploy; scene parsing is cached in memory per project.
