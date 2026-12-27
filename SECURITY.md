# Security

Please report suspected vulnerabilities privately through
[GitHub security advisories](https://github.com/charles2ke/Aero/security/advisories/new).
Do not include credentials or exploit details in public issues. Maintainers
should acknowledge reports, investigate affected versions, and coordinate a
fix and disclosure with the reporter. No response-time guarantee is currently
established.

The current development version is the supported version. Keep dependencies
updated and use a secret store or environment variables for NASA credentials.
The optional MCP HTTP transport is not configured with authentication or TLS;
keep it on loopback unless a deployment provides appropriate protections.
