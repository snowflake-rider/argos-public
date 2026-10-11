#!/usr/bin/env python3
"""Compare scoped SQLite/PostgreSQL SELECT results by key, without writing either DB.

Queries must return the same column aliases and normalize timestamps to UTC Unix
milliseconds. Supply credentials through libpq's PG* environment or service file.
Requires psycopg 3 only for a live PostgreSQL comparison.
"""
import argparse
from contextlib import closing
from decimal import Decimal
import json
from pathlib import Path
import sqlite3


def compare(left, right, keys, tolerance=Decimal('0.000000001')):
    if not left or not right:
        raise ValueError('Both queries must return data; empty results do not verify a transfer')
    columns = set(left[0])
    if not keys or not set(keys) <= columns:
        raise ValueError('Comparison keys must name result columns')
    if tolerance < 0 or not tolerance.is_finite():
        raise ValueError('Tolerance must be finite and nonnegative')

    def index(rows):
        result = {}
        for row in rows:
            if set(row) != columns:
                raise ValueError('Queries must return identical column aliases')
            key = tuple(row[k] for k in keys)
            if None in key or key in result:
                raise ValueError(f'Null or duplicate key: {key}')
            result[key] = row
        return result

    a, b = index(left), index(right)
    differences = []
    mismatched = 0
    for key in a.keys() & b.keys():
        fields = []
        for column in columns - set(keys):
            x, y = a[key][column], b[key][column]
            if isinstance(x, (int, float, Decimal)) and isinstance(y, (int, float, Decimal)):
                x = Decimal(int(x)) if isinstance(x, bool) else Decimal(str(x))
                y = Decimal(int(y)) if isinstance(y, bool) else Decimal(str(y))
                equal = x.is_finite() and y.is_finite() and abs(x-y) <= tolerance
            else:
                equal = x == y
            if not equal:
                fields.append(column)
        if fields:
            mismatched += 1
            if len(differences) < 20:
                differences.append({'key': list(key), 'columns': sorted(fields)})
    missing, extra = a.keys() - b.keys(), b.keys() - a.keys()
    return {'match': not missing and not extra and mismatched == 0,
            'sqlite_rows': len(a), 'postgres_rows': len(b),
            'missing_in_postgres': len(missing), 'extra_in_postgres': len(extra),
            'mismatched_rows': mismatched, 'difference_samples': differences,
            'missing_key_samples': list(missing)[:20], 'extra_key_samples': list(extra)[:20]}


def read_rows(cursor):
    columns = [item[0] for item in cursor.description]
    if len(set(columns)) != len(columns):
        raise ValueError('Query contains duplicate column aliases')
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sqlite', required=True, type=Path)
    parser.add_argument('--sqlite-query', required=True, type=Path)
    parser.add_argument('--postgres-query', required=True, type=Path)
    parser.add_argument('--key', action='append', required=True, help='repeat for a composite key')
    parser.add_argument('--tolerance', type=Decimal, default=Decimal('0.000000001'))
    parser.add_argument('--expected-count', type=int, help='also require this many rows on both sides')
    args = parser.parse_args()
    if args.expected_count is not None and args.expected_count <= 0:
        parser.error('--expected-count must be positive')
    try:
        import psycopg
    except ImportError:
        parser.error('Install psycopg 3 in a virtualenv: pip install "psycopg[binary]"')
    with closing(sqlite3.connect(args.sqlite.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA query_only = ON')
        left = read_rows(db.execute(args.sqlite_query.read_text()))
    # Connection settings are read by libpq; do not print connection strings.
    with psycopg.connect('', connect_timeout=5) as db:
        db.read_only = True
        with db.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = '15s'")
            cursor.execute(args.postgres_query.read_text())
            right = read_rows(cursor)
    result = compare(left, right, args.key, args.tolerance)
    if args.expected_count is not None:
        result['expected_count'] = args.expected_count
        result['match'] &= len(left) == len(right) == args.expected_count
    print(json.dumps(result, indent=2, default=str))
    return 0 if result['match'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
