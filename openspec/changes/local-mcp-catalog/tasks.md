## 1. Local LX10 runtime

- [x] 1.1 Keep the stdio implementation and assets in RavenClient while preserving the deployed tool and resource contracts and process lifecycle.
- [x] 1.2 Route device UDP, FTP, TCP, and SSH through the workstation profile and preserve board-specific operations.
- [x] 1.3 Build the native package from a standalone RavenClient source snapshot and exercise the migrated tool workflows against isolated endpoints.

## 2. RavenAIService catalog

- [x] 2.1 Implement authenticated discovery, validated immutable publication, and package downloads.
- [x] 2.2 Add the global administrator release screen and verify the publish and download flows.

## 3. RavenClient

- [x] 3.1 Download, verify, launch, and automatically update managed stdio packages.
- [x] 3.2 Replace the legacy LX10 default and preserve device-specific settings.
- [x] 3.3 Add the account-menu catalog and replace external discovery in MCP Settings.

## 4. Release verification

- [x] 4.1 Verify the running service and Electron client from publication through real stdio tool use, update, and failure recovery.
- [x] 4.2 Review the device network test results, migrations, and packaging before committing.
