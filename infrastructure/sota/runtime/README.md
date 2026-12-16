# Sota runtime on Apple Silicon

Use Docker Desktop with the `desktop-linux` context. Keep the existing B22
profile volumes. The official client, the Sota daemon and the CONNECT gateway
share an isolated network namespace. The gateway is reachable on the internal
`mts-b22-sota-model` network as `sota-vpn:8080`. The client screen is available
only on Mac loopback port 5195.

From the repository root, place the official v1.9.8 ARM64 package in a private
directory as `sota.deb`. The Dockerfile checks its SHA256 during the build.

```bash
docker --context desktop-linux build --pull=false --platform linux/arm64 \
  --build-context "vendor=$VENDOR_DIR" -t mts-b23-sota-gui:local infrastructure/sota/runtime/gui
docker --context desktop-linux build --pull=false --platform linux/arm64 \
  -t mts-b22-sota-proxy:local infrastructure/sota
export B23_SOTA_STATE=/absolute/path/to/existing/b22/gui-session
bash infrastructure/sota/runtime/sota.sh up
```

Set `B23_B20_DIR` to the local B20 operator directory to start B20 services and
its existing loopback access gateway when their health checks fail. `stop`
stops the three Sota containers and preserves named volumes. `recreate-daemon`
reconciles GUI and gateway containers against a new daemon network namespace.
The commands use the `unless-stopped` policy.

An authenticated B22 profile with Local proxy and auto-connect set is reused.
For initial setup, open the loopback noVNC page and enter the viewer code from
the private state directory. Enter the registration key only in the official
application and enable Local proxy and the two startup settings. The client
uses its own `--autostart` flag on subsequent launches. Do not copy the profile,
unlock or viewer files into the repository.

CONNECT health means the gateway can establish a certificate-verified TLS
connection to the allowlisted Google endpoint through Sota. API access requires
separate confirmation of the actual location, project and Free Tier. Gemini
workers require `GEMINI_EGRESS_MODE=sota` and the internal model network.
