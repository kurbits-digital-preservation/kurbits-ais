"""
Location structure import — builds a storage location tree from JSON.

Usage:
    flask import-locations --institution-id 1 --file data/locations/centralarkiv.json --dry-run --verbose
    flask import-locations --institution-id 1 --file data/locations/centralarkiv.json
    flask import-locations --institution-id 1 --file data/locations/centralarkiv.json --update
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import click


class StructureError(Exception):
    pass


NODE_KEYS = {
    'name', 'code', 'level', 'description', 'can_store_nodes', 'capacity',
    'location_type', 'include_in_prefix', 'is_public', 'address',
    'children', 'generate',
}
GENERATE_KEYS = {
    'level', 'count', 'start', 'pad', 'name', 'code', 'description',
    'can_store_nodes', 'capacity', 'location_type', 'children', 'overrides',
}


# ── Load & level definitions ──────────────────────────────────────────

def load_structure(filepath: str) -> dict:
    with open(filepath, encoding='utf-8') as f:
        data = json.load(f)
    for key in ('hierarchy', 'root'):
        if key not in data:
            raise StructureError(f'Missing top-level key "{key}"')
    if not data['hierarchy'].get('name'):
        raise StructureError('hierarchy.name is required')
    if not data['hierarchy'].get('levels'):
        raise StructureError('hierarchy.levels must be a non-empty list')
    return data


def build_level_defs(hierarchy: dict) -> dict[str, dict]:
    defs: dict[str, dict] = {}
    for i, lv in enumerate(hierarchy['levels']):
        name = lv.get('name')
        if not name:
            raise StructureError(f'hierarchy.levels[{i}] has no name')
        if name.lower() in defs:
            raise StructureError(f'Duplicate level "{name}"')
        defs[name.lower()] = {
            'name': name,
            'sort_order': lv.get('sort_order', i),
            'description': lv.get('description'),
            'parents': [p.lower() for p in lv.get('parents', [])],
            'location_type': lv.get('location_type'),
            'can_store_nodes': bool(lv.get('can_store_nodes', False)),
            'capacity': lv.get('capacity'),
        }
    for d in defs.values():
        for p in d['parents']:
            if p not in defs:
                raise StructureError(f'Level "{d["name"]}" has unknown parent level "{p}"')
    return defs


# ── Expansion (generate → explicit children) ──────────────────────────

def expand_generate(gen: dict, where: str) -> list[dict]:
    unknown = set(gen) - GENERATE_KEYS
    if unknown:
        raise StructureError(f'{where}: unknown generate keys {sorted(unknown)}')
    if 'level' not in gen or 'count' not in gen:
        raise StructureError(f'{where}: generate needs "level" and "count"')

    count = int(gen['count'])
    start = int(gen.get('start', 1))
    pad = int(gen.get('pad', 0))
    name_tpl = gen.get('name', gen['level'] + ' {n}')
    code_tpl = gen.get('code', '{n}')
    template_children = gen.get('children', [])
    overrides = {str(k): v for k, v in (gen.get('overrides') or {}).items()}

    items = []
    for n in range(start, start + count):
        num = str(n).zfill(pad) if pad else str(n)
        spec = {
            'level': gen['level'],
            'name': name_tpl.format(n=num),
            'code': code_tpl.format(n=num),
            'children': copy.deepcopy(template_children),
        }
        for key in ('description', 'can_store_nodes', 'capacity', 'location_type'):
            if key in gen:
                spec[key] = gen[key]

        ov = overrides.get(str(n)) or overrides.get(num)
        if ov:
            ov = copy.deepcopy(ov)
            extra_children = ov.pop('children', [])
            extra_generate = ov.pop('generate', None)
            spec.update(ov)
            spec['children'] = spec['children'] + extra_children
            if extra_generate:
                spec['generate'] = extra_generate
        items.append(spec)

    unused = set(overrides) - {str(n) for n in range(start, start + count)} \
        - {str(n).zfill(pad) for n in range(start, start + count)}
    if unused:
        raise StructureError(f'{where}: overrides for numbers outside the range: {sorted(unused)}')
    return items


def normalize(spec: dict, level_defs: dict, sep: str,
              parent_parts: list[str] | None = None,
              parent_level: str | None = None,
              path: str = 'root') -> dict:
    parent_parts = parent_parts or []

    unknown = set(spec) - NODE_KEYS
    if unknown:
        raise StructureError(f'{path}: unknown keys {sorted(unknown)}')
    for key in ('name', 'code', 'level'):
        if not spec.get(key) and spec.get(key) != 0:
            raise StructureError(f'{path}: "{key}" is required')

    level_key = spec['level'].lower()
    if level_key not in level_defs:
        raise StructureError(f'{path}: unknown level "{spec["level"]}"')
    ld = level_defs[level_key]

    if parent_level is None and ld['parents']:
        raise StructureError(f'{path}: level "{ld["name"]}" cannot be a root level')
    if parent_level is not None and parent_level not in ld['parents']:
        raise StructureError(
            f'{path}: level "{ld["name"]}" is not allowed under "{level_defs[parent_level]["name"]}"'
        )

    code = str(spec['code']).strip()
    if sep in code:
        raise StructureError(f'{path}: code "{code}" must not contain the separator "{sep}"')

    include = spec.get('include_in_prefix', True)
    parts = parent_parts + ([code] if include else [])
    full_code = sep.join(parts) if parts else code

    child_specs = list(spec.get('children', []))
    gens = spec.get('generate') or []
    if isinstance(gens, dict):
        gens = [gens]
    for gi, g in enumerate(gens):
        child_specs.extend(expand_generate(g, f'{path}.generate[{gi}]'))

    children = []
    seen_codes = set()
    for ci, c in enumerate(child_specs):
        child = normalize(c, level_defs, sep, parts, level_key,
                          f'{path} > {c.get("name", f"children[{ci}]")}')
        if child['code'] in seen_codes:
            raise StructureError(f'{path}: duplicate child code "{child["code"]}"')
        seen_codes.add(child['code'])
        children.append(child)

    return {
        'name': str(spec['name']).strip(),
        'code': code,
        'full_code': full_code,
        'level_name': ld['name'],
        'description': spec.get('description'),
        'can_store_nodes': bool(spec.get('can_store_nodes', ld['can_store_nodes'])),
        'capacity': spec.get('capacity', ld['capacity']),
        'location_type': spec.get('location_type', ld['location_type']),
        'is_public': bool(spec.get('is_public', False)),
        'address': spec.get('address'),
        'children': children,
    }


def collect_full_codes(node: dict, acc: dict[str, int] | None = None) -> dict[str, int]:
    acc = acc if acc is not None else {}
    acc[node['full_code']] = acc.get(node['full_code'], 0) + 1
    for c in node['children']:
        collect_full_codes(c, acc)
    return acc


def count_by_level(node: dict, acc: dict[str, int] | None = None) -> dict[str, int]:
    acc = acc if acc is not None else {}
    acc[node['level_name']] = acc.get(node['level_name'], 0) + 1
    for c in node['children']:
        count_by_level(c, acc)
    return acc


def build_plan(data: dict) -> tuple[dict, dict, str]:
    sep = data.get('separator', ':')
    code_mode = data.get('code_mode', 'full')
    if code_mode not in ('full', 'segment'):
        raise StructureError('code_mode must be "full" or "segment"')
    level_defs = build_level_defs(data['hierarchy'])
    tree = normalize(data['root'], level_defs, sep)
    dupes = sorted(c for c, n in collect_full_codes(tree).items() if n > 1)
    if dupes:
        raise StructureError(f'Duplicate full codes in structure: {", ".join(dupes[:10])}')
    return tree, level_defs, code_mode


# ── Database: hierarchy type ──────────────────────────────────────────

def ensure_hierarchy(institution_id: int, hierarchy: dict, level_defs: dict, db, log, stats):
    import sqlalchemy as sa
    from app.models import HierarchyType, HierarchyLevel, HierarchyEntityType
    from app.models.hierarchy import hierarchy_level_relationships

    ht = db.session.execute(
        sa.select(HierarchyType).where(
            HierarchyType.institution_id == institution_id,
            HierarchyType.name == hierarchy['name'],
        )
    ).scalar_one_or_none()

    if ht and ht.entity_type != HierarchyEntityType.LOCATION:
        raise StructureError(f'Hierarchy type "{ht.name}" exists but is not a location hierarchy')

    if not ht:
        ht = HierarchyType(
            institution_id=institution_id,
            name=hierarchy['name'],
            description=hierarchy.get('description'),
            entity_type=HierarchyEntityType.LOCATION,
            is_default=bool(hierarchy.get('is_default', False)),
        )
        db.session.add(ht)
        db.session.flush()
        stats['hierarchy_created'] = True
        log(f'  ✓ Hierarchy type: {ht.name} (id={ht.id})')
    else:
        log(f'  Hierarchy type exists: {ht.name} (id={ht.id})')

    if hierarchy.get('is_default'):
        db.session.execute(
            sa.update(HierarchyType)
            .where(
                HierarchyType.institution_id == institution_id,
                HierarchyType.entity_type == HierarchyEntityType.LOCATION,
                HierarchyType.id != ht.id,
            )
            .values(is_default=False)
        )
        ht.is_default = True

    existing = {
        lv.name.lower(): lv for lv in db.session.execute(
            sa.select(HierarchyLevel).where(HierarchyLevel.hierarchy_type_id == ht.id)
        ).scalars().all()
    }
    for key, ld in level_defs.items():
        if key in existing:
            continue
        lv = HierarchyLevel(
            hierarchy_type_id=ht.id,
            name=ld['name'],
            description=ld['description'],
            sort_order=ld['sort_order'],
            can_have_location=False,
        )
        db.session.add(lv)
        db.session.flush()
        existing[key] = lv
        stats['levels_created'] += 1
        log(f'  ✓ Level: {ld["name"]}')

    level_ids = [lv.id for lv in existing.values()]
    current_rels = set(
        db.session.execute(
            sa.select(
                hierarchy_level_relationships.c.parent_id,
                hierarchy_level_relationships.c.child_id,
            ).where(hierarchy_level_relationships.c.child_id.in_(level_ids))
        ).all()
    )
    for key, ld in level_defs.items():
        child_id = existing[key].id
        for parent_key in ld['parents']:
            pair = (existing[parent_key].id, child_id)
            if pair in current_rels:
                continue
            db.session.execute(
                hierarchy_level_relationships.insert().values(parent_id=pair[0], child_id=pair[1])
            )
            current_rels.add(pair)
            log(f'  ✓ Level rule: {level_defs[parent_key]["name"]} → {ld["name"]}')

    return ht


# ── Database: resource levels that may hold a location ────────────────

def enable_resource_locations(institution_id: int, level_names: list[str], db, log):
    import sqlalchemy as sa
    from app.models import HierarchyType, HierarchyLevel, HierarchyEntityType

    if not level_names:
        return

    ht = db.session.execute(
        sa.select(HierarchyType).where(
            HierarchyType.institution_id == institution_id,
            HierarchyType.entity_type == HierarchyEntityType.RESOURCE,
            HierarchyType.is_default == True,  # noqa: E712
        )
    ).scalars().first()
    if not ht:
        raise StructureError('No default resource hierarchy found for resource_levels_with_location')

    for name in level_names:
        lv = db.session.execute(
            sa.select(HierarchyLevel).where(
                HierarchyLevel.hierarchy_type_id == ht.id,
                sa.func.lower(HierarchyLevel.name) == name.lower(),
            )
        ).scalar_one_or_none()
        if not lv:
            raise StructureError(f'Resource level "{name}" not found in "{ht.name}"')
        if not lv.can_have_location:
            lv.can_have_location = True
            log(f'  ✓ {ht.name} / {lv.name}: can_have_location = true')
        else:
            log(f'  {ht.name} / {lv.name}: already can_have_location')


# ── Database: location tree ───────────────────────────────────────────

UPDATABLE_FIELDS = ('name', 'level_name', 'description', 'can_store_nodes',
                    'capacity', 'location_type', 'is_public', 'address')


def upsert_tree(node: dict, parent, ht, institution_id: int, code_mode: str,
                update: bool, db, stats: dict, log, depth: int = 0) -> None:
    import sqlalchemy as sa
    from app.models.location import Location

    stored_code = node['full_code'] if code_mode == 'full' else node['code']
    parent_id = parent.id if parent is not None else None

    query = sa.select(Location).where(
        Location.institution_id == institution_id,
        Location.code == stored_code,
    )
    query = query.where(Location.parent_id.is_(None)) if parent_id is None \
        else query.where(Location.parent_id == parent_id)
    loc = db.session.execute(query).scalar_one_or_none()

    indent = '    ' + '  ' * depth
    if loc is None:
        loc = Location(
            institution_id=institution_id,
            hierarchy_type_id=ht.id,
            parent_id=parent_id,
            code=stored_code,
            **{f: node[f] for f in UPDATABLE_FIELDS},
        )
        db.session.add(loc)
        db.session.flush()
        stats['created'] += 1
        log(f'{indent}+ {node["full_code"]:<16} {node["name"]}  [{node["level_name"]}]')
    else:
        changed = [f for f in UPDATABLE_FIELDS if getattr(loc, f) != node[f]]
        if update and changed:
            for f in changed:
                setattr(loc, f, node[f])
            stats['updated'] += 1
            log(f'{indent}~ {node["full_code"]:<16} {node["name"]}  (updated: {", ".join(changed)})')
        else:
            stats['unchanged'] += 1
            if changed:
                stats['differs'] += 1
            log(f'{indent}= {node["full_code"]:<16} {node["name"]}'
                + (f'  (differs: {", ".join(changed)})' if changed else ''))

    for child in node['children']:
        upsert_tree(child, loc, ht, institution_id, code_mode, update, db, stats, log, depth + 1)


def warn_code_collisions(tree: dict, institution_id: int, code_mode: str, db) -> list[str]:
    import sqlalchemy as sa
    from app.models.location import Location

    if code_mode != 'full':
        return []
    codes = list(collect_full_codes(tree).keys())
    rows = db.session.execute(
        sa.select(Location.code, sa.func.count(Location.id))
        .where(Location.institution_id == institution_id, Location.code.in_(codes))
        .group_by(Location.code)
        .having(sa.func.count(Location.id) > 1)
    ).all()
    return [code for code, _ in rows]


# ── Import run ────────────────────────────────────────────────────────

def run_import(filepath: str, institution_id: int, update: bool, verbose: bool, db) -> dict:
    from app.models import Institution

    data = load_structure(filepath)
    tree, level_defs, code_mode = build_plan(data)

    institution = db.session.get(Institution, institution_id)
    if not institution:
        raise StructureError(f'Institution {institution_id} not found')

    def log(msg):
        if verbose or msg.lstrip().startswith('✓'):
            click.echo(msg)

    stats = {
        'hierarchy_created': False, 'levels_created': 0,
        'created': 0, 'updated': 0, 'unchanged': 0, 'differs': 0,
        'planned': count_by_level(tree), 'collisions': [],
    }

    click.echo('\n  Hierarchy:')
    ht = ensure_hierarchy(institution_id, data['hierarchy'], level_defs, db, log, stats)

    if data.get('resource_levels_with_location'):
        click.echo('\n  Resource levels:')
        enable_resource_locations(institution_id, data['resource_levels_with_location'], db, log)

    click.echo('\n  Locations:')
    upsert_tree(tree, None, ht, institution_id, code_mode, update, db, stats, log)

    db.session.flush()
    stats['collisions'] = warn_code_collisions(tree, institution_id, code_mode, db)
    return stats


# ── CLI ───────────────────────────────────────────────────────────────

def register_location_structure_import(app):

    @app.cli.command('import-locations')
    @click.option('--institution-id', required=True, type=int, help='Target institution ID')
    @click.option('--file', 'filepath', required=True, type=click.Path(exists=True, dir_okay=False),
                  help='JSON structure file')
    @click.option('--update', is_flag=True, default=False,
                  help='Overwrite name/description/flags on existing locations')
    @click.option('--dry-run', is_flag=True, default=False,
                  help='Validate and show what would happen without writing')
    @click.option('--verbose', is_flag=True, default=False,
                  help='Print every location in the tree')
    def import_locations(institution_id, filepath, update, dry_run, verbose):
        """Import a storage location structure from a JSON file."""
        from app.extensions import db

        click.echo('\n── Kurbits location import ────────────────────────')
        click.echo(f'  Institution : {institution_id}')
        click.echo(f'  File        : {Path(filepath).name}')
        click.echo(f'  Update      : {update}')
        click.echo(f'  Dry run     : {dry_run}')

        try:
            stats = run_import(filepath, institution_id, update, verbose, db)
        except (StructureError, json.JSONDecodeError) as e:
            db.session.rollback()
            click.echo(f'\n  ERROR: {e}', err=True)
            sys.exit(1)
        except Exception as e:
            db.session.rollback()
            click.echo(f'\n  ERROR: {e}', err=True)
            if verbose:
                import traceback
                traceback.print_exc()
            sys.exit(1)

        if dry_run:
            db.session.rollback()
            click.echo('\n  Dry run — no changes written.')
        else:
            db.session.commit()
            click.echo('\n  Committed.')

        click.echo('\n── Summary ──────────────────────────────────────────')
        click.echo('  In file:')
        for level, n in stats['planned'].items():
            click.echo(f'    {level:<16} {n}')
        click.echo(f'  Levels created  : {stats["levels_created"]}')
        click.echo(f'  Created         : {stats["created"]}')
        click.echo(f'  Updated         : {stats["updated"]}')
        click.echo(f'  Unchanged       : {stats["unchanged"]}')
        if stats['differs']:
            click.echo(f'  ! {stats["differs"]} existing locations differ from the file '
                       f'(run with --update to apply, --verbose to list)')
        if stats['collisions']:
            click.echo(f'  ! Codes used by more than one location (quick move will be ambiguous):')
            for c in stats['collisions'][:20]:
                click.echo(f'      {c}')
        click.echo('───────────────────────────────────────────────────\n')