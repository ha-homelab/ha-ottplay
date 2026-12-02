# Player workload for Home Assistant

The integration frames a player it does not ship; see `docs/configuration.md`
for why that separation is deliberate. This directory holds the two supported
ways to run the player yourself:

| File | Use when |
| --- | --- |
| `ottplay-player.yaml` | Home Assistant runs in Kubernetes. Applies a Deployment, Service and Ingress. |
| `docker-compose.yaml` | Home Assistant runs in Docker on a single host. Adds a second container. |

Both run the same image. Pick one; they are not meant to run together.

## What must match your installation

| Field | Why it matters |
| --- | --- |
| image reference | Must be a build that serves `/embed/<instance>/`. A release without that route answers 404 and the panel stays blank even though `/health` is green. |
| `--embed-ancestor` | One exact origin per value, at most eight. Must equal the origin the browser used to open Home Assistant. Copy the line the panel prints rather than guessing. |
| node selector / host port | The image is single-architecture and the player must be reachable from the browser that opens the panel. |

The image sets its own entrypoint, so `args`/`command` must name the binary
(`./ottplay-server`) explicitly. Setting `args` alone replaces the command.

## Verify

```sh
# Kubernetes
kubectl -n homeassistant rollout status deploy/ottplay-player
curl --fail https://<player-host>/health
curl --fail -I https://<player-host>/embed/<instance>/

# Docker
docker compose up -d
curl --fail http://localhost:8080/health
curl --fail -I http://localhost:8080/embed/<instance>/
```

`/health` proves the process is up. The `/embed/` response proves the route and
its `frame-ancestors` policy are served. A blank frame with a healthy player
almost always means the allowlist and the browser origin disagree.

## The origin is not knowable in advance

`http://homeassistant.local:8123`, `http://192.168.1.10:8123` and an HTTPS
reverse proxy are three different origins, and only the one you actually type
will frame. The panel prints the origin it needs.

## Discovery

The player finds the control server through the DNS search domains of the host
it runs on, using ordinary unicast DNS-SD for `_ottplay-ctrl._tcp`. Give the
container a resolver that can answer for your LAN zone; if that is not possible,
enter the control server address on the player's first-run screen instead.

## Uninstall

Deleting the integration's config entry removes the panel and entities. It does
**not** remove the player: run `kubectl delete -f deploy/ottplay-player.yaml` or
`docker compose down` as well.
