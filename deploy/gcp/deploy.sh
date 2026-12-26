#!/usr/bin/env bash
# Deploy GigEzee to Google Cloud. Run it in Cloud Shell, from the repository
# root. Every step is safe to run again. Full guide: docs/DEPLOY-GOOGLE-CLOUD.md
#
#   bash deploy/gcp/deploy.sh setup      # once: APIs, image repo, accounts
#   bash deploy/gcp/deploy.sh secrets    # backend/.env -> Secret Manager
#   bash deploy/gcp/deploy.sh backend    # build the API image, deploy Cloud Run
#   bash deploy/gcp/deploy.sh backup     # daily database backup job
#   bash deploy/gcp/deploy.sh frontend   # customer app + admin portal on Firebase Hosting
#   bash deploy/gcp/deploy.sh alerts     # emails when the API is down or costs grow
#   bash deploy/gcp/deploy.sh spending   # once: show costs and trial credit in the admin portal
#   bash deploy/gcp/deploy.sh all        # everything above except spending, in that order
#
# Google Maps instead of OpenStreetMap (docs/GOOGLE-MAPS.md):
#   bash deploy/gcp/deploy.sh maps       # once: make a limited key, then publish the websites with it
#
# Speech-to-text (docs/SPEECH-TO-TEXT.md). Each asks for the API key, checks
# it, then gives it to the live API:
#   bash deploy/gcp/deploy.sh azure-speech  # Microsoft Azure, free hours each month
#   bash deploy/gcp/deploy.sh sarvam        # Sarvam, asked only if Azure isn't set up or fails
#
# Deploying by itself when a change is merged (docs/AUTO-DEPLOY.md):
#   bash deploy/gcp/deploy.sh auto-deploy  # once, after switch-db: let GitHub deploy
#
# Moving the database from Supabase to Cloud SQL (docs/MOVE-TO-CLOUD-SQL.md):
#   bash deploy/gcp/deploy.sh database     # once: create the Cloud SQL database (billed monthly)
#   bash deploy/gcp/deploy.sh copy-db      # practice copy; the app stays on Supabase
#   bash deploy/gcp/deploy.sh switch-db    # the real move: copy, then switch the API over
#   bash deploy/gcp/deploy.sh retire-old   # remove the API and backup job left in the old region
#   bash deploy/gcp/deploy.sh switch-back  # undo switch-db
#
# Moving photos and evidence files from Supabase to Cloud Storage, after
# switch-db (docs/MOVE-FILES-TO-CLOUD-STORAGE.md):
#   bash deploy/gcp/deploy.sh move-files   # new files go to Google, stored ones are copied; safe to repeat
#
# Settings (environment variables, defaults shown):
#   PROJECT_ID=gigezee-518310
#   REGION                     where the API runs. By default, next to the
#                              database DATABASE_URL names: the Cloud SQL
#                              region, or Sydney while it's on Supabase.
#   DB_REGION=asia-south1      Mumbai. Can't be changed once created.
#   DB_TIER=db-f1-micro        the Cloud SQL size. Can be changed later.
#   DB_INSTANCE=gigezee-db
#   ENV_FILE=backend/.env      the backend settings, same names as on Render
#   SERVICE=gigezee-api
#   ALERT_EMAIL                who the alerts go to, separated by commas. By
#                              default, the account running the alerts step.
#   BUDGET_AMOUNT=8000INR      a month, in the billing account's currency

set -euo pipefail

PROJECT_ID="${PROJECT_ID:-gigezee-518310}"
ENV_FILE="${ENV_FILE:-backend/.env}"
SERVICE="${SERVICE:-gigezee-api}"
SUPABASE_REGION="australia-southeast1"
DB_REGION="${DB_REGION:-asia-south1}"
DB_TIER="${DB_TIER:-db-f1-micro}"
DB_INSTANCE="${DB_INSTANCE:-gigezee-db}"
DB_NAME="gigezee"
DB_USER="gigezee"

# project:region:instance from a Cloud SQL DATABASE_URL; empty on Supabase
env_connection() {
  { grep -E '^[[:space:]]*(export[[:space:]]+)?DATABASE_URL[[:space:]]*=' "$ENV_FILE" 2>/dev/null || true; } \
    | sed -n 's#.*/cloudsql/\([a-z0-9:.-]*\).*#\1#p' | tail -n 1
}
CONNECTION="$(env_connection)"
if [ -z "${REGION:-}" ]; then
  REGION="$SUPABASE_REGION"
  [ -z "$CONNECTION" ] || REGION="$(echo "$CONNECTION" | cut -d: -f2)"
fi

AR_REPO="gigezee"
API_SA="gigezee-api@${PROJECT_ID}.iam.gserviceaccount.com"
BACKUP_SA="gigezee-backup@${PROJECT_ID}.iam.gserviceaccount.com"
BUILD_SA="gigezee-build@${PROJECT_ID}.iam.gserviceaccount.com"
BUILD_BUCKET="${PROJECT_ID}-gigezee-build"
BACKUP_JOB="gigezee-backup"
BACKUP_BUCKET="${PROJECT_ID}-gigezee-backups"
ADMIN_SITE="${PROJECT_ID}-admin"
UPTIME_CHECK="GigEzee API"
DOWN_POLICY="GigEzee API is down"
BUDGET_NAME="GigEzee monthly budget"
MOVE_JOB="gigezee-move-db"
SUPABASE_SECRET="gigezee-move-supabase-url"
CLOUDSQL_SECRET="gigezee-move-cloudsql-url"
FILES_JOB="gigezee-move-files"
PHOTOS_BUCKET="${PROJECT_ID}-gigezee-photos"
EVIDENCE_BUCKET="${PROJECT_ID}-gigezee-evidence"
DEPLOY_SA="gigezee-deploy@${PROJECT_ID}.iam.gserviceaccount.com"
WEB_SECRET="gigezee-web-env"   # a copy of .env.production, for GitHub's builds
GITHUB_REPO_ID="1397049778"    # Mrityun-G/GigEzee; stays the same if it's renamed
GITHUB_POOL="github"           # these two names are also in .github/workflows/deploy.yml
GITHUB_PROVIDER="gigezee"
MAPS_KEY="gigezee-maps"
BILLING_DATASET="gigezee_billing"   # also in backend/app/cloud_spending.py
FIREBASE_TOOLS="firebase-tools@14.27.0"
use_region() { REGION="$1"; IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/api"; }
use_region "$REGION"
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
  store_secret "$(secret_name "$1")" "$2" "$3"
}

store_secret() {  # store_secret SECRET_NAME FILE SERVICE_ACCOUNT
  local name="$1"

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
build_image() {  # sets TAG
  TAG="$(git rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)"

  say "Building ${IMAGE}:${TAG} with Cloud Build"
  gc builds submit backend --region "$REGION" \
    --config deploy/gcp/cloudbuild.yaml \
    --substitutions "_IMAGE=${IMAGE}:${TAG}" \
    --service-account "projects/${PROJECT_ID}/serviceAccounts/${BUILD_SA}" \
    --gcs-source-staging-dir "gs://${BUILD_BUCKET}/source"
}

backend() {
  split_env
  build_image
  deploy_api
}

deploy_api() {  # needs split_env and build_image first
  local sql=(); [ -z "$CONNECTION" ] || sql=(--set-cloudsql-instances "$CONNECTION")
  say "Deploying ${SERVICE} to Cloud Run (${REGION})"
  # One instance, CPU always on: the escalation sweeper is a background
  # thread, and the rate limits are kept in memory (see the guide before
  # raising --max-instances). 32 MiB is Cloud Run's request limit.
  gc run deploy "$SERVICE" \
    --image "${IMAGE}:${TAG}" \
    --region "$REGION" \
    --service-account "$API_SA" \
    --allow-unauthenticated \
    --port 8080 \
    --cpu 1 --memory 1Gi \
    --min-instances 1 --max-instances 1 \
    --no-cpu-throttling --cpu-boost \
    --concurrency 80 --timeout 300 \
    --env-vars-file "$WORK/env/env.yaml" \
    "${sql[@]}" \
    --set-secrets "$(secret_flags)"

  local url; url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')"
  say "API is at $url"
  curl -fsS "$url/health/ready" && echo || echo "  /health/ready did not answer yet; check: gcloud run services logs read $SERVICE --region $REGION --project $PROJECT_ID"
  # The address changes with the region, so the downtime check has to follow
  follow_api || echo "  The downtime alert was not updated. Run: bash deploy/gcp/deploy.sh alerts"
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

  local sql=(); [ -z "$CONNECTION" ] || sql=(--set-cloudsql-instances "$CONNECTION")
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
    "${sql[@]}" \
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

# Anyone can read this key in the websites, so Google only accepts it from our
# own addresses. The Android apps' pages are https://localhost.
maps() {
  [ -f .env.production ] || { echo "No .env.production. Run the frontend step first. Nothing was changed."; exit 1; }

  say "Turning on Google's map services"
  local apis=(maps-backend geocoding-backend places routes) api
  gc services enable apikeys.googleapis.com "${apis[@]/%/.googleapis.com}"

  local limits=(--display-name "GigEzee maps (websites and Android apps)"
    "--allowed-referrers=https://${PROJECT_ID}.web.app/*,https://${ADMIN_SITE}.web.app/*,https://localhost/*")
  for api in "${apis[@]}"; do limits+=("--api-target=service=${api}.googleapis.com"); done

  say "The map key"
  if gc services api-keys describe "$MAPS_KEY" >/dev/null 2>&1; then
    gc services api-keys update "$MAPS_KEY" "${limits[@]}" >/dev/null
  else
    # gcloud prints the new key, so its answer is hidden
    gc services api-keys create --key-id "$MAPS_KEY" "${limits[@]}" >"$WORK/maps-key.log" 2>&1 \
      || { sed 's/AIza[A-Za-z0-9_-]*/(key hidden)/g' "$WORK/maps-key.log"; exit 1; }
  fi

  local key; key="$(gc services api-keys get-key-string "$MAPS_KEY" --format 'value(keyString)')"
  [ -n "$key" ] || { echo "Google didn't give back the key. Nothing was published. Run this step again."; exit 1; }

  # Everything but the old key, then the new one
  (umask 077; { grep -v '^VITE_GOOGLE_MAPS_API_KEY=' .env.production || true; } > "$WORK/web.env")
  printf 'VITE_GOOGLE_MAPS_API_KEY=%s\n' "$key" >> "$WORK/web.env"
  cat "$WORK/web.env" > .env.production
  echo "Saved in .env.production. There is no need to copy it anywhere."

  frontend

  echo "Google Maps can take 5 minutes to accept a new key. Until then the sites keep using OpenStreetMap."
  echo "Next, set the daily limits in docs/GOOGLE-MAPS.md."
}

# Speech-to-text keys (docs/SPEECH-TO-TEXT.md). Each step asks for the key,
# checks it with the service, and only then changes anything.

ask_speech_key() {  # ask_speech_key NAME: puts the key in $WORK/speech.key
  # The region comes from this file too, so it has to be the real one
  [ -f "$ENV_FILE" ] || { echo "No $ENV_FILE. Nothing was changed."; exit 1; }
  gc run services describe "$SERVICE" --region "$REGION" >/dev/null 2>&1 \
    || { echo "No ${SERVICE} in ${REGION}. Nothing was changed."; exit 1; }

  local key
  read -rsp "Paste the $1 key and press Enter (it stays hidden): " key || true
  echo
  key="$(printf '%s' "$key" | tr -d '[:space:]')"
  [ -n "$key" ] || { echo "No key was pasted. Nothing was changed."; exit 1; }
  # In a file, so the key is never in the list of running programs
  (umask 077; printf '%s' "$key" > "$WORK/speech.key")

  # One second of silence is enough to learn whether the key works
  python3 -I -c 'import sys, wave
with wave.open(sys.argv[1], "wb") as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(bytes(32000))' "$WORK/silence.wav"
  say "Asking $1 whether the key works"
}

speech_header() {  # speech_header NAME: the key as an HTTP header, in a file
  (umask 077; { printf '%s: ' "$1"; cat "$WORK/speech.key"; } > "$WORK/speech.header")
}

save_speech_key() {  # save_speech_key KEY_NAME [SETTING=VALUE]
  local name="$1" setting="${2:-}" more=()
  local old="^(${name}${setting:+|${setting%%=*}})="

  # Everything but the old values, then the new ones
  (umask 077; { grep -vE "$old" "$ENV_FILE" || true; } > "$WORK/api.env")
  { printf '%s=' "$name"; cat "$WORK/speech.key"; echo; [ -z "$setting" ] || echo "$setting"; } >> "$WORK/api.env"
  cat "$WORK/api.env" > "$ENV_FILE"

  say "Saving it in Secret Manager"
  put_secret "$name" "$WORK/speech.key" "$API_SA"

  # The label changes every time, so the API restarts and reads a replaced key
  say "Giving it to the API"
  [ -z "$setting" ] || more=(--update-env-vars "$setting")
  gc run services update "$SERVICE" --region "$REGION" \
    --update-secrets "${name}=$(secret_name "$name"):latest" "${more[@]}" \
    --update-labels "speech-key-set=$(date +%s)"

  local url; url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')"
  if curl -fsS --max-time 20 "$url/speech/available" | grep -q '"preferred":true'; then
    say "Done. The key is saved and voice input is on."
  else
    echo "The key is saved, but the API isn't using it yet. Merge the speech-to-text change on GitHub and let it deploy."
  fi
}

sarvam() {
  ask_speech_key Sarvam
  speech_header api-subscription-key
  local answer
  answer="$(curl -sS --max-time 30 -o "$WORK/speech.json" -w '%{http_code}' https://api.sarvam.ai/speech-to-text \
    -H @"$WORK/speech.header" -F model=saaras:v4 -F mode=transcribe -F language_code=en-IN \
    -F "file=@$WORK/silence.wav;type=audio/wav")" || true
  case "$answer" in
    200) echo "  It works." ;;
    401|403) echo "Sarvam refused that key. Copy it again from dashboard.sarvam.ai. Nothing was changed."; exit 1 ;;
    402) echo "The key is right, but the Sarvam account has no credit left. Add some, then run this again. Nothing was changed."; exit 1 ;;
    *) speech_puzzle Sarvam "$answer" ;;
  esac
  save_speech_key SARVAM_API_KEY
}

azure_speech() {
  local region="${AZURE_SPEECH_REGION:-}"
  [ -n "$region" ] || read -rp "Azure region of the Speech resource [centralindia]: " region || true
  # "Central India" as the portal shows it -> centralindia
  region="$(printf '%s' "${region:-centralindia}" | tr -d '[:space:]' | tr 'A-Z' 'a-z')"
  [[ "$region" =~ ^[a-z0-9]+$ ]] || { echo "That isn't an Azure region. Nothing was changed."; exit 1; }

  ask_speech_key "Azure Speech"
  speech_header Ocp-Apim-Subscription-Key
  local answer
  answer="$(curl -sS --max-time 30 -o "$WORK/speech.json" -w '%{http_code}' \
    "https://${region}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1?language=ta-IN" \
    -H @"$WORK/speech.header" -H 'Content-Type: audio/wav; codecs=audio/pcm; samplerate=16000' \
    -H 'Accept: application/json' --data-binary "@$WORK/silence.wav")" || true
  case "$answer" in
    200) echo "  It works." ;;
    401) echo "Azure refused that key for ${region}. Copy KEY 1 again, and check the region next to it. Nothing was changed."; exit 1 ;;
    403|429) echo "Azure knows the key but is refusing requests, usually because this month's free hours are used up. Nothing was changed."; exit 1 ;;
    *) speech_puzzle Azure "$answer" ;;
  esac
  save_speech_key AZURE_SPEECH_KEY "AZURE_SPEECH_REGION=${region}"
}

speech_puzzle() {  # speech_puzzle NAME HTTP_CODE
  echo "$1 answered ${2:-nothing}. Nothing was changed. Its answer:"
  head -c 400 "$WORK/speech.json" 2>/dev/null; echo
  exit 1
}

build_websites() {
  say "Building the customer app and the admin portal"
  npm run build
  # The portal must never forward to itself (docs/ADMIN-PORTAL.md)
  VITE_ADMIN_PORTAL_URL= npm run build:admin
}

frontend() {
  [ -f .env.production ] || { echo "No .env.production. Copy .env.example to it and fill in the VITE_ values; VITE_BACKEND_URL is the API address from the backend step."; exit 1; }

  local url; url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)' 2>/dev/null || true)"
  if [ -n "$url" ] && ! grep -q "^VITE_BACKEND_URL=${url}/\?\$" .env.production; then
    echo "Warning: .env.production's VITE_BACKEND_URL is not ${url}"
  fi

  local fb=(npx -y "$FIREBASE_TOOLS")

  npm ci
  build_websites

  say "Firebase Hosting sites"
  ensure_firebase
  "${fb[@]}" hosting:sites:get "$ADMIN_SITE" --project "$PROJECT_ID" >/dev/null 2>&1 \
    || "${fb[@]}" hosting:sites:create "$ADMIN_SITE" --project "$PROJECT_ID"
  "${fb[@]}" target:apply hosting app "$PROJECT_ID" --project "$PROJECT_ID" >/dev/null
  "${fb[@]}" target:apply hosting admin "$ADMIN_SITE" --project "$PROJECT_ID" >/dev/null

  say "Deploying"
  "${fb[@]}" deploy --only hosting --project "$PROJECT_ID"

  # Automatic deploys build with a saved copy of these settings
  if gc secrets describe "$WEB_SECRET" >/dev/null 2>&1; then
    store_secret "$WEB_SECRET" .env.production "$DEPLOY_SA"
  fi

  cat <<EOF

Customer app:  https://${PROJECT_ID}.web.app
Admin portal:  https://${ADMIN_SITE}.web.app

Add both to ALLOWED_ORIGINS in ${ENV_FILE} and run the secrets and backend
steps again, and add both to Firebase Authentication -> Settings ->
Authorized domains of the project your app signs in with.
EOF
}

# --------------------------------------------------------------------------
# Alerts: emails when the API stops answering, and when costs grow
# --------------------------------------------------------------------------
alerts() {
  say "Turning on the monitoring and budget APIs"
  gc services enable monitoring.googleapis.com cloudbilling.googleapis.com billingbudgets.googleapis.com

  local emails="${ALERT_EMAIL:-$(gcloud config get-value account 2>/dev/null)}" email channel channels=""
  case "$emails" in *@*) ;; *) echo "Set ALERT_EMAIL to the address the alerts should go to."; exit 1 ;; esac
  for email in ${emails//,/ }; do
    channel="$(alert_channel "$email")"
    channels+="${channels:+,}${channel}"
  done

  say "Downtime alert"
  local before; before="$(down_policy)"
  watch_api "$channels"

  say "Monthly budget"
  budget "$channels"

  echo
  echo "Alerts are on."
  # Without ALERT_EMAIL, running this again leaves the recipients as they were
  if [ -z "$before" ] || [ -n "${ALERT_EMAIL:-}" ]; then
    echo "Google emails ${emails} when the API is down, and when costs grow."
  fi
  echo "See them at https://console.cloud.google.com/monitoring/alerting?project=${PROJECT_ID}"
  echo "and https://console.cloud.google.com/billing/budgets?project=${PROJECT_ID}"
}

alert_channel() {  # alert_channel EMAIL: prints the channel's name, making it if needed
  local list name
  list="$(gc beta monitoring channels list --format 'value(name,type,labels.email_address)')" || return 1
  name="$(awk -F'\t' -v e="$1" '$2 == "email" && $3 == e && !n++ {print $1}' <<<"$list")"
  [ -n "$name" ] || name="$(gc beta monitoring channels create --type email \
    --display-name "GigEzee alerts" --channel-labels "email_address=$1" --format 'value(name)')" || return 1
  echo "$name"
}

down_policy() {  # prints the downtime alert's name; empty before the alerts step
  local list
  list="$(gc monitoring policies list --format 'value(name,displayName)' 2>/dev/null)" || return 1
  awk -F'\t' -v d="$DOWN_POLICY" '$2 == d && !n++ {print $1}' <<<"$list"
}

uptime_checks() {  # prints NAME<tab>HOST for each check this script made
  local list
  list="$(gc monitoring uptime list-configs --format 'value(name,displayName,monitoredResource.labels.host)')" || return 1
  awk -F'\t' -v d="$UPTIME_CHECK" '$2 == d {print $1 "\t" $3}' <<<"$list"
}

follow_api() {  # after a deploy: does nothing until the alerts step has been run
  local on; on="$(gc services list --enabled --format 'value(config.name)')" || return 1
  grep -qx monitoring.googleapis.com <<<"$on" || return 0
  local policy; policy="$(down_policy)" || return 1
  [ -n "$policy" ] || return 0
  say "Pointing the downtime alert at this address"
  watch_api ""
}

watch_api() {  # watch_api CHANNELS: check the API's current address, and alert on it
  # Called from `||`, where set -e is off: check each step by hand
  local url host checks check policy old to="$1"
  url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')" || return 1
  host="${url#https://}"
  [ -n "$host" ] || { echo "The API has no address yet; run the backend step first."; return 1; }

  # /health/ready also asks the database, so a database outage counts too.
  # Three places a minute is about 130,000 checks a month; 1 million are free.
  checks="$(uptime_checks)" || return 1
  if ! cut -f2 <<<"$checks" | grep -qxF "$host"; then
    gc monitoring uptime create "$UPTIME_CHECK" \
      --resource-type uptime-url --resource-labels "host=${host},project_id=${PROJECT_ID}" \
      --protocol https --port 443 --path /health/ready --validate-ssl true \
      --period 1 --timeout 10 --regions asia-pacific,europe,usa-oregon >/dev/null || return 1
    checks="$(uptime_checks)" || return 1
  fi
  check="$(awk -F'\t' -v h="$host" '$2 == h && !n++ {print $1}' <<<"$checks")"
  [ -n "$check" ] || { echo "The uptime check for ${host} was not found."; return 1; }

  # Down means at least two of the three places get no good answer for 3
  # minutes, so one slow reply doesn't send an email
  cat > "$WORK/policy.json" <<JSON
{
  "displayName": "${DOWN_POLICY}",
  "combiner": "OR",
  "documentation": {
    "mimeType": "text/markdown",
    "content": "The GigEzee API or its database is not answering, so the apps and websites won't work.\n\nLogs: https://console.cloud.google.com/run?project=${PROJECT_ID}"
  },
  "conditions": [{
    "displayName": "https://${host}/health/ready is failing",
    "conditionThreshold": {
      "filter": "metric.type=\"monitoring.googleapis.com/uptime_check/check_passed\" AND metric.label.check_id=\"${check##*/}\" AND resource.type=\"uptime_url\"",
      "aggregations": [{
        "alignmentPeriod": "1200s",
        "perSeriesAligner": "ALIGN_NEXT_OLDER",
        "crossSeriesReducer": "REDUCE_COUNT_FALSE",
        "groupByFields": ["resource.label.*"]
      }],
      "comparison": "COMPARISON_GT",
      "thresholdValue": 1,
      "duration": "180s",
      "trigger": {"count": 1}
    }
  }]
}
JSON
  policy="$(down_policy)" || return 1
  if [ -n "$policy" ]; then
    # The update replaces the whole alert, so pass on who it emails now,
    # unless a new address was asked for
    if [ -z "$to" ] || [ -z "${ALERT_EMAIL:-}" ]; then
      to="$(gc monitoring policies describe "$policy" --format 'value(notificationChannels.list(separator=","))')" || return 1
    fi
    gc monitoring policies update "$policy" --policy-from-file "$WORK/policy.json" \
      ${to:+--set-notification-channels "$to"} >/dev/null || return 1
  else
    gc monitoring policies create --policy-from-file "$WORK/policy.json" --notification-channels "$to" >/dev/null || return 1
  fi

  # Checks on addresses the API has left, now that no alert uses them
  while read -r old; do
    [ -z "$old" ] || gc monitoring uptime delete "$old" >/dev/null || return 1
  done < <(awk -F'\t' -v c="$check" '$1 != c {print $1}' <<<"$checks")
  echo "  Checking https://${host}/health/ready every minute"
}

budget() {  # budget CHANNELS
  local account list name
  account="$(gcloud billing projects describe "$PROJECT_ID" --format 'value(billingAccountName)')"
  account="${account#billingAccounts/}"
  [ -n "$account" ] || { echo "${PROJECT_ID} has no billing account, so there is nothing to budget."; return 1; }

  list="$(gc billing budgets list --billing-account "$account" --format 'value(name,displayName)')"
  name="$(awk -F'\t' -v d="$BUDGET_NAME" '$2 == d && !n++ {print $1}' <<<"$list")"

  if [ -z "$name" ]; then
    # Credits are left out: with them, the free trial would make the cost
    # look like zero until the day it ends. The channels replace Google's
    # own emails to the billing admins, which would arrive as duplicates.
    gc billing budgets create --billing-account "$account" --display-name "$BUDGET_NAME" \
      --budget-amount "${BUDGET_AMOUNT:-8000INR}" --calendar-period month \
      --filter-projects "projects/${PROJECT_ID}" \
      --credit-types-treatment exclude-all-credits \
      --threshold-rule percent=0.5 --threshold-rule percent=0.9 --threshold-rule percent=1.0 \
      --threshold-rule percent=1.0,basis=forecasted-spend \
      --notifications-rule-monitoring-notification-channels "$1" \
      --disable-default-iam-recipients >/dev/null
    echo "  ${BUDGET_AMOUNT:-8000INR} a month"
    return 0
  fi

  # Running this again only changes what was asked for
  local change=()
  [ -z "${BUDGET_AMOUNT:-}" ] || change+=(--budget-amount "$BUDGET_AMOUNT")
  [ -z "${ALERT_EMAIL:-}" ] || change+=(--notifications-rule-monitoring-notification-channels "$1")
  if [ "${#change[@]}" -gt 0 ]; then
    gc billing budgets update "$name" "${change[@]}" >/dev/null
    echo "  Updated"
  else
    echo "  Already set up"
  fi
}

# --------------------------------------------------------------------------
# Costs and trial credit in the admin portal (backend/app/cloud_spending.py)
# --------------------------------------------------------------------------
spending() {
  say "Turning on BigQuery"
  gc services enable bigquery.googleapis.com

  # In the US on purpose: only there (and in the EU) does Google also fill in
  # the costs since the start of last month. It holds costs, no customer data.
  say "A place for Google to put the costs"
  local bq=(bq --headless --quiet --project_id "$PROJECT_ID" --location US)
  retry "${bq[@]}" mk --force --dataset \
    --description "Google Cloud costs, written by Google's billing export" "${PROJECT_ID}:${BILLING_DATASET}"

  # The API may read this one dataset and run queries, nothing else
  say "Letting the API read them"
  retry "${bq[@]}" query --use_legacy_sql=false \
    "GRANT \`roles/bigquery.dataViewer\` ON SCHEMA \`${PROJECT_ID}.${BILLING_DATASET}\` TO 'serviceAccount:${API_SA}'" >/dev/null
  gc projects add-iam-policy-binding "$PROJECT_ID" \
    --member "serviceAccount:$API_SA" --role roles/bigquery.jobUser --condition None >/dev/null

  cat <<MSG

Almost done. Google only lets you switch on the export by hand:
  1. Open https://console.cloud.google.com/billing/export and pick your
     billing account if it asks.
  2. On the "BigQuery export" tab, under "Standard usage cost", click
     "Edit settings".
  3. Project: ${PROJECT_ID}. Dataset: ${BILLING_DATASET}. Click Save.

The first costs show in the admin portal after a few hours, under
"Google Cloud Spending". Older ones can take up to 5 days.
MSG
}

# --------------------------------------------------------------------------
# Moving the database from Supabase to Cloud SQL
# --------------------------------------------------------------------------
db_connection_name() { echo "${PROJECT_ID}:${DB_REGION}:${DB_INSTANCE}"; }

need_supabase() {
  [ -z "$CONNECTION" ] || { echo "$ENV_FILE already points at Cloud SQL (${CONNECTION}), so the data has been moved."
    echo "If switch-db stopped before the API was back, run these: secrets, backend, backup."; exit 1; }
}

need_cloudsql_secret() {
  gc secrets describe "$CLOUDSQL_SECRET" >/dev/null 2>&1 \
    || { echo "No Cloud SQL database yet. Run: bash deploy/gcp/deploy.sh database"; exit 1; }
}

database() {
  say "Turning on the Cloud SQL API"
  gc services enable sqladmin.googleapis.com

  if gc sql instances describe "$DB_INSTANCE" >/dev/null 2>&1; then
    local at; at="$(gc sql instances describe "$DB_INSTANCE" --format 'value(region)')"
    [ "$at" = "$DB_REGION" ] || { echo "$DB_INSTANCE already exists in ${at}, not ${DB_REGION}. Set DB_REGION=${at}, or delete it first."; exit 1; }
    say "Cloud SQL ${DB_INSTANCE} already exists"
  else
    say "Creating Cloud SQL ${DB_INSTANCE} (${DB_TIER}, ${DB_REGION}). This takes about 10 minutes, and billing starts now"
    # The public address accepts nobody: no networks are authorised, so the
    # only way in is Google's own proxy, which checks IAM
    gc sql instances create "$DB_INSTANCE" \
      --database-version POSTGRES_17 --edition enterprise \
      --tier "$DB_TIER" --region "$DB_REGION" --availability-type zonal \
      --storage-type SSD --storage-size 10GB --storage-auto-increase \
      --ssl-mode ENCRYPTED_ONLY \
      --backup-start-time 20:30 --retained-backups-count 7 \
      --enable-point-in-time-recovery --retained-transaction-log-days 7 \
      --deletion-protection --timeout unlimited
  fi

  say "Database and user"
  gc sql databases describe "$DB_NAME" --instance "$DB_INSTANCE" >/dev/null 2>&1 \
    || gc sql databases create "$DB_NAME" --instance "$DB_INSTANCE"

  # The password is made here and only ever kept in Secret Manager. The
  # flags file keeps it off the command line.
  if ! gc secrets describe "$CLOUDSQL_SECRET" >/dev/null 2>&1; then
    local password; password="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
    (umask 077
     printf -- '--password: "%s"\n' "$password" > "$WORK/user.yaml"
     printf 'postgresql://%s:%s@/%s?host=/cloudsql/%s' "$DB_USER" "$password" "$DB_NAME" "$(db_connection_name)" > "$WORK/cloudsql-url")
    if gc sql users list --instance "$DB_INSTANCE" --format 'value(name)' | grep -qx "$DB_USER"; then
      gc sql users set-password "$DB_USER" --instance "$DB_INSTANCE" --flags-file "$WORK/user.yaml" >/dev/null
    else
      gc sql users create "$DB_USER" --instance "$DB_INSTANCE" --flags-file "$WORK/user.yaml" >/dev/null
    fi
    store_secret "$CLOUDSQL_SECRET" "$WORK/cloudsql-url" "$BACKUP_SA"
  fi

  say "Letting the API and the backup job connect"
  local sa
  for sa in "$API_SA" "$BACKUP_SA"; do
    retry gc projects add-iam-policy-binding "$PROJECT_ID" \
      --member "serviceAccount:$sa" --role roles/cloudsql.client --condition None >/dev/null
  done

  echo
  echo "The database is ready. The app still uses Supabase."
  echo "Next, a practice copy: bash deploy/gcp/deploy.sh copy-db"
}

move_job() {  # move_job trial|final|unfreeze; needs IMAGE and TAG
  # Called from `if` and `||`, where set -e is off: check each step by hand.
  # Runs as the backup account, which may already read the database
  gc run jobs deploy "$MOVE_JOB" \
    --image "${IMAGE}:${TAG}" --region "$DB_REGION" \
    --service-account "$BACKUP_SA" \
    --command python --args "scripts/move_database.py,$1" \
    --set-secrets "SOURCE_DATABASE_URL=${SUPABASE_SECRET}:latest,TARGET_DATABASE_URL=${CLOUDSQL_SECRET}:latest" \
    --set-cloudsql-instances "$(db_connection_name)" \
    --cpu 1 --memory 2Gi --task-timeout 60m --max-retries 0 || return 1

  run_job "$MOVE_JOB" "$DB_REGION"
}

run_job() {  # run_job NAME REGION: run it, show what it printed, pass on whether it worked
  local ok=0
  gc run jobs execute "$1" --region "$2" --wait || ok=1

  # Logs can take a moment to arrive
  sleep 10
  local execution; execution="$(gc run jobs executions list --job "$1" --region "$2" --limit 1 --format 'value(metadata.name)' || true)"
  gc logging read "resource.type=cloud_run_job AND labels.\"run.googleapis.com/execution_name\"=\"${execution##*/}\"" \
    --limit 200 --order asc --format 'value(textPayload)' || true
  return "$ok"
}

prepare_move() {
  need_supabase
  need_cloudsql_secret
  split_env
  # Images and jobs go next to the new database
  use_region "$DB_REGION"
  setup
  store_secret "$SUPABASE_SECRET" "$WORK/env/secrets/DATABASE_URL" "$BACKUP_SA"
  build_image
}

copy_db() {
  prepare_move
  say "Practice copy, Supabase -> Cloud SQL (Supabase is only read)"
  move_job trial || { echo; echo "The practice copy failed. The app is not affected. Send the lines above for help."; exit 1; }
  echo
  echo "The practice copy worked. When you're ready for the real move: bash deploy/gcp/deploy.sh switch-db"
}

switch_db() {
  prepare_move
  local old_region="$SUPABASE_REGION"

  say "Moving the data. Bookings and sign-ups pause from here until the API is back, about 10 minutes"
  if ! move_job final; then
    echo
    echo "The move did not finish. The API was not switched, and still uses Supabase."
    echo "Send the lines above for help before trying again."
    exit 1
  fi

  say "Pointing the API at Cloud SQL"
  (umask 077; gc secrets versions access latest --secret "$CLOUDSQL_SECRET" > "$WORK/cloudsql-url")
  python3 -I deploy/gcp/switch_env.py to-cloudsql "$ENV_FILE" "$WORK/cloudsql-url"
  CONNECTION="$(env_connection)"

  # The old nightly backup would push the new database's backups out of the
  # shared bucket with copies of Supabase
  [ "$old_region" = "$DB_REGION" ] \
    || gc scheduler jobs pause gigezee-daily-backup --location "$old_region" >/dev/null 2>&1 || true

  secrets
  backend
  if [ -e "$WORK/env/backup/GIGEZEE_BACKUP_KEY" ]; then backup; else echo "No GIGEZEE_BACKUP_KEY, so the daily backup was not moved."; fi

  local url; url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')"
  if [ -f .env.production ]; then
    sed -i "s#^VITE_BACKEND_URL=.*#VITE_BACKEND_URL=${url}#" .env.production
    echo "VITE_BACKEND_URL in .env.production is now ${url}"
  fi

  cat <<MSG

The API now uses Cloud SQL: ${url}
Now update everything that calls the API (docs/MOVE-TO-CLOUD-SQL.md, step 5),
starting with the websites: bash deploy/gcp/deploy.sh frontend
MSG
}

retire_old() {
  [ -n "$CONNECTION" ] || { echo "The app still uses Supabase. Run switch-db first."; exit 1; }
  if [ "$REGION" = "$SUPABASE_REGION" ]; then echo "The API never changed region, so there is nothing to remove."; return 0; fi

  say "Checking the new API first"
  curl -fsS "$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')/health/ready" && echo

  say "Removing the API and backup job left in ${SUPABASE_REGION} (the backups themselves are kept)"
  gc run services delete "$SERVICE" --region "$SUPABASE_REGION" || true
  gc scheduler jobs delete gigezee-daily-backup --location "$SUPABASE_REGION" || true
  gc run jobs delete "$BACKUP_JOB" --region "$SUPABASE_REGION" || true
}

switch_back() {
  [ -n "$CONNECTION" ] || { echo "$ENV_FILE already points at Supabase."; exit 1; }
  echo "This puts the app back on Supabase. Anything saved since switch-db stays"
  echo "in Cloud SQL and will NOT be copied back."
  local answer; read -r -p "Type SUPABASE to go ahead: " answer
  [ "$answer" = SUPABASE ] || { echo "Nothing was changed."; exit 1; }

  local new_region="$REGION"
  # Stop the API on Cloud SQL first, so two never run at once
  [ "$new_region" = "$SUPABASE_REGION" ] || gc run services delete "$SERVICE" --region "$new_region" || true

  say "Letting Supabase take changes again"
  TAG="$(gc run jobs describe "$MOVE_JOB" --region "$DB_REGION" --format 'value(spec.template.spec.template.spec.containers[0].image)')"
  TAG="${TAG##*:}"
  use_region "$DB_REGION"
  move_job unfreeze

  python3 -I deploy/gcp/switch_env.py to-supabase "$ENV_FILE"
  CONNECTION=""
  use_region "$SUPABASE_REGION"
  secrets
  backend
  gc scheduler jobs pause gigezee-daily-backup --location "$new_region" >/dev/null 2>&1 || true
  if [ -e "$WORK/env/backup/GIGEZEE_BACKUP_KEY" ]; then backup; fi
  gc scheduler jobs resume gigezee-daily-backup --location "$SUPABASE_REGION" >/dev/null 2>&1 || true

  echo "Set VITE_BACKEND_URL in .env.production to the address above and run the frontend step."
}

# --------------------------------------------------------------------------
# Moving profile photos and job evidence from Supabase to Cloud Storage
# --------------------------------------------------------------------------
buckets() {
  say "Storage buckets in ${DB_REGION}"
  gc services enable storage.googleapis.com iamcredentials.googleapis.com

  # Profile photos can be opened by anyone with the link, as on Supabase
  gc storage buckets describe "gs://${PHOTOS_BUCKET}" >/dev/null 2>&1 \
    || gc storage buckets create "gs://${PHOTOS_BUCKET}" --location "$DB_REGION" \
         --uniform-bucket-level-access --no-public-access-prevention
  # legacyObjectReader opens a file but, unlike objectViewer, can't list them
  gc storage buckets add-iam-policy-binding "gs://${PHOTOS_BUCKET}" \
    --member allUsers --role roles/storage.legacyObjectReader >/dev/null

  # Evidence is private: Google refuses to make any of it public
  gc storage buckets describe "gs://${EVIDENCE_BUCKET}" >/dev/null 2>&1 \
    || gc storage buckets create "gs://${EVIDENCE_BUCKET}" --location "$DB_REGION" \
         --uniform-bucket-level-access --public-access-prevention

  # Big videos come straight from the app with a link made for that one
  # file. The link is the permission, so any site may use one. Uploads never
  # added to a job are deleted after a day. No soft delete: replaced uploads
  # would pile up (and be billed) for a week, and the retention purge should
  # really delete.
  printf '[{"origin":["*"],"method":["PUT"],"responseHeader":["Content-Type","x-goog-content-length-range","x-goog-meta-upload-id"],"maxAgeSeconds":3600}]' > "$WORK/cors.json"
  printf '{"rule":[{"action":{"type":"Delete"},"condition":{"age":1,"matchesPrefix":["incoming/"]}}]}' > "$WORK/incoming.json"
  gc storage buckets update "gs://${EVIDENCE_BUCKET}" \
    --cors-file "$WORK/cors.json" --lifecycle-file "$WORK/incoming.json" --clear-soft-delete >/dev/null

  local bucket
  for bucket in "$PHOTOS_BUCKET" "$EVIDENCE_BUCKET"; do
    gc storage buckets add-iam-policy-binding "gs://${bucket}" \
      --member "serviceAccount:$API_SA" --role roles/storage.objectUser >/dev/null
  done
  # Lets the API sign its own short-lived links, so there is no key file
  gc iam service-accounts add-iam-policy-binding "$API_SA" \
    --member "serviceAccount:$API_SA" --role roles/iam.serviceAccountTokenCreator >/dev/null
}

files_job() {  # files_job check-access|copy; needs split_env and build_image first
  # Called from `if`, where set -e is off: check each step by hand
  gc run jobs deploy "$FILES_JOB" \
    --image "${IMAGE}:${TAG}" --region "$REGION" \
    --service-account "$API_SA" \
    --command python --args "scripts/move_files.py,$1,${PHOTOS_BUCKET},${EVIDENCE_BUCKET}" \
    --env-vars-file "$WORK/env/env.yaml" \
    --set-secrets "DATABASE_URL=$(secret_name DATABASE_URL):latest,SUPABASE_SERVICE_ROLE_KEY=$(secret_name SUPABASE_SERVICE_ROLE_KEY):latest" \
    --set-cloudsql-instances "$CONNECTION" \
    --cpu 1 --memory 1Gi --task-timeout 3h --max-retries 0 || return 1

  run_job "$FILES_JOB" "$REGION"
}

move_files() {
  # Before switch-db the old Render server shares this database, and it
  # can't open files that are on Google
  [ -n "$CONNECTION" ] || { echo "Move the database first (bash deploy/gcp/deploy.sh switch-db), then run this again. Nothing was changed."; exit 1; }

  local url; url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)' 2>/dev/null || true)"
  if [ -z "$url" ] || ! curl -fsS "$url/health/ready" >/dev/null; then
    echo "The API in ${REGION} isn't answering, so switch-db may not have finished. Nothing was changed."
    echo "Run these, then try again: secrets, backend, backup."
    exit 1
  fi

  split_env
  if [ ! -e "$WORK/env/secrets/SUPABASE_SERVICE_ROLE_KEY" ] || ! grep -q '^"SUPABASE_URL"' "$WORK/env/env.yaml"; then
    echo "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be in $ENV_FILE: the stored files are read with them."
    exit 1
  fi

  buckets
  secrets
  build_image

  say "Checking that the API can use the buckets (new permissions can take a few minutes)"
  if ! files_job check-access; then
    echo
    echo "The check failed. Photos and evidence stay where they are now, and the app is not affected. Send the lines above for help."
    exit 1
  fi

  # New files first, so nothing lands on Supabase behind the copy's back
  say "Sending new photos and evidence to Google"
  python3 -I deploy/gcp/switch_env.py set "$ENV_FILE" \
    "GCS_PHOTOS_BUCKET=${PHOTOS_BUCKET}" "GCS_EVIDENCE_BUCKET=${EVIDENCE_BUCKET}"
  split_env
  deploy_api

  say "Copying the files already stored (Supabase keeps its copies)"
  if ! files_job copy; then
    echo
    echo "Some files were not copied. They still open from Supabase, and new files go to Google."
    echo "Send the lines above for help. This step can be run again at any time."
    exit 1
  fi

  cat <<MSG

Profile photos and evidence are on Google. Keep Supabase for now
(docs/MOVE-FILES-TO-CLOUD-STORAGE.md says when it can go).
So that videos over 32 MB work, update the websites too:
  bash deploy/gcp/deploy.sh frontend
MSG
}

# --------------------------------------------------------------------------
# Automatic deploys from GitHub (docs/AUTO-DEPLOY.md)
# --------------------------------------------------------------------------
auto_deploy() {
  # A deploy during the move would put the API back in the middle of it
  [ -n "$CONNECTION" ] || { echo "Move the database first (bash deploy/gcp/deploy.sh switch-db), then run this again. Nothing was changed."; exit 1; }

  local url; url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)' 2>/dev/null || true)"
  if [ -z "$url" ] || ! curl -fsS "$url/health/ready" >/dev/null; then
    echo "The API in ${REGION} isn't answering, so switch-db may not have finished. Nothing was changed."
    exit 1
  fi

  # Every merge will publish the websites with these settings, so they must
  # name this API. Cloud Run gives a service two addresses; both work.
  [ -f .env.production ] || { echo "No .env.production. Run the frontend step first. Nothing was changed."; exit 1; }
  local api addresses
  api="$(sed -n 's#^VITE_BACKEND_URL=\(https://[^/[:space:]]*\)/\{0,1\}[[:space:]]*$#\1#p' .env.production | tail -n 1)"
  addresses="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(metadata.annotations."run.googleapis.com/urls")' 2>/dev/null || true)"
  if [ -z "$api" ] || ! grep -qF "\"${api}\"" <<<"\"${url}\" ${addresses}"; then
    echo "VITE_BACKEND_URL in .env.production is not this API. Set it to ${url}, then run the frontend step and this one. Nothing was changed."
    exit 1
  fi

  say "Turning on the sign-in APIs"
  gc services enable iam.googleapis.com iamcredentials.googleapis.com \
    sts.googleapis.com cloudresourcemanager.googleapis.com

  say "The account GitHub deploys with"
  gc iam service-accounts describe "$DEPLOY_SA" >/dev/null 2>&1 \
    || gc iam service-accounts create gigezee-deploy --display-name "GigEzee deploys from GitHub"

  # Only what a deploy needs: push an image, update this one service (which
  # runs as the API's account), and publish the websites
  retry gc artifacts repositories add-iam-policy-binding "$AR_REPO" --location "$REGION" \
    --member "serviceAccount:$DEPLOY_SA" --role roles/artifactregistry.writer >/dev/null
  retry gc run services add-iam-policy-binding "$SERVICE" --region "$REGION" \
    --member "serviceAccount:$DEPLOY_SA" --role roles/run.developer >/dev/null
  retry gc iam service-accounts add-iam-policy-binding "$API_SA" \
    --member "serviceAccount:$DEPLOY_SA" --role roles/iam.serviceAccountUser >/dev/null
  local role
  for role in roles/firebasehosting.admin roles/serviceusage.serviceUsageConsumer; do
    retry gc projects add-iam-policy-binding "$PROJECT_ID" \
      --member "serviceAccount:$DEPLOY_SA" --role "$role" --condition None >/dev/null
  done

  say "Website settings for GitHub's builds"
  store_secret "$WEB_SECRET" .env.production "$DEPLOY_SA"

  # GitHub proves which repository and branch is running, and Google swaps
  # that for a short-lived token, so there is no key to store or leak. Pull
  # requests, other branches and other repositories are refused.
  say "Letting the main branch on GitHub sign in"
  local pool=(--location global --workload-identity-pool "$GITHUB_POOL") verb=create-oidc
  gc iam workload-identity-pools describe "$GITHUB_POOL" --location global >/dev/null 2>&1 \
    || gc iam workload-identity-pools create "$GITHUB_POOL" --location global --display-name "GitHub Actions"

  local number; number="$(gc projects describe "$PROJECT_ID" --format 'value(projectNumber)')"
  retry gc iam service-accounts add-iam-policy-binding "$DEPLOY_SA" --role roles/iam.workloadIdentityUser \
    --member "principalSet://iam.googleapis.com/projects/${number}/locations/global/workloadIdentityPools/${GITHUB_POOL}/attribute.repository_id/${GITHUB_REPO_ID}" >/dev/null

  # Last, because this is what turns automatic deploys on
  gc iam workload-identity-pools providers describe "$GITHUB_PROVIDER" "${pool[@]}" >/dev/null 2>&1 && verb=update-oidc
  gc iam workload-identity-pools providers "$verb" "$GITHUB_PROVIDER" "${pool[@]}" \
    --issuer-uri https://token.actions.githubusercontent.com \
    --attribute-mapping "google.subject=assertion.sub,attribute.repository_id=assertion.repository_id" \
    --attribute-condition "assertion.repository_id == '${GITHUB_REPO_ID}' && assertion.ref == 'refs/heads/main' && assertion.event_name in ['push', 'workflow_dispatch']"

  cat <<MSG

AUTOMATIC DEPLOYS ARE ON. Wait 5 minutes for Google to apply the permissions,
then start the first one: open
https://github.com/Mrityun-G/GigEzee/actions/workflows/deploy.yml
and click "Run workflow". After that, every merge to main deploys by itself.
MSG
}

ci_api() {  # run by .github/workflows/deploy.yml, not by hand
  # Changes only the code: settings, secrets and size stay as deploy_api left them
  local now url
  now="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(spec.template.spec.containers[0].image)')"
  url="$(gc run services describe "$SERVICE" --region "$REGION" --format 'value(status.url)')"
  [ -n "$now" ] && [ -n "$url" ] || { echo "No ${SERVICE} in ${REGION}."; exit 1; }

  # Named after the contents of backend/, so a change elsewhere doesn't
  # restart the API
  local tree; tree="$(git rev-parse HEAD:backend)"
  local next="${IMAGE}:src-${tree:0:16}"
  if [ "$now" = "$next" ]; then say "The API already runs this code"; return 0; fi

  say "Building ${next}"
  gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet
  docker build -t "$next" backend
  docker push "$next"

  # If the new code can't start, Cloud Run leaves the old one running
  say "Updating the API"
  gc run services update "$SERVICE" --region "$REGION" --image "$next"

  if api_ready "$url"; then say "The API is up"; return 0; fi
  say "The API started but isn't healthy. Putting the previous code back"
  gc run services update "$SERVICE" --region "$REGION" --image "$now"
  if api_ready "$url"; then echo "The previous code is running again."; else echo "Still not healthy, so the cause may be the database or a setting, not this change."; fi
  exit 1
}

api_ready() {  # api_ready URL: true once it answers, false after about a minute
  local i
  for i in 1 2 3 4 5 6 7 8 9 10; do
    curl -fsS --max-time 10 "$1/health/ready" >/dev/null && return 0
    sleep "${READY_WAIT:-6}"
  done
  return 1
}

ci_websites() {  # run by .github/workflows/deploy.yml, after npm ci
  (umask 077; gc secrets versions access latest --secret "$WEB_SECRET" > .env.production)
  build_websites
  say "Deploying"
  npx -y "$FIREBASE_TOOLS" deploy --only hosting --project "$PROJECT_ID" --non-interactive
}

case "${1:-}" in
  setup|secrets|backend|backup|frontend|alerts|spending|maps|sarvam|database) "$1" ;;
  azure-speech) azure_speech ;;
  copy-db) copy_db ;;
  switch-db) switch_db ;;
  retire-old) retire_old ;;
  switch-back) switch_back ;;
  move-files) move_files ;;
  auto-deploy) auto_deploy ;;
  ci-api) ci_api ;;
  ci-websites) ci_websites ;;
  all) setup; secrets; backend; backup; frontend; alerts ;;
  *) sed -n '2,41p' "$0"; exit 1 ;;
esac
