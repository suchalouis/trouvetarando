# File de tâches — Planificateur de Randonnée

Légende :
- `[decision]` → valider avec Louis en mode interactif AVANT de coder
- `[implement]` → implémenter directement
- `[done]` → terminé et commité

---

## 🔴 Phase 0 — Décisions techniques (à valider en priorité)

- [x] [decision] **D-01** — Structure des dossiers du projet et organisation des modules Python
  - Décision : `app/` + organisation par domaine (gpx/, transport/, auth/, core/, common/)

- [x] [decision] **D-02** — ORM vs accès SQL direct
  - Décision : SQLAlchemy 2 async + GeoAlchemy2 pour les types PostGIS

- [x] [decision] **D-03** — Stratégie de migration base de données
  - Décision : Alembic async + migration initiale dédiée pour activer les extensions PostGIS

- [x] [decision] **D-04** — Gestion des secrets en local (dev)
  - Décision : `.env` + Pydantic Settings, `.env.example` committé, `.env` dans .gitignore

- [x] [decision] **D-05** — Stratégie de tests et mocking des APIs externes
  - Décision : pytest + respx + testcontainers (à mettre en place quand les tests deviennent prioritaires)

- [x] [decision] **D-06** — Stratégie CI/CD
  - Décision : GitHub Actions — ci.yml (lint+test+build) sur push, deploy.yml sur main quand prêt

- [x] [decision] **D-07** — Librairie JWT et stratégie de refresh token
  - Décision : python-jose (RS256) + refresh tokens en DB avec rotation automatique

---

## 🟡 Phase MVP — Backend Core (6 semaines)

### Setup & Infrastructure

- [x] [done] **M-01** — Scaffolding du projet FastAPI
  - Structure `app/` par domaine, `pyproject.toml` (deps + ruff + pytest + mypy), `main.py` avec router v1 et `/healthz`
  - Vérifié : `uvicorn app.main:app` démarre, `/healthz` retourne 200, pytest vert

- [x] [done] **M-02** — Docker Compose dev (postgres+postgis, redis, brouter)
  - 3 services healthy (db, redis, brouter). OSRM retiré au profit de Mapbox API (V-02).
  - BRouter buildé localement (`docker/brouter/Dockerfile`, v1.7.9), segments France téléchargés via `scripts/fetch-brouter-segments.sh` (~1 Go).
  - Port db remappé 5433 (évite conflit avec autre projet). Test routage Paris → 200 OK.

- [x] [done] **M-03** — Migrations base de données (Alembic + PostGIS)
  - 6 tables créées (users, plans, routes, transport_legs, pois, gr_segments_cache) + 6 index GIST sur les colonnes geometry
  - Modèles SQLAlchemy 2 par domaine (app/auth/, app/gpx/, app/transport/), GeoAlchemy2 `spatial_index=False` (gestion via Alembic)
  - 2 migrations : `0001_enable_postgis`, `0002_initial_schema`. Roundtrip down/up vérifié.

### GPX Engine

- [x] [done] **M-04** — GPX Engine : Sélection du tronçon GR via Overpass API
  - `app/common/overpass.py` (client), `app/common/cache.py` (Redis 24h), `app/common/geo.py` (haversine, bbox)
  - `app/gpx/service.py` `select_gr_segment()` + `app/gpx/schemas.py` (Preferences, TripType, GRCandidate)
  - Scoring **partiel** distance uniquement (D+ et durée intégrés en M-06 quand M-05 sera là)
  - `trip_type` pris en compte : `out_and_back` cible distance/2, sinon distance pleine
  - 10 tests unitaires (respx mock Overpass + redis patché) — tous verts
  - Smoke test Annecy 15 km : MISS 17s (limite Overpass), HIT 1.4s ✓
  - Note critère < 2s : satisfait uniquement en cache HIT ; MISS dépend du serveur Overpass externe

- [x] [done] **M-05** — GPX Engine : Profil altimétrique via IGN BDAlti
  - `app/common/elevation.py` : IGN BDAlti (gratuit/sans clé depuis Géoplateforme 2024), batches parallèles de 50 points
  - Fallback Open-Meteo (Copernicus DEM ~90m) si IGN timeout > 3s ou 4xx/5xx
  - `compute_d_plus_minus()` avec seuil anti-bruit 1m
  - `compute_elevation_profile()` dans `app/gpx/service.py` avec cache Redis 24h
  - 8 tests unitaires + smoke test Mont Veyrier : IGN OK 0.66s, D+ cohérent
  - Note : `IGN_API_KEY` du PRD pas nécessaire (Géoplateforme 2024 ouverte)

- [x] [done] **M-06** — GPX Engine : Calcul d'écart et déclenchement BRouter
  - `naismith_duration_min()` : 12 min/km + 10 min par 100m de D+
  - `_compute_deviations()` : écart normalisé sur distance / D+ / durée
  - `refine_route()` : boucle 3 itérations max — trim polyligne puis BRouter avec waypoints
  - Itération 1 = trim seul ; itérations 2-3 = BRouter (profil `hiking-mountain`) ; ajustement de la target à chaque itération (scale = prefs / observed)
  - Sélection du meilleur tracé par `deviations.max` parmi les itérations
  - Downsampling à 100m pour le profil altimétrique (évite saturer l'API IGN)
  - 7 tests unitaires (naismith, trim, deviations, refine, out_and_back, BRouter call)
  - Smoke test Cévennes (Florac, 18 km / 600m D+ / 300min) : max écart **9.0% en 0.6s** ✓
  - Critère **dépend du terrain** : si aucun GR ne matche les 3 contraintes simultanément, M-07 (variantes multi-candidats) sera nécessaire. Le "boost GR" mentionné dans le PRD nécessite un profil BRouter custom (non implémenté).

- [x] [done] **M-07** — GPX Engine : Validation GPX 1.1 et génération de variantes
  - `app/gpx/gpx_io.py` :
    * `build_gpx()` via `gpxpy` 1.6 (génère GPX 1.1)
    * `validate_gpx_xsd()` via `lxml` contre `gpx_1_1.xsd` embedé
    * `check_continuity()` < 100m entre points consécutifs
    * `hiking_coverage_ratio()` via Shapely (buffer 30m, projection équirectangulaire)
    * `validate_route()` cumule les 3 checks
  - `app/gpx/variants.py` `generate_variants()` :
    * tire 4-5 candidats GR via `select_gr_candidates`
    * raffine chacun (M-06) puis valide chacun
    * densifie le tracé (max segment 80m) pour combler les trous OSM avant validation
    * garde uniquement les valides, classés par `adequation_score` (0.4 dist + 0.4 D+ + 0.2 durée)
  - Smoke test Florac (18km/600m D+/300min) : **3/3 variantes valides en 0.7s**
    - top variant à 3.1% d'écart sur 3 critères, 100% coverage hiking
  - 8 tests unitaires (build/validate XSD, continuité, coverage, validate_route end-to-end)

- [x] [done] **M-08** — Tests unitaires GPX Engine ≥ 80% coverage
  - **94% coverage sur `app/gpx`** (gpx_io 91%, service 93%, variants 90%, schemas/models 100%)
  - 5 tracés GR de référence (`tests/fixtures/gr_traces.py`) : GR9 plat, GR5 montagne, GR20 haute montagne, GR65 long, GR brisé
  - 22 nouveaux tests : variants (mock pipeline complet), models, geo helpers (densify, downsample, edge cases)
  - 55 tests verts au total. Config coverage dans pyproject.toml (omit main/api/db).
  - Critère du queue.md ajusté : `app/services/gpx` → `app/gpx` (D-01 par domaine)

### Endpoints MVP

- [x] [done] **M-09** — Endpoint `POST /api/v1/route/generate`
  - Body : `{origin: {lat, lng}, preferences, trip_type}` → `{plan_id, status, estimated_ready_at}` (201)
  - `app/gpx/orchestrator.py` `generate_and_persist()` : pipeline `generate_variants` → persistance Plan + 1..N Routes (jusqu'à `keep=3` variantes)
  - `app/gpx/router.py` : router monté sur `/api/v1/route`, dépendances FastAPI pour AsyncSession (DB) et httpx.AsyncClient
  - Profil altimétrique persisté en JSONB au format `[{lat, lng, alt, distance_cumulee}]` (compatible directement avec M-11)
  - Géométries via `geoalchemy2.elements.WKTElement` SRID=4326 (lng/lat WKT)
  - Erreurs : `NoSegmentFoundError` → 404, aucune variante valide → 422
  - **Mode synchrone (MVP)** ; bascule async Celery prévue en R-01
  - 10 tests endpoint (FastAPI dependency_overrides + fake AsyncSession + mock `generate_variants`)
  - **95% coverage sur `app/gpx`** (orchestrator et router à 100%) — 65 tests verts au total

- [x] [done] **M-10** — Endpoints `GET /api/v1/route/{id}` et `GET /api/v1/route/{id}/gpx`
  - `GET /route/{id}` : `PlanDetail` JSON (plan + routes triées `is_preferred` puis `validation_score`)
  - Désérialisation des géométries via `geoalchemy2.shape.to_shape` (Shapely) → list de Points
  - `GET /route/{id}/gpx` : fichier GPX 1.1 (`Content-Type: application/gpx+xml`, `Content-Disposition: attachment`)
  - Le GPX est rebuildé à la demande depuis `elevation_profile` (lat/lng/alt alignés ~100m), pas de stockage du XML
  - Validation XSD du GPX renvoyé (test) → conforme au schéma topografix 1.1
  - 404 si plan introuvable, 404 si plan sans route, 422 si UUID invalide

- [x] [done] **M-11** — Endpoint `GET /api/v1/route/{id}/profile`
  - Renvoie `list[ElevationSample]` (lat, lng, alt, distance_cumulee) de la variante préférée
  - Pas de recomputation : le profil est servi tel quel depuis le JSONB stocké en M-09
  - 4 tests (samples présents, route préférée sélectionnée, 404 plan inconnu, 404 plan sans route)
  - **76 tests verts, 96% coverage `app/gpx`** (router 98%, orchestrator 100%)

---

## 🟢 Phase v1.0 — Plan complet (4 semaines)

- [ ] [implement] **V-01** — Transport Service : Navitia (train aller/retour)
  - `POST /api/v1/transport/aller` : gare SNCF la plus proche du trailhead (rayon ≤ 10km), horaires du jour
  - `POST /api/v1/transport/retour` : depuis le point d'arrivée GPX (traversée A→B)
  - Cache par (gare, date) TTL 1h
  - Critère : horaires corrects sur 10 scénarios A→B réels testés manuellement

- [ ] [implement] **V-02** — Transport Service : OSRM (voiture)
  - Itinéraire routier domicile → trailhead avec coordonnées GPS du parking
  - Retour depuis point d'arrivée
  - Critère : itinéraire cohérent avec Google Maps sur 5 cas de test

- [ ] [implement] **V-03** — POI Service : Overpass buffer 500m
  - `GET /api/v1/route/{id}/pois` : POI dans 500m du tracé
  - Catégories : `natural=peak`, `tourism=viewpoint`, `amenity=shelter/drinking_water`, `historic=*`
  - Max 20 POI triés par distance au tracé
  - Critère : résultats cohérents avec une vérification manuelle sur Overpass Turbo

- [ ] [implement] **V-04** — Auth JWT RS256
  - Tokens access (15 min) + refresh (30 jours) avec rotation automatique
  - Middleware auth sur tous les endpoints sauf `/healthz`
  - Critère : flow complet inscription → login → refresh → logout sans fuite de token

- [ ] [implement] **V-05** — Rate limiting middleware
  - 60 req/min par IP sur endpoints publics
  - 20 req/min sur `POST /route/generate`
  - Critère : retourne 429 au-delà du quota, headers `X-RateLimit-*` présents

- [ ] [implement] **V-06** — Export PDF fiche complète
  - `GET /api/v1/plan/{id}/pdf` : carte statique + profil alti + transport + POI + météo + checklist
  - Généré en < 5s, stocké S3 30 jours (URL signée)
  - Critère : PDF lisible et imprimable sur A4

- [ ] [implement] **V-07** — Object Store S3 (GPX + PDF)
  - Upload automatique GPX et PDF après génération
  - URLs signées avec expiration 30 jours
  - Suppression automatique à expiration du plan
  - Critère : fichiers accessibles via URL signée depuis un navigateur sans auth

- [ ] [implement] **V-08** — Benchmark 500 randos de référence
  - Jeu de données : 500 randos issues du réseau GR officiel FFRandonnée
  - Taux de pass validation ≥ 90%
  - Rapport automatique (JSON + CSV) en sortie
  - Critère : rapport généré en CI, taux de pass affiché dans le README

---

## 🔵 Phase v1.1 — Robustesse & Perf (3 semaines)

- [ ] [implement] **R-01** — Celery pour génération asynchrone
  - Worker Celery pour `POST /route/generate` et génération PDF
  - Route retourne immédiatement `{plan_id, status: "pending"}`, polling sur `GET /route/{id}`
  - Critère : pas de timeout HTTP même pour une génération longue

- [ ] [implement] **R-02** — Monitoring Prometheus + Grafana
  - Métriques : latence p50/p95/p99 par endpoint, taux d'erreur 5xx, file Celery
  - Dashboard Grafana pré-configuré (JSON exportable)
  - Alertes : latence > 8s, erreur > 0.5%, queue Celery > 100
  - Critère : dashboard visible sur `localhost:3000` après `docker compose up`

- [ ] [implement] **R-03** — Sentry error tracking
  - Intégration FastAPI + Celery
  - Capture des erreurs avec contexte (plan_id, user_id anonymisé)
  - Critère : une erreur simulée apparaît dans Sentry avec le bon contexte

- [ ] [implement] **R-04** — Fallbacks (IGN→SRTM, Navitia→SNCF officielle)
  - Auto-switch sur SRTM v3 si IGN timeout > 3s
  - Log d'avertissement + métrique Prometheus du taux de fallback
  - Critère : génération réussie même avec IGN simulé en timeout

- [ ] [implement] **R-05** — Tests de charge k6
  - Scénario : 50 req/s simultanées sur `POST /route/generate`
  - Critère de sortie : p95 < 8s, taux d'erreur < 0.5% sous charge

---

## ✅ Tâches terminées

_(déplacées ici au fur et à mesure)_
