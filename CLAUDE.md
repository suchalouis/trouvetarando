# Planificateur de Randonnée — Guide Claude Code

## Projet
Planificateur web full-stack qui génère un plan de journée complet (transport + tracé GPX + POI + météo) à partir d'un point de départ et de préférences utilisateur.

## Stack technique (validée dans le PRD)
- **API** : Python 3.12 · FastAPI · Uvicorn
- **GPX Engine** : gpxpy · Shapely · Geopandas · NetworkX
- **Base de données** : PostgreSQL 16 + PostGIS 3.4
- **Cache** : Redis 7
- **File d'attente** : Celery + Redis broker
- **Object Store** : S3 compatible (Scaleway / AWS)
- **Containerisation** : Docker · Docker Compose (dev) · Kubernetes (prod)
- **Monitoring** : Prometheus · Grafana · Sentry

## APIs externes
| Service | Usage | Clé requise |
|---------|-------|-------------|
| OSM Overpass | Tronçons GR/PR et POI | Non |
| IGN Géoportail (BDAlti 25m) | Profil altimétrique | Oui — var `IGN_API_KEY` |
| BRouter (self-hosted) | Routage pédestre optimisé GR | Non — Docker |
| Navitia.io | Horaires train SNCF | Oui — var `NAVITIA_API_KEY` |
| Open-Meteo | Météo | Non |
| Mapbox Directions API | Itinéraire voiture (V-02) | Oui — var `MAPBOX_TOKEN` (remplace OSRM self-hosted décidé en M-02) |

## Conventions de code
- Async partout (`async def`) sur les endpoints FastAPI
- Typage strict Python (type hints + Pydantic v2 pour tous les modèles)
- Tests pytest avec `pytest-asyncio` pour les routes async
- Coverage minimum : ≥ 80% sur le GPX Engine
- Jamais de secrets en clair dans le code — uniquement via variables d'environnement

## Structure cible du projet (D-01 : par domaine)
```
trouvetarando/
├── app/
│   ├── main.py
│   ├── core/            # config, db, security (transverse)
│   ├── api/v1/          # router racine v1
│   ├── gpx/             # router + service + schemas + models
│   ├── transport/       # router + service + schemas + models
│   ├── auth/            # router + service + schemas + models
│   └── common/          # utilitaires partagés
├── tests/
├── docker/              # Dockerfiles, compose
├── tasks/               # File de tâches Claude Code
└── CLAUDE.md
```

## Décisions techniques (Phase 0)
- **D-01** structure `app/` par domaine
- **D-02** SQLAlchemy 2 async + GeoAlchemy2
- **D-03** Alembic async + migration PostGIS dédiée
- **D-04** `.env` + Pydantic Settings
- **D-05** pytest + respx + testcontainers
- **D-06** GitHub Actions (ci.yml + deploy.yml)
- **D-07** python-jose RS256 + refresh tokens en DB

## Comment utiliser ce fichier avec Claude Code
Les tâches sont dans `tasks/queue.md`.

- `[decision]` = **ne pas implémenter** — ouvrir en mode interactif pour valider le choix technique avec Louis avant de coder
- `[implement]` = implémenter directement, puis marquer `[done]` et committer

Commande typique : _"work on the next [implement] task in tasks/queue.md"_

## Définition of Done (DoD)
Un endpoint est livré quand :
1. Code review-ready et mergeable sur `main`
2. Tests unitaires ≥ 80% de couverture des branches
3. Tests d'intégration passent en CI
4. Documentation OpenAPI à jour
5. Métriques Prometheus exposées
6. Secrets dans variables d'environnement uniquement
