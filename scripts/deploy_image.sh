#!/bin/bash
# OWNER RUNS THIS, on core, as root, from the release folder (see docs/live-cutover.md "Moving to 0.52.4").
#
# Moves live Mudhut onto a released IMAGE and removes the reversion trap. It recreates ONLY the Mudhut app container:
# the game servers and the router are not touched (their container IDs are compared before and after, and the script
# says so loudly if any differ). The admin and player pages are unavailable for about 20 seconds.
# Players already connected stay connected. Nothing here starts, stops or recreates a game server.
#
#   ./deploy_image.sh <image.tar> <image tag> <version> [--yes]
#   ./deploy_image.sh mudhut-0.52.4.tar mudhut-local:0.52.4 0.52.4
set -euo pipefail

DIR=${MUDHUT_DIR:-/opt/stacks/mudhut}
STATE=${MUDHUT_CUTOVER_STATE:-/opt/stacks/mudhut-cutover-20261112}
OVERRIDE=${MUDHUT_OVERRIDE:-$STATE/scheduler-enabled-override.json}
HERE=$(cd "$(dirname "$0")" && pwd)
ARCHIVE=${1:?image archive (.tar)}; TAG=${2:?image tag, e.g. mudhut-local:0.52.4}; VERSION=${3:?version, e.g. 0.52.4}
YES=${4:-}
STAMP=$(date +%Y%m%d-%H%M%S)
BACKUP="$DIR/releases/before-$VERSION-$STAMP"

say() { printf '\n== %s\n' "$*"; }
die() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "run as root"
[ -f "$DIR/docker-compose.yml" ] || die "no $DIR/docker-compose.yml"
[ -f "$OVERRIDE" ] || die "no override file $OVERRIDE (set MUDHUT_OVERRIDE)"
[ -f "$ARCHIVE" ] || die "no archive $ARCHIVE"
[ -f "$HERE/fold_override.py" ] || die "fold_override.py must sit next to this script"
if [ -f "$ARCHIVE.sha256" ]; then (cd "$(dirname "$ARCHIVE")" && sha256sum -c "$(basename "$ARCHIVE").sha256") || die "checksum mismatch"; else echo "(no $ARCHIVE.sha256 beside it: checksum not verified)"; fi

say "What is running now"
RUN_VER=$(docker exec mudhut python -c 'import mudhut;print(mudhut.__version__)')
echo "Mudhut app: $RUN_VER, image $(docker inspect -f '{{.Image}}' mudhut | cut -c1-19)"
GAMES_BEFORE=$(docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}}' $(docker ps -aq --filter label=mudhut.server) mudhut-router 2>/dev/null | sort)
echo "$GAMES_BEFORE" | awk '{print "  " $1}' | tr '\n' ' '; echo
for c in $(docker ps --filter label=mudhut.server --format '{{.Names}}'); do
  echo "RUNNING: $c -> $(docker exec "$c" rcon-cli list 2>/dev/null | head -1 || echo 'console not answering')"
done
if [ "$YES" != "--yes" ]; then
  echo
  echo "This recreates only the Mudhut app container. Running game servers keep running."
  read -r -p "Go ahead? type yes: " ANS; [ "$ANS" = yes ] || die "not confirmed"
fi

say "Backup before changing anything: $BACKUP"
mkdir -p "$BACKUP"
cp -a "$DIR/docker-compose.yml" "$BACKUP/"
cp -a "$DIR/data/session.key" "$BACKUP/session.key"
docker exec mudhut python -c 'import sqlite3, sys; s = sqlite3.connect("/data/mudhut.db"); d = sqlite3.connect(sys.argv[1]); s.backup(d); d.close()' "/data/mudhut-before-$VERSION.db"
cp -a "$DIR/stacks" "$BACKUP/stacks"
echo "database copy: $DIR/data/mudhut-before-$VERSION.db"

say "Loading the image"
docker load -i "$ARCHIVE"
docker image inspect "$TAG" --format 'image {{.Id}} version {{index .Config.Labels "org.opencontainers.image.version"}}' | tee /tmp/mudhut-image-check.txt
grep -q "version $VERSION" /tmp/mudhut-image-check.txt || die "the loaded image $TAG is not version $VERSION"

say "Folding the cutover override into docker-compose.yml (proof first, then install)"
python3 "$HERE/fold_override.py" --directory "$DIR" --override "$OVERRIDE" --image "$TAG"
python3 "$HERE/fold_override.py" --directory "$DIR" --override "$OVERRIDE" --image "$TAG" --write

say "Retiring the old deploy path"
if [ -f "$DIR/deploy.sh" ]; then mv "$DIR/deploy.sh" "$BACKUP/deploy.sh.old"; fi
cat > "$DIR/deploy.sh" <<'REFUSE'
#!/bin/bash
echo "This old code-tar deploy is retired: it would rebuild OLD code over the live image (it did, on 2026-11-13)." >&2
echo "Mudhut now runs from a released image. Use scripts/deploy_image.sh from a release folder (docs/live-cutover.md)." >&2
exit 1
REFUSE
chmod 755 "$DIR/deploy.sh"
if [ -d "$DIR/mudhut" ]; then mv "$DIR/mudhut" "$BACKUP/old-code-mudhut"; echo "old source folder moved to $BACKUP/old-code-mudhut (nothing builds from it any more)"; fi

say "Recreating the Mudhut app container only"
(cd "$DIR" && docker compose --project-name mudhut up -d --no-deps --no-build --pull never mudhut)
for i in $(seq 1 45); do
  H=$(docker inspect -f '{{.State.Health.Status}}' mudhut 2>/dev/null || echo none)
  [ "$H" = healthy ] && break
  sleep 2
done
[ "${H:-}" = healthy ] || die "Mudhut did not become healthy: docker logs --tail 80 mudhut"
NEW=$(docker exec mudhut python -c 'import mudhut;print(mudhut.__version__)')
[ "$NEW" = "$VERSION" ] || die "running $NEW, expected $VERSION"
curl -fsS http://127.0.0.1:8098/api/state | python3 -c 'import sys,json;d=json.load(sys.stdin);print("admin page answers, version",d["version"])'

say "Game servers and router: untouched?"
GAMES_AFTER=$(docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}}' $(docker ps -aq --filter label=mudhut.server) mudhut-router 2>/dev/null | sort)
if [ "$GAMES_BEFORE" = "$GAMES_AFTER" ]; then echo "yes: every game server and the router has the same container ID and start time as before"; else
  echo "DIFFERENT - look at this:"; diff <(echo "$GAMES_BEFORE") <(echo "$GAMES_AFTER") || true; fi

cat <<EOF

DONE: Mudhut $NEW is live from image $TAG.
Plain 'docker compose up' now uses this image; there is nothing left to rebuild old code from.

To go back (to the previous image; no database change was made by this release):
  cd $DIR && cp $DIR/docker-compose.yml $BACKUP/docker-compose.yml.folded && cp $BACKUP/docker-compose.yml docker-compose.yml \\
    && docker compose --project-name mudhut -f docker-compose.yml -f $OVERRIDE up -d --no-deps --no-build --pull never mudhut
(That is the exact pre-change file plus the rc.4 override. The database copy is $DIR/data/mudhut-before-$VERSION.db;
only restore it with Mudhut stopped, together with $BACKUP/session.key.)
EOF
