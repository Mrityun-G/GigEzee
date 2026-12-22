# GigEzee Admin Portal (deployment folder)

This folder is the Vercel project root for the separate admin portal.
The code lives in `src/admin`; this folder only holds the deployment
settings and, after a build, `dist/`.

- Build locally: `npm run build:admin` (from the repository root).
- Vercel: create a new project from this repository with **Root
  Directory** set to `admin-portal`. `vercel.json` here installs and
  builds from the repository root. It currently redirects every page to the
  portal on Google Cloud (`redirects`).

Full instructions: `docs/ADMIN-PORTAL.md`.
