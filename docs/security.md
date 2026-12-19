# Security

Soundpost is a home-network tool. It has **no sign-in**: anyone who can reach the port can upload
models and read the ones stored. Don't expose it to the internet as it is.

If you publish it through Nginx Proxy Manager, put an **Access List** (or your SSO) on the proxy
host. No WebSockets switch is needed.

What is in place regardless:

- The container runs as a non-root user (`PUID:PGID`) with `no-new-privileges`.
- Uploads are limited in size and type; names are sanitised; model ids are random and validated,
  so a request can't reach outside `/data`.
- The geometry work runs in a separate process with a time limit. A file that is huge, slow or
  that crashes the kernel is stopped and reported; the server stays up.
- 3MF files are checked for size before unpacking.
- Strict content security policy: the page loads only its own scripts and styles, nothing from
  other sites. No telemetry, no outside requests.

Making it safe for strangers would need a sign-in, per-user storage and rate limits. That is
deliberately not built; see the roadmap.
