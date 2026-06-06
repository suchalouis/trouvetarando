#!/usr/bin/env bash
# Télécharge les segments BRouter (.rd5) couvrant la France métropolitaine.
# Les segments sont des tuiles 5°x5° nommées par leur coin sud-ouest.
# France métro ≈ lat 41–51 N, lon -5 à 10 E.
set -euo pipefail

BASE_URL="https://brouter.de/brouter/segments4"
DEST_DIR="$(cd "$(dirname "$0")/.." && pwd)/data/brouter-segments"

# Tuiles couvrant la France métropolitaine + zones frontalières proches
TILES=(
    "W5_N40"  # Atlantique sud-ouest (un peu de France SW)
    "W5_N45"  # Bretagne, Pays de la Loire, Aquitaine
    "W5_N50"  # Bretagne nord, Manche
    "E0_N40"  # Sud de la France (Occitanie ouest)
    "E0_N45"  # Centre de la France
    "E0_N50"  # Nord (Hauts-de-France, Normandie)
    "E5_N40"  # PACA, Corse nord
    "E5_N45"  # Alpes, Rhône-Alpes, Bourgogne, Alsace
    "E5_N50"  # Belgique, Luxembourg (frontière)
)

mkdir -p "$DEST_DIR"
cd "$DEST_DIR"

echo "Téléchargement des segments BRouter dans $DEST_DIR"
for tile in "${TILES[@]}"; do
    file="${tile}.rd5"
    if [[ -f "$file" ]]; then
        echo "  ✓ $file déjà présent"
        continue
    fi
    echo "  ↓ $file"
    curl -fsSL --retry 3 -o "$file" "$BASE_URL/$file" || {
        echo "  ⚠ échec téléchargement $file (peut-être en mer / pas de données)"
        rm -f "$file"
    }
done

echo "Terminé. Segments installés :"
ls -lh "$DEST_DIR"/*.rd5 2>/dev/null | awk '{print "  ", $5, $9}'
