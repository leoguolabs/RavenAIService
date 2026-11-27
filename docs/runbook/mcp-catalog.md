# RavenClient MCP Store

Open **RavenAIService → lower-left username → MCP Store** to browse and download published packages. Global administrators can publish from that page or from **Admin → MCP Store**. RavenClient includes the native LX10 server and checks for newer compatible releases on sign-in. Use **RavenClient → Settings → MCP → MCP Store** to manage local installations.

## Prepare a release

Build the LX10 package on the target system from `RavenClient/src/main/mcpServers/lx10` using Python 3.11 or newer. The RavenClient checkout contains the stdio implementation, assets, tests, and package builder.

```sh
python -m pip install -r requirements_desktop.txt
python build_desktop_bundle.py --version 1.0.3 --output lx10-desktop-1.0.3.zip
```

A package contains a UTF-8 `manifest.json` and a self-contained executable named `server` or `server.exe` on Windows. The process must speak MCP over stdin and stdout and send diagnostic logs to stderr. The manifest uses `format: 1`, a lower-case package `id`, a numeric `MAJOR.MINOR.PATCH` version, a `target` such as `darwin-arm64`, and a display `name`. Optional fields include `description` and `release_notes`.

## Publish and synchronize

Upload the ZIP on the admin page. Publish a higher version to deliver a new release for that target. RavenClient checks the catalog when the account opens and once per minute. It checks the archive size and SHA-256, starts a temporary stdio process, and verifies the handshake before selecting the new version. The process receives `RAVEN_MCP_PROBE=1` and a temporary `RAVEN_MCP_DATA_DIR` during this check. Package authors should keep probe runs free of device operations and background work.

The active process uses its original version until it exits. The next process uses the synchronized version and the same workstation settings. An unsuccessful update leaves the last working version available. To republish known-good code, build it with a higher release version.

Use HTTPS for a network catalog, or sign releases if RavenAIService uses HTTP on a non-loopback address. For signed releases, set `RAVEN_MCP_CATALOG_SIGNING_KEY_FILE` on the service to a PEM Ed25519 private key stored outside the source checkout. Provision the corresponding PEM public key on the workstation and set `RAVEN_MCP_CATALOG_PUBLIC_KEY_FILE` in the RavenClient launch environment. The desktop verifies this key before downloading releases. Loopback HTTP also supports development and end-to-end testing.

## Test the complete flow

Run the LX10 network fixtures with `python -m pytest test_desktop_mcp_e2e.py`. Set `LX10_MCP_E2E_EXECUTABLE` to the extracted native `server` to exercise the packaged runtime.

The RavenClient Playwright test `tests/e2e/mcp-catalog.spec.ts` requires a fresh loopback RavenAIService, a native LX10 ZIP, and a built desktop client. Set `RAVEN_MCP_E2E_SERVICE_URL` and `RAVEN_MCP_E2E_BUNDLE`, plus `RAVEN_MCP_E2E_ADMIN_USERNAME` and `RAVEN_MCP_E2E_ADMIN_PASSWORD` for the test admin. To exercise the packaged application, set `RAVEN_MCP_E2E_CLIENT_EXECUTABLE` to its binary (on macOS, `Raven.app/Contents/MacOS/Raven`). Run `yarn test:e2e tests/e2e/mcp-catalog.spec.ts`. The fixture verifies the bundled tools before sign-in, publishes test versions, creates an operator account, and exercises desktop MCP Settings, legacy migration, UDP, FTP with a named account, automatic updates, and recovery after a new executable fails startup.
