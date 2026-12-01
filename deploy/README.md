# Player workload for Home Assistant

`ottplay-player.yaml` runs the player that the OTTPlay integration frames. The
integration itself does not ship playback; see `docs/configuration.md` for why
that separation is deliberate.

Apply it after the integration is installed and the player image exists in the
cluster registry:

```sh
kubectl apply -f deploy/ottplay-player.yaml
```

## What must match your installation

| Field | Why it matters |
| --- | --- |
| `spec.template.spec.containers[0].image` | Must be a build for the node's architecture. The reference is a local registry; replace it with your own. |
| `args` `--embed-ancestor` | One exact origin per value, at most eight. Copy the origin the panel prints in Home Assistant. |
| `nodeSelector` | The image is single-architecture. Point it at a node that can run it. |
| `Ingress.spec.rules[0].host` | Must be reachable from the browser that opens the panel. |

The container image sets its own entrypoint, so `args` must name the binary
(`./ottplay-server`) explicitly. Setting `args` alone replaces the command.

## Verify

```sh
kubectl -n homeassistant rollout status deploy/ottplay-player
curl --fail https://<player-host>/health
curl --fail -I https://<player-host>/embed/<instance>/
```

`/health` proves the process is up. The `/embed/` response proves the route and
its `frame-ancestors` policy are being served; a missing allowance there shows up
as a blank frame in Home Assistant even though `/health` is green.
