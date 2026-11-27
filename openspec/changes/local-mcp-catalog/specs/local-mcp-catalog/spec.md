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

The desktop SHALL expose the MCP Store in the lower-left account menu and link to the same catalog from MCP Settings.

#### Scenario: An operator opens MCP discovery
- **WHEN** the operator selects MCP Store from the account menu or settings
- **THEN** the client shows the signed-in service's catalog and the local installation states
