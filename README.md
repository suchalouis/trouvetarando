# trouvetarando

Planificateur de randonnée full-stack qui génère un plan de journée complet
(transport + tracé GPX + POI + météo) à partir d'un point de départ et de
préférences utilisateur.

> **État actuel** — MVP backend complet (M-01 → M-11) : sélection de tronçons GR
> OSM, raffinement BRouter, profils altimétriques IGN, validation GPX 1.1,
> persistance PostGIS et endpoints REST.

---

## Architecture

### Vue d'ensemble

```
                   ┌─────────────────────────────────────────────┐
                   │                Client HTTP                  │
                   └─────────────────────────────────────────────┘
                                       │
                                       ▼
              ┌──────────────────────────────────────────────────┐
              │            FastAPI (app/main.py)                 │
              │  /api/v1/route/generate   POST  (sync MVP)       │
              │  /api/v1/route/{id}       GET   plan complet     │
              │  /api/v1/route/{id}/gpx   GET   fichier GPX 1.1  │
              │  /api/v1/route/{id}/profile GET profil altimétr. │
              │  /healthz                 GET                    │
              └──────────────────────────────────────────────────┘
                                       │
              ┌────────────────────────┼────────────────────────┐
              ▼                        ▼                        ▼
    ┌──────────────────┐    ┌─────────────────────┐   ┌───────────────────┐
    │   GPX Engine     │    │      Cache          │   │   Persistance     │
    │  (app/gpx/)      │    │   Redis 7           │   │ Postgres 16+PostGIS│
    │  service.py      │    │  Overpass 24h       │   │  asyncpg + GeoAl. │
    │  variants.py     │    │  Elevation 24h      │   │  Alembic migrate  │
    │  orchestrator.py │    └─────────────────────┘   └───────────────────┘
    │  gpx_io.py       │
    └────────┬─────────┘
             │
   ┌─────────┴────────────────────────────────────────────────────┐
   ▼              ▼              ▼              ▼                  ▼
┌────────┐  ┌────────────┐ ┌────────────┐ ┌────────────────┐ ┌─────────┐
│Overpass│  │ IGN BDAlti │ │ Open-Meteo │ │ BRouter (self) │ │ Mapbox  │
│(GR/POI)│  │(altimétrie)│ │ (fallback) │ │ (hiking-mtn)   │ │ (V-02)  │
└────────┘  └────────────┘ └────────────┘ └────────────────┘ └─────────┘
```

### Pipeline de génération (POST /api/v1/route/generate)

```
  origin + preferences + trip_type
              │
              ▼
  ┌────────────────────────────────────┐
  │ 1. select_gr_candidates            │  Overpass: relations route=hiking
  │    (bbox ±50km, top 5)             │  dans bbox, score sur distance cible
  └────────────────────────────────────┘
              │ list[GRCandidate]
              ▼
  ┌────────────────────────────────────┐
  │ 2. refine_route × N (séquentiel)   │  ≤ 3 iter : trim → BRouter →
  │    (Naismith + BRouter hiking-mtn) │  profil IGN → Naismith → écart
  └────────────────────────────────────┘
              │ list[RefinedRoute]
              ▼
  ┌────────────────────────────────────┐
  │ 3. validate_route                  │  XSD GPX 1.1 + continuité < 100m
  │    + densify_polyline(80m)         │  + couverture hiking ≥ 70%
  └────────────────────────────────────┘
              │ list[Variant] valides, triés par adequation_score
              ▼
  ┌────────────────────────────────────┐
  │ 4. generate_and_persist            │  Plan + Route(s) WKT SRID=4326
  │    (keep top 3)                    │  elevation_profile en JSONB
  └────────────────────────────────────┘
              │
              ▼
  { plan_id, status, estimated_ready_at }
```

### Stack technique

| Couche | Choix | Notes |
|--------|-------|-------|
| API | FastAPI 0.115 + Uvicorn | async partout, typage strict Pydantic v2 |
| ORM | SQLAlchemy 2 async + GeoAlchemy2 | `WKTElement` SRID 4326 pour points/lignes |
| Migrations | Alembic async | `0001` PostGIS extension, `0002` schéma |
| DB | PostgreSQL 16 + PostGIS 3.4 | port 5433 (évite conflit autre projet) |
| Cache | Redis 7 | TTL 24h sur Overpass et profils alti |
| GPX | gpxpy 1.6 + lxml (XSD 1.1) | validation contre `topografix/gpx_1_1.xsd` |
| Géométrie | Shapely 2 + équirectangulaire | buffer hiking + tests de continuité |
| Routage | BRouter self-hosted (1.7.9) | profil `hiking-mountain`, JVM 1G |
| Altimétrie | IGN BDAlti (gratuit 2024+) | fallback Open-Meteo, semaphore(2) |
| Tests | pytest + pytest-asyncio + respx | 76 tests, 96% coverage `app/gpx` |
| CI | GitHub Actions | `ci.yml` + `deploy.yml` |

### Structure du projet

```
trouvetarando/
├── app/
│   ├── main.py                 # FastAPI entrypoint
│   ├── api/v1/router.py        # racine /api/v1
│   ├── core/
│   │   ├── config.py           # Settings (.env, Pydantic Settings)
│   │   └── db.py               # async engine + SessionLocal + Base
│   ├── common/
│   │   ├── geo.py              # Point, BBox, haversine, densify/downsample
│   │   ├── cache.py            # Redis JSON helpers
│   │   ├── http.py             # httpx.AsyncClient FastAPI dependency
│   │   ├── overpass.py         # OSM Overpass client + cache 24h
│   │   ├── elevation.py        # IGN + Open-Meteo fallback (semaphore)
│   │   └── brouter.py          # BRouter HTTP client
│   ├── gpx/
│   │   ├── models.py           # Plan, Route, POI, GrSegmentCache
│   │   ├── schemas.py          # Pydantic : Preferences, TripType, …
│   │   ├── service.py          # select_gr_candidates, refine_route, Naismith
│   │   ├── variants.py         # generate_variants + scoring
│   │   ├── gpx_io.py           # build_gpx, validate_gpx_xsd, validate_route
│   │   ├── orchestrator.py     # generate_and_persist (M-09)
│   │   ├── router.py           # endpoints /route/* (M-09 → M-11)
│   │   └── schemas_xsd/gpx_1_1.xsd
│   ├── auth/                   # User model (préparation R-01)
│   └── transport/              # TransportLeg model (préparation V-01/V-02)
├── migrations/                 # Alembic (async)
├── tests/                      # 76 tests pytest
│   ├── fixtures/gr_traces.py   # 5 tracés GR de référence
│   └── test_*.py
├── docker/                     # Dockerfile BRouter
├── docker-compose.yml          # db + redis + brouter
├── scripts/                    # fetch-brouter-segments.sh
└── tasks/queue.md              # backlog des tâches
```

### Modèle de données

```
┌──────────────┐         ┌────────────────────────┐
│    users     │         │         plans          │
│──────────────│         │────────────────────────│
│ id (uuid) PK │◄────────│ id (uuid) PK           │
│ email        │ 0..1    │ user_id (uuid) FK NULL │
│ password_hash│         │ origin_point GEOM      │
│ display_name │         │ preferences JSONB      │
│ timestamps   │         │ trip_type string       │
└──────────────┘         │ status string          │
                         │ ready_at, expires_at   │
                         └─────┬──────────────────┘
                               │ 1..N
        ┌──────────────────────┼────────────────────┐
        ▼                      ▼                    ▼
┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐
│      routes      │  │       pois       │  │ transport_legs   │
│──────────────────│  │──────────────────│  │──────────────────│
│ id PK            │  │ id PK            │  │ id PK            │
│ plan_id FK       │  │ plan_id FK       │  │ plan_id FK       │
│ geometry LINESTR.│  │ point POINT      │  │ origin/dest POINT│
│ elevation_profile│  │ category, name   │  │ mode, departure  │
│  JSONB           │  │ distance_to_route│  │ duration_min     │
│ distance/D+/D-/  │  │ attributes JSONB │  └──────────────────┘
│  duration/score  │  └──────────────────┘
│ is_preferred     │
└──────────────────┘
```

Toutes les colonnes `Geometry` sont en SRID 4326 (WGS84) avec index GIST
manuel posé dans la migration (et non via GeoAlchemy2 pour éviter les
doublons).

---

## Démarrage rapide

### Prérequis

- Docker Desktop (pour Postgres+PostGIS, Redis, BRouter)
- Python 3.12+
- Tokens : `MAPBOX_TOKEN`, `NAVITIA_API_KEY` (uniquement pour la phase v1.0)

### Installation

```bash
# 1. Cloner et créer l'environnement Python
git clone https://github.com/suchalouis/trouvetarando.git
cd trouvetarando
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 2. Lancer les services Docker
docker compose up -d db redis brouter

# 3. Télécharger les tuiles BRouter France (~1 GB, premier run uniquement)
./scripts/fetch-brouter-segments.sh

# 4. Appliquer les migrations
alembic upgrade head

# 5. Lancer l'API
uvicorn app.main:app --reload
```

L'API est disponible sur <http://localhost:8000>, OpenAPI sur
<http://localhost:8000/docs>.

### Variables d'environnement

```bash
# .env (Pydantic Settings)
DATABASE_URL=postgresql+asyncpg://trouvetarando:trouvetarando@localhost:5433/trouvetarando
REDIS_URL=redis://localhost:6379/0
BROUTER_URL=http://localhost:17777
OVERPASS_URL=https://overpass-api.de/api/interpreter
IGN_ALTI_URL=https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json
# IGN_API_KEY n'est plus requise depuis la migration Géoplateforme 2024
# Pour la v1.0 uniquement :
# MAPBOX_TOKEN=...
# NAVITIA_API_KEY=...
```

### Exemple d'appel

```bash
curl -X POST http://localhost:8000/api/v1/route/generate \
  -H "Content-Type: application/json" \
  -d '{
    "origin": {"lat": 44.33, "lng": 3.59},
    "preferences": {
      "distance_km": 18,
      "elevation_gain_m": 600,
      "duration_min": 300
    },
    "trip_type": "point_to_point"
  }'
# → 201 Created
# { "plan_id": "…", "status": "ready", "estimated_ready_at": "…" }

curl http://localhost:8000/api/v1/route/$PLAN_ID
curl http://localhost:8000/api/v1/route/$PLAN_ID/gpx -o route.gpx
curl http://localhost:8000/api/v1/route/$PLAN_ID/profile
```

---

## Développement

### Tests

```bash
pytest                              # tous les tests (76)
pytest --cov=app/gpx                # avec coverage (cible 96%)
pytest tests/test_route_generate.py # un fichier
```

Les tests ne touchent jamais à la DB ni aux APIs externes : tout est mocké
via `dependency_overrides` FastAPI, `respx` pour HTTP, et un `_FakeSession`
qui réimplémente `add`, `commit`, `get` et `execute` pour SQLAlchemy.

### Conventions

- **Async partout** : tous les endpoints et services sont `async def`.
- **Typage strict** : type hints obligatoires, Pydantic v2 pour tous les
  modèles d'I/O.
- **Coverage minimum** : ≥ 80% sur le GPX Engine (`app/gpx`).
- **Secrets** : jamais en clair, uniquement via variables d'environnement.
- **Migrations** : une migration Alembic par changement de schéma, jamais
  modifier une migration mergée.
- **Domaines** (D-01) : code organisé par domaine métier
  (`app/gpx/`, `app/transport/`, `app/auth/`), pas par couche.

### Décisions techniques (Phase 0)

| ID | Décision |
|----|----------|
| D-01 | Structure `app/` par domaine |
| D-02 | SQLAlchemy 2 async + GeoAlchemy2 |
| D-03 | Alembic async + migration PostGIS dédiée |
| D-04 | `.env` + Pydantic Settings |
| D-05 | pytest + respx + testcontainers |
| D-06 | GitHub Actions (`ci.yml` + `deploy.yml`) |
| D-07 | python-jose RS256 + refresh tokens en DB |

---

## Roadmap

### ✅ MVP (M-01 → M-11) — livré

Pipeline GPX complet en mode synchrone : génération, raffinement BRouter,
profils altimétriques, validation, persistance, endpoints REST.

### 🟢 Phase v1.0 (V-01 → V-08) — 4 semaines

- **V-01** Transport Navitia (train SNCF aller/retour)
- **V-02** Transport Mapbox (itinéraire voiture)
- **V-03** POI Overpass (eau, refuges, panoramas)
- **V-04** Météo Open-Meteo (prévision sur le tracé)
- **V-05** Sélection multi-variantes côté client
- **V-06** Frontend minimal (Mapbox GL)
- **V-07** Monitoring (Prometheus + Sentry)
- **V-08** Déploiement Kubernetes

### 🔵 Phase v1.1 (R-01 → R-05) — 3 semaines

- **R-01** Bascule asynchrone (Celery + Redis broker)
- **R-02** Auth complète (python-jose RS256 + refresh)
- **R-03** Stockage GPX sur S3 / Scaleway
- **R-04** Purge automatique des plans expirés
- **R-05** Profil GR custom BRouter (.brf personnalisé)

---

## Licence

À définir (probablement MIT). Les données OSM restent ODbL.
