# Security policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems. Report them privately through GitHub's [private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability) ("Report a vulnerability" on the repository's **Security** tab).

Include the affected version or commit, reproduction steps and the impact you expect. You should get an acknowledgement within 7 days.

## Repository rules

- **No real documents.** Test fixtures must be synthetic. Never commit real, personal, government or customer documents, or derivatives of them (OCR output, embeddings, extracted metadata).
- **No secrets.** Only `.env.example` is committed. CI runs gitleaks on every push and pull request.
- **No model weights** in git. Check model-weight licences separately from code licences.
- **Licences.** CI rejects GPL, AGPL and SSPL dependencies. This repository is MIT-licensed.

## Deployment notes

- The stdio transport has no authentication. It trusts its parent process and is for development and local agents.
- The HTTP transport must run behind a TLS reverse proxy on an internal interface, with `DIMCP_ALLOWED_HOSTS` set. The server refuses to start in `prod` without it.
- `/healthz` and `/readyz` are unauthenticated and return only a status string.
- Document text returned by tools is untrusted input to an LLM (prompt injection). Tools are read-only by design.
