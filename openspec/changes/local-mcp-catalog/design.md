## Context

The desktop app already executes stdio MCP servers through its Electron main process. The LX10 Python service currently couples tool execution to its HTTP wrapper and device-host paths.

## Goals

Keep the LX10 tool contract and run the device-facing I/O on the test workstation. Use the signed-in RavenAIService as the desktop catalog and publication authority.

## Decisions

- Keep the LX10 stdio implementation, protocol assets, test fixtures, and native package builder in RavenClient. The desktop entry point manages its data directory, logging, network profile, FTP service, and shutdown. The device repository serves as a read-only reference for tool contracts and device protocols.
- Read board-side files and processes through their device connection. Keep workstation paths, the UDP board address, the workstation bind address, and FTP endpoints explicit. Test staff configure the board's counterpart address and ports.
- Package self-contained stdio executables by OS and architecture. Service stores immutable archives and their digests under persistent data. Global admins publish and authenticated clients read releases.
- Main process verifies release digests from the configured HTTPS or loopback service. A network HTTP service uses Ed25519-signed releases and a public key installed on the workstation. Main process owns extraction, launch resolution, and the version pointer. Device settings and mutable files live outside release folders.
- Synchronize on desktop login and periodically. Ship a native LX10 executable in the client. Choose the newer of the bundled version and a verified catalog installation, including during a service outage. Other entries are installed from the catalog and then updated automatically. Retain a working installation on download, verification, or stdio handshake failure. A running stdio process may finish its work before the next process uses the new release.
- Reconcile the saved assistant and server IDs and preserve the previous file server address where present. Remove public market discovery from settings and open the web store from the RavenAIService workbench account menu and show local installations in desktop MCP Settings.

## Verification

Run the real stdio process against isolated UDP, FTP, TCP, and SFTP fixtures. Exercise publication and automatic version selection against a running local service and the Electron client.
