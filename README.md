# Sellbird on Railway

A password-protected, single-user Railway deployment wrapper for [Sellbird](https://github.com/ethanplusai/sellbird).

- Builds upstream Sellbird at a pinned commit.
- Keeps the upstream loopback and bearer-token checks behind an HttpOnly-cookie gateway.
- Persists Sellbird state and Claude CLI configuration on the Railway volume mounted at `/data`.
- Requires `SELLBIRD_WEB_PASSWORD` (14+ bytes) and `SELLBIRD_SESSION_SECRET` (32+ bytes) as service variables.
- Set `SELLBIRD_ALLOWED_HOSTS` to comma-separated hostnames when using a custom domain.

The upstream Sellbird project is licensed under AGPL-3.0. This repository contains the Railway wrapper; upstream source and its license are fetched during image build.
