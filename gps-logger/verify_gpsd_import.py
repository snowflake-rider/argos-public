#!/usr/bin/env python3
"""Check GPSD replay files with the deployed API Store, in a separate database."""
import argparse
import json
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('validation', type=Path)
    parser.add_argument('--api-root', type=Path,
                        default=Path.home() / '.local/share/argos-gps/app/gps-api')
    args = parser.parse_args()
    sys.path.insert(0, str(args.api_root))
    from argos_gps.store import Store
    database = args.validation / 'api-test.sqlite3'
    if database.exists():
        raise SystemExit('Refusing to reuse an existing validation database')
    store = Store(str(database))
    inputs = json.loads((args.validation / 'input.json').read_text())
    original_sentences = {line for row in inputs['valid'] + [inputs['invalid']]
                          for line in row['raw_nmea']}
    count = valid = 0
    try:
        for path in sorted((args.validation / 'recordings').glob('*_*.json')):
            rows = json.loads(path.read_text())
            assert all(line in original_sentences for row in rows for line in row['raw_nmea'])
            count += len(rows)
            valid += sum(row['fix_valid'] for row in rows)
            assert store.import_file(path.name, rows) == len(rows)
            assert store.import_file(path.name, rows) == 0
        db_count, db_valid = store.db.execute('SELECT count(*), sum(fix_valid) FROM points').fetchone()
        assert (db_count, db_valid) == (count, valid)
        assert store.db.execute('SELECT count(*) FROM points WHERE fix_valid=0 AND (lat IS NOT NULL OR lon IS NOT NULL)').fetchone()[0] == 0
        for point in store.db.execute('SELECT * FROM points'):
            raw = json.loads(point['raw_json'])
            assert raw['backend'] == 'gpsd'
            assert point['lat'] == raw['latitude']
            assert point['lon'] == raw['longitude']
            assert point['speed_kmh'] == raw['speed_kmh']
        rides = store.rides()['rides']
        assert len(rides) == 1
        points = store.track(rides[0]['id'])['points']
        assert len(points) == count
        assert sum(point['fix_valid'] for point in points) == valid
        result = {'result': 'PASS', 'rows_imported': count, 'valid_fixes': valid,
                  'duplicate_import_additions': 0, 'api_track_points': len(points),
                  'raw_nmea_verified_against_input': True,
                  'database': str(database), 'live_database_modified': False}
        (args.validation / 'api-import-summary.json').write_text(json.dumps(result, indent=2) + '\n')
        print(json.dumps(result, indent=2))
    finally:
        store.close()


if __name__ == '__main__':
    main()
