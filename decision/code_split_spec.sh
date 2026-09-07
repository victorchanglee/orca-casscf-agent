#!/bin/bash
# Rename a molecule's single spec into the __s00 valence spec, in place.
# TASK.md: "Where a molecule is split, each resulting spec ... gets its own
# mol_id__sNN-style subfolder under runs/". Doing that after the fact means
# moving the run directory, renaming every per-attempt file (record_attempt and
# submit_attempt both derive filenames from mol_id), and rewriting the absolute
# paths and mol_id inside state.json. Scripted because it is pure mechanics and
# because doing it by hand once already cost a hung cp and a stale last_gbw.
set -e
B=/anvil/projects/x-phy250069/Claude/decision
m=$1
[ -d "$B/runs/${m}__s00" ] && { echo "$m: already split"; exit 0; }
cp "$B/molecules/$m.xyz"  "$B/molecules/${m}__s00.xyz"
cp "$B/molecules/$m.json" "$B/molecules/${m}__s00.json"
mv "$B/runs/$m" "$B/runs/${m}__s00"
for d in "$B/runs/${m}__s00"/attempt_0*; do
  for f in "$d/$m."*; do [ -e "$f" ] && mv "$f" "${f/\/$m./\/${m}__s00.}"; done
done
sed -i "s#/runs/$m/#/runs/${m}__s00/#g; s#\"mol_id\": \"$m\"#\"mol_id\": \"${m}__s00\"#; s#/$m\.gbw#/${m}__s00.gbw#g" "$B/runs/${m}__s00/state.json"
echo "$m -> ${m}__s00"
