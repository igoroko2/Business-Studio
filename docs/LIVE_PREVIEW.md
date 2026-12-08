# Live Preview

Builder sends the current Blueprint to `POST /api/previews`. The API validates it,
starts the fixed `studio.preview_worker` Runtime process on an OS-assigned port, and
creates a fresh SQLite database in that preview's private working directory. Blueprint
content is treated as data by Runtime; it never becomes a process command or executable
Python code.

The preview process serves the built Runtime UI and the normal Runtime API. Requests to
`/api/runtime/**` require a random per-instance token. The token is placed in the URL
fragment, which the browser does not send in the HTTP request, and the Runtime UI sends
it in `X-Preview-Token`. A role selector sends `X-Preview-Role`, after which the normal
Runtime authorization rules apply.

## Configuration

Set these variables in the Business Studio process environment:

| Variable | Default | Purpose |
|---|---|---|
| `BUSINESS_STUDIO_PREVIEW_KEY` | disabled | API key with at least 32 characters for starting, listing, refreshing, and stopping previews |
| `BUSINESS_STUDIO_PREVIEW_BIND_HOST` | `127.0.0.1` | Interface used by preview workers |
| `BUSINESS_STUDIO_PREVIEW_PUBLIC_HOST` | same as bind host | Host name or IP included in the returned preview URL; do not include a scheme or path |
| `BUSINESS_STUDIO_PREVIEW_PORT` | dynamically assigned | Fixed worker port; only one preview can run when configured |
| `BUSINESS_STUDIO_PREVIEW_PUBLIC_URL` | host and worker port | Stable external HTTP(S) origin used for preview links, for example a Tailscale Serve URL |
| `BUSINESS_STUDIO_PREVIEW_ROOT` | system temp directory | Parent directory for isolated preview files |
| `BUSINESS_STUDIO_RUNTIME_UI_DIR` | `frontend/apps/runtime-ui/dist` | Directory containing the built Runtime UI `index.html` |

Build the frontends with `npm run build` before starting a preview. The default bind
address is loopback. To use a Pi over Tailscale, bind to the Pi's Tailscale interface
address and set the public host to the address reachable from the Builder. Keep preview
ports on a private network and configure the host firewall accordingly.

For a fixed reverse-proxy route, set `BUSINESS_STUDIO_PREVIEW_BIND_HOST` to `127.0.0.1`,
set `BUSINESS_STUDIO_PREVIEW_PORT` to the local worker port, and set
`BUSINESS_STUDIO_PREVIEW_PUBLIC_URL` to the HTTPS origin that proxies to that port. This
mode permits one active preview at a time. The Raspberry Pi test package uses port 8790
for the worker and Tailscale Serve port 8445 for the public URL.

## Lifecycle and limits

- Up to five previews can run at once; each starts with an empty database.
- Refreshing validates the new Blueprint, stops the old process, and creates a fresh
  process and database. Test data from the old preview is discarded.
- Stop terminates the worker and removes only its generated preview directory.
- The manager stops previews after 30 minutes without requests and closes all workers
  during normal Business Studio shutdown.
- The worker receives only preview configuration and a reduced environment. It does not
  receive the Studio preview API key, production database credentials, or integration
  providers.
- The isolated preview database uses SQLite for lightweight local startup. Production
  deployments use PostgreSQL 16, so validate database-specific behavior before release.

Preview workers currently run as child processes under the same operating-system account
as Business Studio. The fixed Runtime worker does not execute user code, and its database
and environment are isolated, but this is not an OS container boundary. Do not expose
preview ports to the public Internet; production container hardening remains a deployment
concern.
