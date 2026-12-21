#!/usr/bin/env bash
# Deploy GigEzee to Google Cloud. Run it in Cloud Shell, from the repository
# root. Every step is safe to run again. Full guide: docs/DEPLOY-GOOGLE-CLOUD.md
#
#   bash deploy/gcp/deploy.sh setup      # once: APIs, image repo, accounts
#   bash deploy/gcp/deploy.sh secrets    # backend/.env -> Secret Manager
#   bash deploy/gcp/deploy.sh backend    # build the API image, deploy Cloud Run
#   bash deploy/gcp/deploy.sh backup     # daily database backup job
#   bash deploy/gcp/deploy.sh frontend   # customer app + admin portal on Firebase Hosting
#   bash deploy/gcp/deploy.sh all        # all of the above, in that order
#
# Settings (environment variables, defaults shown):
#   PROJECT_ID=gigezee-518310
#   REGION=australia-southeast1  Sydney, next to the Supabase database.
#                                Switch to asia-south1 (Mumbai) once the
#                                database moves; see "Pick the region".
#   ENV_FILE=backend/.env      the backend settings, same names as on Render
#   SERVICE=gigezee-api

set -euo pipefail

PROJECT_ID="${PROJECT_ID:-gigezee-518310}"
REGION="${REGION:-australia-southeast1}"
ENV_FILE="${ENV_FILE:-backend/.env}"
SERVICE="${SERVICE:-gigezee-api}"

AR_REPO="gigezee"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/api"
API_SA="gigezee-api@${PROJECT_ID}.iam.gserviceaccount.com"
BACKUP_SA="gigezee-backup@${PROJECT_ID}.iam.gserviceaccount.com"
BUILD_SA="gigezee-build@${PROJECT_ID}.iam.gserviceaccount.com"
BUILD_BUCKET="${PROJECT_ID}-gigezee-build"
BACKUP_JOB="gigezee-backup"
BACKUP_BUCKET="${PROJECT_ID}-gigezee-backups"
ADMIN_SITE="${PROJECT_ID}-admin"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

gc() { gcloud --project "$PROJECT_ID" --quiet "$@"; }
say() { printf '\n==> %s\n' "$*"; }
# A service account just created can take a few seconds to be grantable
retry() { local i; for i in 1 2 3 4 5 6; do "$@" && return 0; sleep 5; done; return 1; }
secret_name() { echo "gigezee-$(echo "$1" | tr 'A-Z_' 'a-z-')"; }

[ -f backend/Dockerfile ] || { echo "Run this from the repository root."; exit 1; }

split_env() {
  [ -f "$ENV_FILE" ] || { echo "No $ENV_FILE. Copy backend/.env.example to it and fill it in (the same values as on Render)."; exit 1; }
  python3 -I deploy/gcp/split_env.py "$ENV_FILE" "$WORK/env"
}

# --------------------------------------------------------------------------
setup() {
  say "Turning on the APIs"
  gc services enable run.googleapis.com cloudbuild.googleapis.com \
    artifactregistry.googleapis.com secretmanager.googleapis.com \
    cloudscheduler.googleapis.com storage.googleapis.com \
    firebase.googleapis.com firebasehosting.googleapis.com

  say "Image repository ${AR_REPO} in ${REGION}"
  gc artifacts repositories describe "$AR_REPO" --location "$REGION" >/dev/null 2>&1 \
    || gc artifacts repositories create "$AR_REPO" --location "$REGION" \
         --repository-format docker --description "GigEzee images"

  say "Service accounts"
  gc iam service-accounts describe "$API_SA" >/dev/null 2>&1 \
    || gc iam service-accounts create gigezee-api --display-name "GigEzee API (Cloud Run)"
  gc iam service-accounts describe "$BACKUP_SA" >/dev/null 2>&1 \
    || gc iam service-accounts create gigezee-backup --display-name "GigEzee database backups"
  gc iam service-accounts describe "$BUILD_SA" >/dev/null 2>&1 \
    || gc iam service-accounts create gigezee-build --display-name "GigEzee image builds"

  # Builds run as gigezee-build, not the Compute Engine default account,
  # which new projects no longer give any access. It gets only what a build
  # needs: read the uploaded source, push images, write logs.
  say "Build permissions"
  gc storage buckets describe "gs://${BUILD_BUCKET}" >/dev/null 2>&1 \
    || gc storage buckets create "gs://${BUILD_BUCKET}" --location "$REGION" \
         --uniform-bucket-level-access --public-access-prevention
  # Uploaded source is only needed while a build runs
  printf '{"rule":[{"action":{"type":"Delete"},"condition":{"age":7}}]}' > "$WORK/lifecycle.json"
  gc storage buckets update "gs://${BUILD_BUCKET}" --lifecycle-file "$WORK/lifecycle.json" >/dev/null
  retry gc storage buckets add-iam-policy-binding "gs://${BUILD_BUCKET}" \
    --member "serviceAccount:$BUILD_SA" --role roles/storage.objectViewer >/dev/null
  retry gc artifacts repositories add-iam-policy-binding "$AR_REPO" --location "$REGION" \
    --member "serviceAccount:$BUILD_SA" --role roles/artifactregistry.writer >/dev/null
  retry gc projects add-iam-policy-binding "$PROJECT_ID" \
    --member "serviceAccount:$BUILD_SA" --role roles/logging.logWriter --condition None >/dev/null
}

# --------------------------------------------------------------------------
put_secret() {  # put_secret KEY FILE SERVICE_ACCOUNT
  local name; name="$(secret_name "$1")"

  gc secrets describe "$name" >/dev/null 2>&1 \
    || gc secrets create "$name" --replication-policy automatic >/dev/null

  # Only add a version when the value changed, so history stays readable
  if ! cmp -s "$2" <(gc secrets versions access latest --secret "$name" 2>/dev/null); then
    gc secrets versions add "$name" --data-file "$2" >/dev/null
    echo "  $name: new version"
  else
    echo "  $name: unchanged"
  fi

  gc secrets add-iam-policy-binding "$name" --member "serviceAccount:$3" \
    --role roles/secretmanager.secretAccessor >/dev/null
}

secrets() {
  split_env
  say "Secrets (values are never printed)"
  for f in "$WORK"/env/secrets/*; do [ -e "$f" ] && put_secret "$(basename "$f")" "$f" "$API_SA"; done
  # The backup job reads the database too
  put_secret DATABASE_URL "$WORK/env/secrets/DATABASE_URL" "$BACKUP_SA"
  for f in "$WORK"/env/backup/*; do
    [ -e "$f" ] && [ "$(basename "$f")" = GIGEZEE_BACKUP_KEY ] && put_secret GIGEZEE_BACKUP_KEY "$f" "$BACKUP_SA"
  done
  true
}

secret_flags() {  # KEY=secret:latest,... for every secret in the env file
  local list=() f
  for f in "$WORK"/env/secrets/*; do
    [ -e "$f" ] && list+=("$(basename "$f")=$(secret_name "$(basename "$f")"):latest")
  done
  (IFS=,; echo "${list[*]}")
}

# --------------------------------------------------------------------------
backend() {
  split_env
  local tag; tag="$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)"

  say "Building ${IMAGE}:${tag} with Cloud Build"
  gc builds submit backend --region "$REGION" \
    --config deploy/gcp/cloudbuild.yaml \
    --substitutions "_IMAGE=${IMAGE}:${tag}" \
    --service-account "projects/${PROJECT_ID}/serviceAccounts/${BUILD_SA}" \
    --gcs-source-staging-dir "gs://${BUILD_BUCKET}/source"

  say "Deploying ${SERVICE} to Cloud Run (${REGION})"
  # One instance, CPU always on: the escalation sweeper is a background
  # thread, and the rate limits are kept in memory (see the guide before
  # raising --max-instances). 32 MiB is Cloud Run's request limit.
  gc run deploy "$SERVICE" \
    --image "${IMAGE}:${tag}" \
    --region "$REGION" \
    --service-account "$API_SA" \
    --allow-unauthenticated \
    --port 8080 \
    --cpu 1 --memory 1Gi \
    --min-instances 1 --max-instances 1 \
    --no-cpu-throttling --cpu-boost \
    --concurrency 80 --timeout 300 \
    --env-vars-file "$WORK/env/env.yaml" \
    --set-secrets "$(secret_flags)"

  local url; url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')"
  say "API is at $url"
  curl -fsS "$url/health/ready" && echo || echo "  /health/ready did not answer yet; check: gcloud run services logs read $SERVICE --region $REGION --project $PROJECT_ID"
}

# --------------------------------------------------------------------------
backup() {
  split_env
  local tag; tag="$(gcloud artifacts docker images list "$IMAGE" --project "$PROJECT_ID" \
    --sort-by ~UPDATE_TIME --limit 1 --format 'value(version)' 2>/dev/null || true)"
  [ -n "$tag" ] || { echo "No API image yet; run the backend step first."; exit 1; }

  say "Backup bucket gs://${BACKUP_BUCKET}"
  gc storage buckets describe "gs://${BACKUP_BUCKET}" >/dev/null 2>&1 \
    || gc storage buckets create "gs://${BACKUP_BUCKET}" --location "$REGION" \
         --uniform-bucket-level-access --public-access-prevention
  gc storage buckets add-iam-policy-binding "gs://${BACKUP_BUCKET}" \
    --member "serviceAccount:$BACKUP_SA" --role roles/storage.objectAdmin >/dev/null

  # Backups hold every customer's personal data and ID documents: never
  # write them to the bucket unencrypted
  if [ ! -e "$WORK/env/backup/GIGEZEE_BACKUP_KEY" ]; then
    echo "Set GIGEZEE_BACKUP_KEY in $ENV_FILE first (make one with:"
    echo "  cd backend && python scripts/backup_crypto.py --new-key"
    echo "and keep a copy offline), then run the secrets step and this one again."
    exit 1
  fi
  local secrets_list="DATABASE_URL=$(secret_name DATABASE_URL):latest"
  secrets_list+=",GIGEZEE_BACKUP_KEY=$(secret_name GIGEZEE_BACKUP_KEY):latest"

  say "Cloud Run job ${BACKUP_JOB}"
  # The bucket is mounted at /data, so the script's own --keep rotation works
  local verb=create volume=(--add-volume "name=backups,type=cloud-storage,bucket=${BACKUP_BUCKET}"
                            --add-volume-mount "volume=backups,mount-path=/data")
  if gc run jobs describe "$BACKUP_JOB" --region "$REGION" >/dev/null 2>&1; then
    verb=update volume=()   # mounted when the job was created
  fi
  gc run jobs "$verb" "$BACKUP_JOB" \
    --image "${IMAGE}@${tag}" \
    --region "$REGION" \
    --service-account "$BACKUP_SA" \
    --command python \
    --args "scripts/backup_database.py,--format,sql,--out,/data/backups,--keep,${GIGEZEE_BACKUP_KEEP:-14}" \
    --set-secrets "$secrets_list" \
    "${volume[@]}" \
    --cpu 1 --memory 1Gi --task-timeout 30m --max-retries 1

  gc run jobs add-iam-policy-binding "$BACKUP_JOB" --region "$REGION" \
    --member "serviceAccount:$BACKUP_SA" --role roles/run.invoker >/dev/null

  say "Daily schedule, 03:00 India time"
  local run_url="https://run.googleapis.com/v2/projects/${PROJECT_ID}/locations/${REGION}/jobs/${BACKUP_JOB}:run"
  local sverb=create
  gc scheduler jobs describe gigezee-daily-backup --location "$REGION" >/dev/null 2>&1 && sverb=update
  gc scheduler jobs "$sverb" http gigezee-daily-backup \
    --location "$REGION" --schedule "0 3 * * *" --time-zone "Asia/Kolkata" \
    --uri "$run_url" --http-method POST \
    --oauth-service-account-email "$BACKUP_SA"

  echo "Run one now and check it: gcloud run jobs execute $BACKUP_JOB --region $REGION --project $PROJECT_ID --wait"
}

# --------------------------------------------------------------------------
firebase_enabled() {  # is this Google Cloud project also a Firebase project?
  # The token goes in on stdin (-H @-), never on curl's command line,
  # where other processes could read it
  printf 'Authorization: Bearer %s\n' "$(gcloud auth print-access-token)" \
    | curl -fsS -o /dev/null -H @- \
        -H "x-goog-user-project: ${PROJECT_ID}" \
        "https://firebase.googleapis.com/v1beta1/projects/${PROJECT_ID}" 2>/dev/null
}

ensure_firebase() {  # needs fb, set by frontend
  firebase_enabled && return 0

  say "Adding Firebase to ${PROJECT_ID} (Hosting needs it)"
  gc services enable firebase.googleapis.com firebasehosting.googleapis.com
  "${fb[@]}" projects:addfirebase "$PROJECT_ID" || true

  local i
  for i in 1 2 3 4 5 6; do firebase_enabled && return 0; sleep 5; done

  cat <<MSG

Firebase isn't turned on for ${PROJECT_ID} yet, so Hosting can't create sites.
Turn it on once, by hand:
  1. Open https://console.firebase.google.com/ and click "Create a project"
     (or "Add project").
  2. Pick the existing Google Cloud project "${PROJECT_ID}" instead of
     typing a new name, accept the terms, and finish.
  3. Run this step again: bash deploy/gcp/deploy.sh frontend

This doesn't touch the Firebase project the apps sign in with.
MSG
  exit 1
}

frontend() {
  [ -f .env.production ] || { echo "No .env.production. Copy .env.example to it and fill in the VITE_ values; VITE_BACKEND_URL is the API address from the backend step."; exit 1; }

  local url; url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)' 2>/dev/null || true)"
  if [ -n "$url" ] && ! grep -q "^VITE_BACKEND_URL=${url}/\?\$" .env.production; then
    echo "Warning: .env.production's VITE_BACKEND_URL is not ${url}"
  fi

  local fb=(npx -y firebase-tools@14)

  say "Building the customer app and the admin portal"
  npm ci
  npm run build
  # The portal must never forward to itself (docs/ADMIN-PORTAL.md)
  VITE_ADMIN_PORTAL_URL= npm run build:admin

  say "Firebase Hosting sites"
  ensure_firebase
  "${fb[@]}" hosting:sites:get "$ADMIN_SITE" --project "$PROJECT_ID" >/dev/null 2>&1 \
    || "${fb[@]}" hosting:sites:create "$ADMIN_SITE" --project "$PROJECT_ID"
  "${fb[@]}" target:apply hosting app "$PROJECT_ID" --project "$PROJECT_ID" >/dev/null
  "${fb[@]}" target:apply hosting admin "$ADMIN_SITE" --project "$PROJECT_ID" >/dev/null

  say "Deploying"
  "${fb[@]}" deploy --only hosting --project "$PROJECT_ID"

  cat <<EOF

Customer app:  https://${PROJECT_ID}.web.app
Admin portal:  https://${ADMIN_SITE}.web.app

Add both to ALLOWED_ORIGINS in ${ENV_FILE} and run the secrets and backend
steps again, and add both to Firebase Authentication -> Settings ->
Authorized domains of the project your app signs in with.
EOF
}

case "${1:-}" in
  setup|secrets|backend|backup|frontend) "$1" ;;
  all) setup; secrets; backend; backup; frontend ;;
  *) sed -n '2,17p' "$0"; exit 1 ;;
esac
