## ADDED Requirements

### Requirement: Preserve LX10 MCP tool and resource coverage

The desktop stdio service SHALL expose the deployed LX10 tools, resources, and service lifecycle functionality. It SHALL use the workstation for MCP execution, UDP, FTP hosting, scheduling, and local artifacts. It SHALL still access board-side files and management actions on the intended board.

#### Scenario: A maintainer builds a desktop release
- **WHEN** the maintainer builds the LX10 package from a RavenClient checkout
- **THEN** the implementation, assets, and builder are available in that checkout and the build has no dependency on the LX10 device repository

#### Scenario: An operator uses the migrated tools
- **WHEN** the desktop invokes an LX10 operation
- **THEN** the existing tool inputs and outputs work through stdio and the operation reaches its configured device, simulator, or local workspace

#### Scenario: A device responds or pulls a file
- **WHEN** the device sends its UDP response or opens FTP to the workstation
- **THEN** the stdio service receives the response on the configured port or serves the intended file

### Requirement: Migrate the default satellite assistant

RavenClient SHALL use a managed LX10 stdio server for its built-in satellite assistant and remove the previous default HTTP server from stored and initial configuration.

#### Scenario: A user opens an existing installation
- **WHEN** the saved settings still refer to the default satellite HTTP server
- **THEN** RavenClient removes the outdated server and binds the assistant to the local LX10 package
