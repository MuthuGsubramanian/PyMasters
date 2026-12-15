#!/bin/bash
# Nightly consistent SQLite backup of production, pulled to the ops laptop (free: ~1-4 MB/day).
# Safety net behind Litestream, which syncs to GCS to stay in the free tier.
# Tries IAP SSH (muthu@pymasters.net) first; if org gcloud auth expired, automatically falls back
# to restoring the latest Litestream snapshot from GCS (gs://pymasters-app-db/vm/pymasters.db)
# using the active fallback gcloud account (zero VM load, zero VM internet egress).
set -euo pipefail
export CLOUDSDK_CORE_DISABLE_PROMPTS=1
export PATH="$HOME/.local/bin:$PATH"
MEDIA=/mnt/eternity-store/EternityModels/pymasters-social
[ -d "${MEDIA%/*}" ] || MEDIA=~/.local/share/pymasters-social/media   # machines without the Eternity model store
DEST=$MEDIA/db-backups
mkdir -p "$DEST"
out="$DEST/pymasters-$(date +%Y%m%d-%H%M).db.gz"
tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir" "$out.part"' EXIT

backup_via_ssh() {
  gcloud compute ssh pymasters-vm --project pymasters-app --zone us-central1-a --quiet --tunnel-through-iap --account=muthu@pymasters.net \
    --command 'sudo docker exec pymasters-app sqlite3 /app/data/pymasters.db ".backup /tmp/nightly.db" && sudo docker exec pymasters-app sh -c "gzip -c /tmp/nightly.db && rm -f /tmp/nightly.db"' > "$out.part"
}

backup_via_gcs_litestream() {
  local acct="muthu.g.subramanian@gmail.com"
  local gen snap snap_name gen_name
  # Find the latest Litestream snapshot across all generations (1 list + 1 read = within 50k/mo free Class B ops)
  snap=$(gcloud storage ls -l --account="$acct" "gs://pymasters-app-db/vm/pymasters.db/generations/*/snapshots/*.snapshot.lz4" 2>/dev/null \
    | grep '\.snapshot\.lz4$' | sort -k2 | tail -n 1 | awk '{print $3}')
  if [ -z "$snap" ]; then
    echo "ERROR: no Litestream snapshot found in gs://pymasters-app-db/vm/pymasters.db" >&2
    return 1
  fi
  snap_name="$(basename "$snap")"
  gen_name="$(basename "$(dirname "$(dirname "$snap")")")"
  mkdir -p "$tmp_dir/replica/generations/$gen_name/snapshots"
  gcloud storage cp --quiet --account="$acct" "$snap" "$tmp_dir/replica/generations/$gen_name/snapshots/$snap_name"
  if command -v litestream >/dev/null 2>&1; then
    litestream restore -o "$tmp_dir/restored.db" "file://$tmp_dir/replica"
  elif command -v lz4 >/dev/null 2>&1; then
    lz4 -dc "$tmp_dir/replica/generations/$gen_name/snapshots/$snap_name" > "$tmp_dir/restored.db"
  else
    echo "ERROR: neither litestream nor lz4 is installed for GCS snapshot restore" >&2
    return 1
  fi
  gzip -c "$tmp_dir/restored.db" > "$out.part"
}

SOURCE="vm-ssh"
if timeout 15 gcloud auth print-access-token --quiet --account=muthu@pymasters.net >/dev/null 2>&1 \
   && backup_via_ssh; then
  SOURCE="vm-ssh"
else
  echo "INFO: org gcloud SSH unavailable; falling back to GCS Litestream snapshot restore" >&2
  backup_via_gcs_litestream
  SOURCE="gcs-litestream"
fi

gzip -t "$out.part" && mv "$out.part" "$out"
python3 -c "
import gzip, sqlite3, sys, tempfile
with tempfile.NamedTemporaryFile(suffix='.db') as t:
    t.write(gzip.open(sys.argv[1]).read()); t.flush()
    c = sqlite3.connect(t.name); ok = c.execute('PRAGMA integrity_check').fetchone()[0]; n = c.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    print('integrity', ok, 'users', n); sys.exit(0 if ok == 'ok' else 1)
" "$out"
ls -1t "$DEST"/pymasters-*.db.gz | tail -n +15 | xargs -r rm -f
echo "$(date '+%F %T') saved $out ($(du -h "$out" | cut -f1), via $SOURCE)" | tee -a "$DEST/backup.log"
