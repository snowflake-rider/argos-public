# Official Korean road-name addresses in PostGIS

The user selected the official dataset for the local database. The import and
lookup are implemented, but real address rows require the official download.
No addresses are invented or derived from the routing graph.

## Download the nationwide dataset

Use [주소기반산업지원서비스 → 주소정보 다운로드](https://business.juso.go.kr/jst/jstAddressDetailsSearch).
Choose **제공하는 주소 (도형, 좌표) → 위치정보요약DB → 전체 → monthly release**,
then select all provinces/regions in the download application. The portal
requires **본인인증** before that application. Do not use the plain address-text
dataset: it excludes coordinates. Keep the downloaded archive and extracted
TXT files outside this repository, for example in `~/.local/share/argos/juso/`.

The official position summary combines an address with its primary entrance
coordinates. Its full snapshot is split by province and uses GRS80 UTM-K
(EPSG:5179). The importer transforms it into WGS84 (EPSG:4326). Restricted or
undisclosed buildings may have no coordinates; these rows cannot be spatially
matched. Building polygons and named-road geometry are separate official
datasets if exact building containment or road-segment lookup is needed later.

The 18-field schema was checked on the official portal on 2026-10-11:
시군구코드, 출입구일련번호, 법정동코드, 시도명, 시군구명, 읍면동명,
도로명코드, 도로명, 지하여부, 건물본번, 건물부번, 건물명, 우편번호,
건물용도분류, 건물군여부, 관할행정동, X좌표, Y좌표.
Files are pipe-delimited; a trailing delimiter is accepted. Confirm encoding
on the actual downloaded release: CP949 is the default; UTF-8 is also supported.

## Install the empty lookup schema

PostGIS and the Argos API reader role must already exist. From this repository:

```sh
docker exec -i argos-postgres-postgres-1 sh -c \
  'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d argos' < address-data/schema.sql
```

This creates only `geo.address_sources`, `geo.road_addresses`, a GiST index,
and `geo.lookup_road_address(latitude, longitude)`. It grants SELECT and lookup
execution to the existing API reader. GPS records and ingestion are untouched.

## Validate, then import

Set `--source-month` to the archive's actual release month, not the current
month. Example for a September 2026 release:

```sh
uv run --with-requirements address-data/requirements.txt \
  python address-data/import_juso.py \
  --source-month 2026-09 "$HOME"/.local/share/argos/juso/2026-09/*.txt

uv run --with-requirements address-data/requirements.txt \
  python address-data/import_juso.py --apply \
  --docker-container argos-postgres-postgres-1 \
  --source-month 2026-09 "$HOME"/.local/share/argos/juso/2026-09/*.txt
```

The first command only checks files. The second reads the existing local Docker
database credentials in memory and imports; it does not log or store them.
Without `--docker-container`, standard libpq `PG*` settings or `.pgpass` apply.
Add `--encoding utf-8-sig` for a UTF-8 release. Only extracted monthly full
position-summary TXT files are accepted, not ZIP archives or change records.

All files are validated first; each file then imports atomically using COPY.
A failed file rolls back while earlier completed files remain imported.
Importing the same file again is safe. Older source months cannot replace
newer rows. This initial importer upserts supplied addresses; it does not apply
daily deletion/change feeds or schedule automatic updates. Those need a
separate refresh policy before this becomes a maintained production dataset.
Checksums, release month, row counts and import time are stored for provenance.

## GPS lookup and display

The existing `/v1/gps/latest?user_id=1` and `?user_id=2` endpoints now add
an `address` object. A match looks like this **synthetic example**:

```json
{
  "status": "nearby",
  "road_address": "경기도 테스트시 테스트로 10",
  "display_address": "테스트로 10",
  "match_type": "nearest_entrance",
  "distance_m": 24.2,
  "source": "juso_position_summary",
  "source_month": "2026-09",
  "source_sha256": "<checksum of the imported file>"
}
```

Only entrances within 100 meters are eligible. The nearest is chosen by
spheroidal distance using the spatial index for the radius filter. The display
shows **근처 테스트로 10**; this is an approximate nearby address, not proof
the GPS point is inside that building. Original GPS coordinates and stale/fix
status remain unchanged. No GPS data is sent to an external geocoding provider.

Without a match, `address` contains only `status`: `not_loaded` for an empty
reference database, `no_match` outside the radius/loaded coverage, `no_fix`, or
`no_data`. The bridge continues displaying coordinates or the existing GPS
state. It sends UTF-8, rejects protocol delimiters/control characters and bounds
the address field to 240 bytes without splitting Korean characters.

## Tests

```sh
uv run --with-requirements address-data/requirements.txt \
  python -m unittest discover -s address-data -v
```

Set `ARGOS_TEST_ADMIN_DSN` to enable tests in disposable databases. They check
coordinate conversion, radius limits, provenance, rollback, idempotency,
protection against older imports and reader permissions. Synthetic fixtures
are used only in disposable test databases, never in the production `argos` DB.
