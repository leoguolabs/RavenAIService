## Why

RavenClient currently relies on a device-hosted HTTP MCP for LX10 tools. Test staff can prepare device return addresses in advance, so the control tools can run on the workstation that is connected to the test network.

## What Changes

- Run the LX10 tool and resource catalog as a local stdio MCP, with workstation UDP, local FTP, and explicit access to device files and processes.
- Publish immutable MCP releases in RavenAIService. RavenClient discovers compatible releases, installs them locally, and automatically fetches newer versions.
- Open the catalog from the RavenAIService workbench account menu. Replace the external market in MCP Settings with the RavenAIService catalog entry.
- **BREAKING** Remove the default LX10 HTTP server from fresh and existing desktop settings.

## Capabilities

### New Capabilities

- `local-mcp-catalog` — managed local MCP releases and desktop synchronization.
- `lx10-local-control` — LX10 MCP parity on the workstation and direct device communication.

### Modified Capabilities

## Impact

LX10 MCP runtime and release tooling, RavenAIService admin and authenticated download APIs, and RavenClient navigation, MCP process management, and settings.
