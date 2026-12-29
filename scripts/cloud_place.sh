#!/usr/bin/env bash
# Places one version of the Web service in one environment, or puts an earlier one back, part by part
# (docs/drafts/cloud-migration/units-operations.md, W20-2; runbooks.md, 1 and 6). Usage: cloud_place.sh <part> <commit>
#
#   fetch           the images' names, the screens and the files of the commit, kept in $CLOUD_FOLDER/<commit>
#   database        the two jobs get the new image; the database is brought to this version and tried
#   api             the new API starts without requests, then gets all of them
#   containers      the analysis containers
#   relay           staging only: the sign-in service
#   front-settings  only writes the settings of the entry
#   front           the entry and the screens: tried while nobody gets them, then given to everyone
#   check           from outside: the screens and the API answer, and nobody reaches the API directly
#   api-kept        gives all requests to the API of this commit that is still there
#   back            front, containers, api-kept, and the two jobs. No job runs, and the database stays as it is
#
# .github/workflows/cloud-place.yml runs the parts in this order and names the values that each needs. By hand they come from the
# environment as well. The log of a release is public: nothing that a maker's tool says is shown, because it can name accounts,
# addresses and people. What went wrong is one line on the standard error. The makers' consoles say more.
set -euo pipefail
exec 3>&2 > /dev/null 2>&1

part=${1:-} commit=${2:-} step="usage: cloud_place.sh <part> <commit>"
code=0 made=$(mktemp -d) # settings with the names of accounts, for this user alone
trap 'code=$?; rm -rf "$made"; [ "$code" = 0 ] || echo "cloud_place_failed: $part: $step" >&3' EXIT
[ "$#" = 2 ]
[[ $commit =~ ^[0-9a-f]{40}$ ]]

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
REGION=asia-northeast1
folder=${CLOUD_FOLDER:-$HOME/.cache/cytellect-cloud}/$commit
tree=$folder/tree # The files are those of the commit that is placed. The scripts that place it are those beside this one.

say() {
  echo "$*" >&3
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then echo "- $*" >> "$GITHUB_STEP_SUMMARY"; fi
}
need() {
  local name
  for name; do
    if [ -z "${!name:-}" ]; then step="cloud_place_value_missing: $name"; exit 1; fi
  done
}
# These two show only codes and names of settings.
release() { python3 "$ROOT/scripts/cloud_release.py" "$@" 2>&3; }
outside() { python3 "$ROOT/scripts/cloud_check.py" "$@" >&3 2>&3; }
wrangler() { WRANGLER_SEND_METRICS=false node node_modules/wrangler/bin/wrangler.js "$@"; }
image() { cat "$folder/$1/$1.txt"; }

fetch() {
  local name found id
  if [ -e "$folder/complete" ]; then return; fi
  need GITHUB_REPOSITORY
  rm -rf "$folder"
  mkdir -p "$tree"
  chmod 700 "$folder"
  step="the files of the commit"
  git -C "$ROOT" archive "$commit" -- infra scripts services packages engines package.json pnpm-lock.yaml pnpm-workspace.yaml \
    pyproject.toml uv.lock README.md LICENSE | tar -x -C "$tree"
  for name in api screen worker; do
    if [ "$name" = worker ] && [ ! -e "$tree/infra/modal_analysis.py" ]; then continue; fi
    step="the artifact cloud-$commit-$name"
    found=$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/artifacts?name=cloud-$commit-$name&per_page=100" --jq '.artifacts[]')
    id=$(release artifact "cloud-$commit-$name" <<< "$found")
    gh api "repos/$GITHUB_REPOSITORY/actions/artifacts/$id/zip" > "$made/$name.zip"
    python3 -m zipfile -e "$made/$name.zip" "$folder/$name"
  done
  step="what was fetched is this version"
  release fetched "$folder" --commit "$commit"
  step="the tools of the entry and the relay"
  (cd "$tree" && env -u GH_TOKEN pnpm install --frozen-lockfile --filter ./services/app-worker --filter ./services/proposal-worker)
  touch "$folder/complete"
}

job() { # job <migrate or nightly>: its settings, with the image of this version. It does not run.
  need CLOUD_ENVIRONMENT CLOUD_APP_ORIGIN CLOUD_JOBS_ACCOUNT CLOUD_DISPATCH_MODE CLOUD_CPU_CONTAINERS CLOUD_GPU_CONTAINERS
  CLOUD_IMAGE=$(image api) python3 "$tree/scripts/cloud_release.py" render "$tree/infra/cloud/run/$1.json" > "$made/$1.json" 2>&3
  gcloud run jobs replace "$made/$1.json" --region="$REGION"
}
execute() { gcloud run jobs execute cytellect-migrate --region="$REGION" --args="$1" --wait; }

database() {
  local jobs
  step="the job cytellect-migrate as it is now"
  jobs=$(gcloud run jobs list --region="$REGION" --format='value(metadata.name)')
  if grep -qx cytellect-migrate <<< "$jobs"; then
    gcloud run jobs describe cytellect-migrate --region="$REGION" --format=export > "$made/before.yaml"
  fi
  step="the job cytellect-migrate gets the new image"
  job migrate
  step="cytellect cloud migrate, or check: the log of the job cytellect-migrate says why"
  if ! execute cytellect,cloud,migrate || ! execute cytellect,cloud,check,--skip-workers; then
    # A person who stops the analysis (runbooks.md, 9) runs this job: it goes on with the version that people use.
    if [ -e "$made/before.yaml" ]; then gcloud run jobs replace "$made/before.yaml" --region="$REGION"; fi
    exit 1
  fi
  step="the job cytellect-nightly gets the new image"
  job nightly
}

to_api() { gcloud run services update-traffic cytellect-api --region="$REGION" --to-revisions="$1=100"; }

api() {
  local services serving name
  name="cytellect-api-${commit:0:8}-$(date -u +%m%d%H%M%S)"
  need CLOUD_ENVIRONMENT CLOUD_APP_ORIGIN CLOUD_API_ACCOUNT CLOUD_DISPATCH_MODE CLOUD_CPU_CONTAINERS CLOUD_GPU_CONTAINERS
  step="the API that people use now"
  services=$(gcloud run services list --region="$REGION" --format=json)
  serving=$(release serving <<< "$services")
  step="the new API starts, without requests"
  CLOUD_SERVING=$serving CLOUD_REVISION=$name CLOUD_COMMIT=$commit CLOUD_IMAGE=$(image api) \
    python3 "$tree/scripts/cloud_release.py" render "$tree/infra/cloud/run/api.json" > "$made/api.json" 2>&3
  gcloud run services replace "$made/api.json" --region="$REGION"
  step="the new API gets all requests"
  to_api "$name"
}

api_kept() {
  local revisions name
  step="the API that was kept of this commit"
  revisions=$(gcloud run revisions list --service=cytellect-api --region="$REGION" --format=json)
  name=$(release kept "$commit" <<< "$revisions")
  step="the kept API gets all requests"
  to_api "$name"
}

containers() {
  if [ ! -e "$tree/infra/modal_analysis.py" ]; then say "containers: this version has none"; return; fi
  need CLOUD_ENVIRONMENT CLOUD_DISPATCH_MODE CLOUD_CPU_CONTAINERS CLOUD_GPU_CONTAINERS MODAL_TOKEN_ID MODAL_TOKEN_SECRET \
    REGISTRY_USERNAME REGISTRY_PASSWORD
  step="modal deploy"
  (cd "$tree" && CYTELLECT_WORKER_IMAGE=$(image worker) CYTELLECT_CODE_REVISION=$commit CYTELLECT_DISPATCH_MODE=$CLOUD_DISPATCH_MODE \
    CYTELLECT_CPU_CONTAINERS=$CLOUD_CPU_CONTAINERS CYTELLECT_GPU_CONTAINERS=$CLOUD_GPU_CONTAINERS \
    modal deploy --env "$CLOUD_ENVIRONMENT" --tag "$commit" infra/modal_analysis.py)
  if [ "$part" = back ]; then return; fi
  step="cytellect cloud check: the log of the job cytellect-migrate says why"
  execute cytellect,cloud,check
}

relay() {
  need CLOUD_ENVIRONMENT
  # That of production has settings that are not public (docs/proposal-deployment.md).
  if [ "$CLOUD_ENVIRONMENT" != staging ]; then say "relay: only in staging"; return; fi
  need CLOUD_APP_ORIGIN CLOUD_RELAY_DATABASE_ID CLOUD_RELAY_OWNER_EMAIL CLOUD_RELAY_MAIL_FROM CLOUDFLARE_ACCOUNT_ID CLOUDFLARE_API_TOKEN
  cd "$tree/services/proposal-worker"
  step="the settings of the relay"
  python3 "$tree/scripts/cloud_release.py" render wrangler.staging.json > wrangler.generated.json 2>&3
  step="the tables of the sign-in"
  wrangler d1 migrations apply DB --remote --config wrangler.generated.json
  step="the relay"
  wrangler deploy --config wrangler.generated.json
}

front_settings() {
  need CLOUD_ENVIRONMENT
  step="the settings of the entry"
  python3 "$tree/scripts/cloud_release.py" front --environment "$CLOUD_ENVIRONMENT" 2>&3
}

front() {
  local live=${CLOUD_LIVE:-} before new said asked=()
  need CLOUD_ENVIRONMENT CLOUD_APP_ORIGIN CLOUD_API_ORIGIN CLOUD_OBJECT_ORIGIN CLOUDFLARE_ACCOUNT_ID CLOUDFLARE_API_TOKEN
  step="cloud_place_value_invalid: CLOUD_LIVE"
  [ -z "$live" ] || [ "$live" = none ]
  if [ "$part" = back ]; then
    # The API may be what is broken, and comes after the entry. Where the release stopped before the entry, there is nothing to do.
    asked=(--screens)
    if [ -z "$live" ] && outside page --screens --origin "$CLOUD_APP_ORIGIN" --commit "$commit" --tries 1; then
      say "front: this version is there already"
      return
    fi
  fi
  front_settings
  cd "$tree/services/app-worker"
  step="the files of the screens"
  said=$(node scripts/assets.mjs --out "$folder/screen" --dist dist --object-origin "$CLOUD_OBJECT_ORIGIN" --live "${live:-$CLOUD_APP_ORIGIN}" 2>&3)
  say "front: $said"
  step="the entry that people use now"
  said=$(wrangler deployments status --json)
  before=$(release entry-live <<< "$said")
  step="the new entry is uploaded"
  WRANGLER_OUTPUT_FILE_PATH="$made/upload" wrangler versions upload --message "$commit" --var "API_ORIGIN:$CLOUD_API_ORIGIN"
  new=$(release entry-new < "$made/upload")
  step="the new entry gets no requests"
  wrangler versions deploy "$before@100" "$new@0" --yes
  step="the new entry is asked by its number"
  outside page "${asked[@]}" --origin "$CLOUD_APP_ORIGIN" --commit "$commit" --worker-version "$new"
  step="the new entry gets all requests"
  wrangler versions deploy "$new@100" --yes
  # What comes next, and the next release, is to find this version without asking for it.
  step="the new entry answers everyone"
  outside page "${asked[@]}" --origin "$CLOUD_APP_ORIGIN" --commit "$commit" --tries 6
}

check() {
  need CLOUD_APP_ORIGIN CLOUD_API_ORIGIN
  step="the screens and the API answer"
  outside page --origin "$CLOUD_APP_ORIGIN" --commit "$commit"
  step="nobody reaches the API directly"
  outside closed --api "$CLOUD_API_ORIGIN"
}

back() {
  front
  containers
  api_kept
  step="the jobs get the image of this version"
  job migrate
  job nightly
}

# W23 adds `cpu`. A level that this script does not know would let each release fail at its end, and go back.
step="cloud_place_value_invalid: CHECK_LEVEL"
[ "${CLOUD_CHECK_LEVEL:-page}" = page ]
step="the version is not fetched, see: cloud_place.sh fetch"
[ "$part" = fetch ] || [ -e "$folder/complete" ]
case $part in
  fetch | database | api | containers | relay | front | check | back) "$part" ;;
  front-settings) front_settings ;;
  api-kept) api_kept ;;
  *) step="no such part"; exit 1 ;;
esac
