## ADDED Requirements

### Requirement: Publish compatible local MCP releases

RavenAIService SHALL let global administrators publish an immutable versioned stdio package for a desktop OS and architecture. Authenticated desktop clients SHALL list and download compatible releases.

#### Scenario: An administrator publishes a release
- **WHEN** an administrator submits a valid stdio package
- **THEN** clients for that target can download the exact archive and confirm its digest

#### Scenario: Replacing or publishing an invalid release
- **WHEN** a version is already published, a package is malformed, or the caller lacks global admin access
- **THEN** the service rejects the publication and retains the previous releases

### Requirement: Install and update locally

The desktop SHALL synchronize managed packages from the configured RavenAIService. A newer version SHALL pass integrity and stdio startup checks before activation. Existing device settings and the last working installation SHALL survive a failed update.

#### Scenario: A newer version is published
- **WHEN** an installed package gets a newer compatible release
- **THEN** the client obtains it during automatic synchronization and uses it for a subsequent stdio process

#### Scenario: A release fails startup or integrity validation
- **WHEN** the new release fails validation
- **THEN** the previously working local version stays available and the catalog displays the failure

### Requirement: Use RavenAIService marketplace discovery

RavenAIService SHALL expose the MCP Store in the workbench’s lower-left username menu alongside Bug fixes. Signed-in users SHALL see the latest release per package and platform. Global admins SHALL also be able to publish. Desktop MCP Settings SHALL show compatible packages and local installation states.

#### Scenario: An operator opens MCP discovery
- **WHEN** a signed-in operator selects MCP Store in the web workbench username menu
- **THEN** the workbench opens its catalog and the operator can download a published native package

#### Scenario: A desktop starts without a catalog release
- **WHEN** an operator activates LX10 on a fresh or migrated desktop with an empty or unreachable catalog
- **THEN** RavenClient starts the included native stdio server and lists its tools
