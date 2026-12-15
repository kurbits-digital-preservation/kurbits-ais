"""
Visual Arkiv 7 XML import.

Usage:
    flask import-visual-arkiv --institution-id 1 --file export.xml
    flask import-visual-arkiv --institution-id 1 --file export.xml --target isad
    flask import-visual-arkiv --institution-id 1 --file export.xml --force-agents
    flask import-visual-arkiv --institution-id 1 --file export.xml --dry-run
    flask import-visual-arkiv --institution-id 1 --file export.xml --parse-codes

--target va (default): each archive goes into a Visual Arkiv hierarchy of its kind.
--target isad:         every archive goes into the institution's ISAD(G) hierarchy.

                          --target va                     --target isad
Allmänna arkivschemat     "Visual Arkiv – AAS"            "ISAD(G)"
    Arkiv                 Arkiv                           Fonds
    SerieAA (Y)           Serie                           Series
    SerieAA (Y+Z)         Underserie                      Sub-series
    SerieAA (Y+Z+A)       Under-underserie                Sub-sub-series
    Volym                 Volym                           Volume

Verksamhetsbaserad        "Visual Arkiv – VBA"            "ISAD(G)"
    Arkiv                 Arkiv                           Fonds
    HandlingsSlag 1       Handlingsslag                   Series
    HandlingsSlag 1.1     Underhandlingsslag              Sub-series
    HandlingsSlag 1.1.1   Under-underhandlingsslag        Sub-sub-series
    FörvaringsenhetRel    Förvaringsenhet                 Volume
    KlassStrukt           Classification tree under root "Klassificeringsstruktur"

Arkivbildare always becomes an Agent. Y+Z / Y+Z+A and 1.1 / 1.1.1 only become
children of their parents with --parse-codes; otherwise all series are placed
directly under the archive.

Fields that only Visual Arkiv has are defined in metadata templates named
"Visual Arkiv – <level>", which are applied to the levels of the target hierarchy.

The importer uses iterparse so it handles arbitrarily large files.
"""
from __future__ import annotations

import re
import sys
import click


def _txt(el, tag: str, default: str = '') -> str:
    child = el.find(tag)
    if child is None or not child.text:
        return default
    return child.text.strip()


def _txt_any(el, *tags: str, default: str = '') -> str:
    """First non-empty value among several spellings of a tag."""
    for tag in tags:
        value = _txt(el, tag)
        if value:
            return value
    return default


def _serie_parts(el) -> tuple[str, str, str]:
    """Return (Y, Z, A) components of a SerieAA code."""
    y = _txt(el, 'Serie_Y', '').strip()
    z = _txt(el, 'Serie_Z', '').strip()
    a = _txt(el, 'Serie_A', '').strip()
    if z == '0':
        z = ''
    return y, z, a


def _serie_code(el) -> str:
    y, z, a = _serie_parts(el)
    return (y + z + a) or 'X'


def _ips_to_agent_type(ips: str) -> str:
    mapping = {
        'I': 'organization',
        'P': 'person',
        'S': 'organization',
        'F': 'family',
    }
    return mapping.get(ips.upper(), 'organization')


def _hyllmeter(raw: str) -> str | None:
    """Arkiv_HyllmeterMetric is stored in centimetres """
    if not raw:
        return None
    try:
        cm = int(raw.strip())
    except ValueError:
        return None
    if cm <= 0:
        return None
    return f'{cm / 100:.2f}'.rstrip('0').rstrip('.') + ' hm'


def _make_unique_ref(base_ref: str, institution_id: int, parent_id, db, Node) -> str:
    import sqlalchemy as sa
    candidate = base_ref
    suffix = 1
    while True:
        exists = db.session.execute(
            sa.select(Node.id).where(
                Node.institution_id == institution_id,
                Node.parent_id == parent_id,
                Node.local_ref == candidate,
            )
        ).scalar()
        if not exists:
            return candidate
        suffix += 1
        candidate = f'{base_ref}-{suffix}'


def _nivaa_to_level_name(nivaa: str) -> str:
    """Map KlassStrukt_Nivaa to classification level name."""
    mapping = {
        '0': 'Verksamhetsområde',
        '1': 'Processgrupp',
        '2': 'Process',
    }
    return mapping.get(nivaa.strip(), f'Nivå-{nivaa.strip()}')




# ─── Target hierarchies ──────────────────────────────────────────────
# The import works with roles (arkiv, serie, volym …); each target hierarchy
# maps the roles to its own level names.

ROLE_ARKIV = 'arkiv'
ROLE_SERIE = 'serie'
ROLE_UNDERSERIE = 'underserie'
ROLE_UNDERUNDERSERIE = 'underunderserie'
ROLE_VOLYM = 'volym'
ROLE_HANDLINGSSLAG = 'handlingsslag'
ROLE_UNDERHANDLINGSSLAG = 'underhandlingsslag'
ROLE_UNDERUNDERHANDLINGSSLAG = 'underunderhandlingsslag'
ROLE_FORVARINGSENHET = 'forvaringsenhet'

HS_ROLES = [ROLE_HANDLINGSSLAG, ROLE_UNDERHANDLINGSSLAG, ROLE_UNDERUNDERHANDLINGSSLAG]

TARGET_VA = 'va'
TARGET_ISAD = 'isad'

AAS_HIERARCHY = 'Visual Arkiv – AAS'
VBA_HIERARCHY = 'Visual Arkiv – VBA'
ISAD_HIERARCHY = 'ISAD(G)'

TEMPLATE_ARKIV = 'Visual Arkiv – Arkiv'
TEMPLATE_SERIE = 'Visual Arkiv – Serie'
TEMPLATE_VOLYM = 'Visual Arkiv – Volym'
TEMPLATE_HANDLINGSSLAG = 'Visual Arkiv – Handlingsslag'
TEMPLATE_FORVARINGSENHET = 'Visual Arkiv – Förvaringsenhet'

_AAS_SPEC = {
    'name': AAS_HIERARCHY,
    'description': 'Allmänna arkivschemat (Visual Arkiv 7)',
    'levels': [
        ('Arkiv',            0, False, TEMPLATE_ARKIV),
        ('Serie',            2, False, TEMPLATE_SERIE),
        ('Underserie',       3, False, TEMPLATE_SERIE),
        ('Under-underserie', 4, False, TEMPLATE_SERIE),
        ('Volym',            6, True,  TEMPLATE_VOLYM),
    ],
    'relations': [
        ('Arkiv',            'Serie'),
        ('Arkiv',            'Volym'),
        ('Serie',            'Underserie'),
        ('Serie',            'Volym'),
        ('Underserie',       'Under-underserie'),
        ('Underserie',       'Volym'),
        ('Under-underserie', 'Volym'),
    ],
    'roles': {
        ROLE_ARKIV:           'Arkiv',
        ROLE_SERIE:           'Serie',
        ROLE_UNDERSERIE:      'Underserie',
        ROLE_UNDERUNDERSERIE: 'Under-underserie',
        ROLE_VOLYM:           'Volym',
    },
}

_VBA_SPEC = {
    'name': VBA_HIERARCHY,
    'description': 'Verksamhetsbaserad arkivredovisning (Visual Arkiv 7)',
    'levels': [
        ('Arkiv',                    0, False, TEMPLATE_ARKIV),
        ('Handlingsslag',            2, False, TEMPLATE_HANDLINGSSLAG),
        ('Underhandlingsslag',       3, False, TEMPLATE_HANDLINGSSLAG),
        ('Under-underhandlingsslag', 4, False, TEMPLATE_HANDLINGSSLAG),
        ('Förvaringsenhet',          6, True,  TEMPLATE_FORVARINGSENHET),
    ],
    'relations': [
        ('Arkiv',                    'Handlingsslag'),
        ('Arkiv',                    'Förvaringsenhet'),
        ('Handlingsslag',            'Underhandlingsslag'),
        ('Handlingsslag',            'Förvaringsenhet'),
        ('Underhandlingsslag',       'Under-underhandlingsslag'),
        ('Underhandlingsslag',       'Förvaringsenhet'),
        ('Under-underhandlingsslag', 'Förvaringsenhet'),
    ],
    'roles': {
        ROLE_ARKIV:                   'Arkiv',
        ROLE_HANDLINGSSLAG:           'Handlingsslag',
        ROLE_UNDERHANDLINGSSLAG:      'Underhandlingsslag',
        ROLE_UNDERUNDERHANDLINGSSLAG: 'Under-underhandlingsslag',
        ROLE_FORVARINGSENHET:         'Förvaringsenhet',
    },
}

_ISAD_SPEC = {
    'name': ISAD_HIERARCHY,
    'description': 'General International Standard Archival Description',
    'levels': [
        ('Fonds',          0, False, TEMPLATE_ARKIV),
        ('Series',         2, False, TEMPLATE_SERIE),
        ('Sub-series',     3, False, TEMPLATE_SERIE),
        ('Sub-sub-series', 4, False, TEMPLATE_SERIE),
        ('Volume',         6, True,  TEMPLATE_VOLYM),
    ],
    'relations': [
        ('Fonds',          'Series'),
        ('Fonds',          'Volume'),
        ('Series',         'Sub-series'),
        ('Series',         'Volume'),
        ('Sub-series',     'Sub-sub-series'),
        ('Sub-series',     'Volume'),
        ('Sub-sub-series', 'Volume'),
    ],
    'roles': {
        ROLE_ARKIV:                   'Fonds',
        ROLE_SERIE:                   'Series',
        ROLE_UNDERSERIE:              'Sub-series',
        ROLE_UNDERUNDERSERIE:         'Sub-sub-series',
        ROLE_VOLYM:                   'Volume',
        ROLE_HANDLINGSSLAG:           'Series',
        ROLE_UNDERHANDLINGSSLAG:      'Sub-series',
        ROLE_UNDERUNDERHANDLINGSSLAG: 'Sub-sub-series',
        ROLE_FORVARINGSENHET:         'Volume',
    },
}

TARGET_SPECS = {
    TARGET_VA:   {'aa': _AAS_SPEC,  'klass': _VBA_SPEC},
    TARGET_ISAD: {'aa': _ISAD_SPEC, 'klass': _ISAD_SPEC},
}


class VATarget:
    """The hierarchy an archive is imported into, and its level name per role.
    Passed where a HierarchyType is expected: `.id` is the hierarchy type id."""

    def __init__(self, hierarchy_type, roles: dict[str, str]):
        self.hierarchy_type = hierarchy_type
        self.roles = roles

    @property
    def id(self) -> int:
        return self.hierarchy_type.id

    @property
    def name(self) -> str:
        return self.hierarchy_type.name

    def level(self, role: str) -> str:
        return self.roles[role]


# ─── Visual Arkiv metadata templates ─────────────────────────────────

STORAGE_UNIT_TYPES = [
    'Arkivbox',
    'Arkivbox 33',
    'Arkivbox 55',
    'Arkivbox 80',
    'Folio',
    'Kortlåda',
    'Inbunden',
    'Digitalt',
]

STORAGE_UNIT_TYPE_FIELD = {
    'name': 'storage_unit_type',
    'label': 'Förvaringsenhetstyp',
    'type': 'select',
    'required': False,
    'options': STORAGE_UNIT_TYPES,
}
PLACEMENT_NOTE_FIELD = {
    'name': 'placement_note',
    'label': 'Placeringsanmärkning',
    'type': 'textarea',
    'required': False,
}
DISPOSAL_YEAR_FIELD = {
    'name': 'disposal_year',
    'label': 'Gallringsår',
    'type': 'text',
    'required': False,
}

VA_TEMPLATES = {
    TEMPLATE_ARKIV: {
        'description': 'Fält från Visual Arkiv för nivån Arkiv.',
        'fields': [PLACEMENT_NOTE_FIELD],
    },
    TEMPLATE_SERIE: {
        'description': 'Fält från Visual Arkiv för serier i allmänna arkivschemat.',
        'fields': [PLACEMENT_NOTE_FIELD, DISPOSAL_YEAR_FIELD],
    },
    TEMPLATE_VOLYM: {
        'description': 'Fält från Visual Arkiv för volymer i allmänna arkivschemat.',
        'fields': [STORAGE_UNIT_TYPE_FIELD, PLACEMENT_NOTE_FIELD, DISPOSAL_YEAR_FIELD],
    },
    TEMPLATE_HANDLINGSSLAG: {
        'description': 'Fält från Visual Arkiv för handlingsslag i verksamhetsbaserad arkivredovisning.',
        'fields': [PLACEMENT_NOTE_FIELD, DISPOSAL_YEAR_FIELD],
    },
    TEMPLATE_FORVARINGSENHET: {
        'description': 'Fält från Visual Arkiv för förvaringsenheter i verksamhetsbaserad arkivredovisning.',
        'fields': [STORAGE_UNIT_TYPE_FIELD, PLACEMENT_NOTE_FIELD, DISPOSAL_YEAR_FIELD],
    },
}

def _merge_fields(current: list, wanted: list[dict]) -> tuple[list, list[str]]:
    """Adds wanted fields missing from current, and missing options to select
    fields. Fields, labels and options that users changed are kept.
    Returns (fields, list of changes)."""
    fields = [dict(f) for f in (current or []) if isinstance(f, dict)]
    changes: list[str] = []
    for field in wanted:
        existing = next((f for f in fields if f.get('name') == field['name']), None)
        if existing is None:
            new_field = dict(field)
            if 'options' in new_field:
                new_field['options'] = list(new_field['options'])
            fields.append(new_field)
            changes.append(f'added field "{field["label"]}"')
            continue
        if field.get('type') != 'select':
            continue
        if existing.get('type') != 'select':
            existing['type'] = 'select'
            existing['options'] = list(field['options'])
            changes.append(f'changed "{existing.get("label", field["label"])}" to a list')
            continue
        current_options = [o for o in (existing.get('options') or []) if isinstance(o, str)]
        missing = [o for o in field['options'] if o not in current_options]
        if missing:
            existing['options'] = [*current_options, *missing]
            changes.append(f'added options {", ".join(missing)} to "{existing.get("label", field["label"])}"')
    return fields, changes


def _ensure_va_template(institution_id: int, name: str, db, log):
    """Get-or-create a Visual Arkiv metadata template and make sure it has the
    fields the import fills. Changes users made to the template are kept."""
    from app.models.metadata_template import MetadataTemplate
    import sqlalchemy as sa

    spec = VA_TEMPLATES[name]
    template = db.session.execute(
        sa.select(MetadataTemplate).where(
            MetadataTemplate.institution_id == institution_id,
            MetadataTemplate.name == name,
            MetadataTemplate.entity_type == 'resource',
        )
    ).scalars().first()

    if template is None:
        fields, _ = _merge_fields([], spec['fields'])
        template = MetadataTemplate(
            institution_id=institution_id,
            name=name,
            description=spec['description'],
            entity_type='resource',
            fields=fields,
        )
        db.session.add(template)
        db.session.flush()
        log(f'  Created metadata template: {name}')
        return template

    fields, changes = _merge_fields(template.fields, spec['fields'])
    if changes:
        template.fields = fields
        log(f'  Updated metadata template {name}: {"; ".join(changes)}')
    return template


def _apply_template(level, template, log) -> None:
    """Copies the template's fields into the level's metadata_schema; fields
    already on the level are kept. The schema is replaced, not mutated, so the
    JSON change is saved."""
    schema = level.metadata_schema if isinstance(level.metadata_schema, dict) else {}
    fields, changes = _merge_fields(schema.get('fields'), template.fields or [])
    if changes:
        level.metadata_schema = {**schema, 'fields': fields}
        log(f'  Level {level.name} ← {template.name}: {"; ".join(changes)}')


def _find_isad_hierarchy(institution_id: int, db):
    """The institution's ISAD(G) hierarchy: the one named ISAD(G), otherwise the
    default resource hierarchy unless it is a Visual Arkiv one."""
    from app.models import HierarchyType, HierarchyEntityType
    import sqlalchemy as sa

    by_name = db.session.execute(
        sa.select(HierarchyType).where(
            HierarchyType.institution_id == institution_id,
            HierarchyType.name == ISAD_HIERARCHY,
        )
    ).scalars().first()
    if by_name:
        return by_name

    return db.session.execute(
        sa.select(HierarchyType).where(
            HierarchyType.institution_id == institution_id,
            HierarchyType.entity_type == HierarchyEntityType.RESOURCE,
            HierarchyType.is_default.is_(True),
            HierarchyType.name.notin_([AAS_HIERARCHY, VBA_HIERARCHY]),
        )
    ).scalars().first()


def _ensure_va_hierarchy(institution_id: int, spec: dict, db, log, templates: dict) -> VATarget:
    """Find or create the hierarchy in `spec` with its levels, allowed
    parent/child relations and metadata templates. Levels and relations that
    already exist are kept. `templates` caches templates across hierarchies."""
    from app.models import HierarchyType, HierarchyLevel, HierarchyEntityType
    from app.models.hierarchy import hierarchy_level_relationships
    import sqlalchemy as sa

    if spec is _ISAD_SPEC:
        ht = _find_isad_hierarchy(institution_id, db)
    else:
        ht = db.session.execute(
            sa.select(HierarchyType).where(
                HierarchyType.institution_id == institution_id,
                HierarchyType.name == spec['name'],
            )
        ).scalars().first()

    if ht is None:
        ht = HierarchyType(
            institution_id=institution_id,
            name=spec['name'],
            description=spec['description'],
            entity_type=HierarchyEntityType.RESOURCE,
            is_default=False,
        )
        db.session.add(ht)
        db.session.flush()
        log(f'  Created hierarchy type: {spec["name"]}')

    existing = {
        lv.name.lower(): lv
        for lv in db.session.execute(
            sa.select(HierarchyLevel).where(HierarchyLevel.hierarchy_type_id == ht.id)
        ).scalars().all()
    }

    levels = {}
    for name, sort_order, can_loc, _template in spec['levels']:
        level = existing.get(name.lower())
        if level is None:
            level = HierarchyLevel(
                hierarchy_type_id=ht.id,
                name=name,
                sort_order=sort_order,
                can_have_location=can_loc,
            )
            db.session.add(level)
            db.session.flush()
            log(f'  Created level: {ht.name} / {name}')
        levels[name] = level

    for parent_name, child_name in spec['relations']:
        parent, child = levels[parent_name], levels[child_name]
        exists = db.session.execute(
            sa.select(hierarchy_level_relationships).where(
                hierarchy_level_relationships.c.parent_id == parent.id,
                hierarchy_level_relationships.c.child_id == child.id,
            )
        ).first()
        if not exists:
            db.session.execute(
                hierarchy_level_relationships.insert().values(
                    parent_id=parent.id, child_id=child.id,
                )
            )

    for name, _sort, _loc, template_name in spec['levels']:
        if template_name not in templates:
            templates[template_name] = _ensure_va_template(institution_id, template_name, db, log)
        _apply_template(levels[name], templates[template_name], log)

    db.session.flush()
    roles = {role: levels[name].name for role, name in spec['roles'].items()}
    return VATarget(ht, roles)


# ─── Field mapping helpers ───────────────────────────────────────────

_EMPTY_VA_VALUES = ('', '-')


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return None if value in _EMPTY_VA_VALUES else value


def _va_metadata(**values: str | None) -> dict:
    """metadata_spec from field name -> raw value, leaving out empty values."""
    return {name: cleaned for name, value in values.items() if (cleaned := _clean(value))}


def _va_extent(quantity: str | None, unit: str | None) -> str | None:
    unit = _clean(unit)
    try:
        amount = float((quantity or '0').replace(',', '.'))
    except ValueError:
        return None
    if not unit or amount <= 0:
        return None
    return f'{amount:g} {unit}'


def _va_access_conditions(flag: str, text: str | None) -> str | None:
    text = _clean(text)
    if text:
        return text
    return 'Sekretess' if flag == '1' else None


def _va_add_note(node_id: int, note_type: str, content: str | None, db, system_user_id) -> None:
    from app.models.node import NodeNote
    content = _clean(content)
    if content:
        db.session.add(NodeNote(node_id=node_id, note_type=note_type,
                                content=content, created_by_id=system_user_id))


# ─── Förvaringsenhetstyp (Volyml_/ForvenhRel_FörvaringsenhetTyp) ─────

_VA_LIST_PREFIX = re.compile(r'^\s*\d+\s*[.)]\s*')
_ARKIVBOX_SIZE = re.compile(r'\b(33|55|80)\b')


def _va_storage_unit_type(raw: str | None) -> tuple[str | None, str | None]:
    """Maps a Visual Arkiv storage unit type to one of STORAGE_UNIT_TYPES.
    '1. Arkivbox' -> 'Arkivbox', '3. E-arkiv' -> 'Digitalt', '-' -> nothing.
    Returns (mapped value, raw value); mapped is None when nothing matches."""
    raw = _clean(raw)
    if not raw:
        return None, None
    text = _VA_LIST_PREFIX.sub('', raw).strip().lower()

    for option in STORAGE_UNIT_TYPES:
        if text == option.lower():
            return option, raw

    if 'arkivbox' in text or text.startswith('box'):
        size = _ARKIVBOX_SIZE.search(text)
        return (f'Arkivbox {size.group(1)}' if size else 'Arkivbox'), raw
    if 'e-arkiv' in text or 'earkiv' in text or 'digital' in text or 'elektronisk' in text:
        return 'Digitalt', raw
    if 'folio' in text:
        return 'Folio', raw
    if 'kortlåda' in text or 'kortlada' in text:
        return 'Kortlåda', raw
    if 'inbunden' in text or 'bok' in text or 'böcker' in text:
        return 'Inbunden', raw
    return None, raw


def _note_unknown_storage_unit_type(node_id: int, raw: str | None, mapped: str | None,
                                    db, log, system_user_id) -> None:
    """An unknown VA value is kept as a note on the node so nothing from the export is lost."""
    if raw and not mapped:
        log(f'        WARNING: unknown förvaringsenhetstyp "{raw}" — kept as a note')
        _va_add_note(node_id, 'general', f'Förvaringsenhetstyp i Visual Arkiv: {raw}', db, system_user_id)


def _year_to_date(year_str: str | None, end: bool = False):
    from datetime import date as date_cls
    if not year_str or not year_str.strip():
        return None
    m = re.search(r'\d{4}', year_str)
    if not m:
        return None
    year = int(m.group())
    if year > 2400:
        return None
    if end:
        return date_cls(year, 12, 31)
    return date_cls(year, 1, 1)




def _get_system_user_id(institution_id: int, db) -> int | None:
    from app.models.institution import user_institution_association
    import sqlalchemy as sa
    return db.session.execute(
        sa.select(user_institution_association.c.user_id).where(
            user_institution_association.c.institution_id == institution_id
        ).limit(1)
    ).scalar()


def _parse_senastenot(value):
    """'2013-10-16/Axel' -> (date, editor). Only splits into structured parts
    when the leading segment genuinely looks like a date; an unexpected
    format is kept as raw text rather than mis-parsed into the wrong field."""
    if not value or not value.strip():
        return None, None
    value = value.strip()
    if '/' in value:
        date_part, editor_part = value.split('/', 1)
        date_part = date_part.strip()
        editor_part = editor_part.strip() or None
        if re.match(r'^\d{4}-\d{2}-\d{2}$', date_part):
            return date_part, editor_part
        return None, value
    if re.match(r'^\d{4}-\d{2}-\d{2}$', value):
        return value, None
    return None, value


def _log_import_event(node_id: int, description: str, db, system_user_id,
                      change_type: str = 'import', after_data: dict | None = None):
    """Record a NodeChange entry so the History tab shows where this record
    came from. This is an append-only audit log by design — re-importing the
    same export logs a fresh entry each run rather than collapsing/upserting,
    since each import run is a real, distinct event worth keeping a trace of.
    Skips (rather than crashes the import) if no user can be attributed,
    since created_by_id is required on NodeChange.
    """
    if system_user_id is None:
        return
    from app.models.node import NodeChange
    db.session.add(NodeChange(
        node_id=node_id,
        change_type=change_type,
        description=description,
        before_data={},
        after_data=after_data or {},
        created_by_id=system_user_id,
    ))


def _get_or_create_va_scheme(institution_id: int, db):
    """The 'Visual Arkiv ID' identifier scheme, shared by agents and
    resources (nodes) — one scheme, used from both flexible-identifier
    tables, get-or-create so re-running the import doesn't create dupes.
    """
    from app.models.node import IdentifierScheme
    import sqlalchemy as sa
    scheme = db.session.execute(
        sa.select(IdentifierScheme).where(
            IdentifierScheme.institution_id == institution_id,
            IdentifierScheme.name == 'Visual Arkiv ID',
        )
    ).scalars().first()
    if not scheme:
        scheme = IdentifierScheme(
            institution_id=institution_id,
            name='Visual Arkiv ID',
            description='Original record ID (_ID_Org) from a Visual Arkiv 7 export.',
        )
        db.session.add(scheme)
        db.session.flush()
    return scheme


def _find_by_va_identifier(model_cls, related_attr: str, scheme, value: str, db):
    """Look up the node/agent already carrying this Visual Arkiv ID, if any —
    used to recognise a record across repeated imports of the same export."""
    import sqlalchemy as sa
    ident = db.session.execute(
        sa.select(model_cls).where(
            model_cls.scheme_id == scheme.id,
            model_cls.value == value,
        )
    ).scalars().first()
    return getattr(ident, related_attr) if ident else None


def _upsert_va_identifier(model_cls, fk_field: str, entity_id: int, scheme,
                          value: str, db, log, entity_label: str, created_by_id=None):
    """Get-or-create a NodeIdentifier/AgentIdentifier row for (entity, scheme),
    so re-importing the same export updates the existing identifier rather
    than duplicating it. Identifier values are unique per scheme GLOBALLY
    (see uq_identifier_value_per_scheme) — if the source export somehow has
    the same _ID_Org attached to two different records, the second is
    skipped with a warning instead of crashing the whole import.
    """
    import sqlalchemy as sa

    existing_for_entity = db.session.execute(
        sa.select(model_cls).where(
            getattr(model_cls, fk_field) == entity_id,
            model_cls.scheme_id == scheme.id,
        )
    ).scalars().first()

    clash = db.session.execute(
        sa.select(model_cls).where(
            model_cls.scheme_id == scheme.id,
            model_cls.value == value,
        )
    ).scalars().first()

    if existing_for_entity:
        if existing_for_entity.value == value:
            return
        if clash and getattr(clash, fk_field) != entity_id:
            log(f'    WARNING: Visual Arkiv ID {value} is already used by another '
                f'{entity_label} — not reassigning')
            return
        existing_for_entity.value = value
        return

    if clash:
        log(f'    WARNING: Visual Arkiv ID {value} is already used by another '
            f'{entity_label} — skipping')
        return

    kwargs = {fk_field: entity_id, 'scheme_id': scheme.id, 'value': value}
    if created_by_id is not None:
        kwargs['created_by_id'] = created_by_id
    db.session.add(model_cls(**kwargs))


# ─── Alternative names (Arkivb_Tidnamn) ───────────────────────────────

_VA_FORMER_NAME_TYPES = ('tidigare namn', 'former name')
_VA_NAME_SEPARATORS = re.compile(r'[\r\n;]+')


def _split_va_names(raw: str) -> list[str]:
    """Arkivb_Tidnamn is free text; several names are put on separate lines
    or separated by semicolons."""
    seen: set[str] = set()
    names: list[str] = []
    for part in _VA_NAME_SEPARATORS.split(raw or ''):
        name = part.strip()[:500]
        if name and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    return names


def _get_or_create_former_name_type(institution_id: int, db, log):
    from app.models.agent import AgentNameFormType
    import sqlalchemy as sa

    existing = db.session.execute(
        sa.select(AgentNameFormType).where(
            AgentNameFormType.institution_id == institution_id,
            sa.func.lower(AgentNameFormType.name).in_(_VA_FORMER_NAME_TYPES),
        )
    ).scalars().first()
    if existing:
        return existing

    created = AgentNameFormType(
        institution_id=institution_id,
        name=_VA_FORMER_NAME_TYPES[0],
        description='Namn som användes före det nuvarande',
    )
    db.session.add(created)
    db.session.flush()
    log(f'  Created name form type: {created.name}')
    return created


def _import_name_forms(el, agent, institution_id: int, db, log, system_user_id=None) -> int:
    """Adds each name in Arkivb_Tidnamn as a 'tidigare namn' name form.
    Names already on the agent (as name, authorized form or name form) are skipped."""
    from app.models.agent import AgentNameForm

    names = _split_va_names(_txt(el, 'Arkivb_Tidnamn'))
    if not names:
        return 0

    known = {nf.name.lower() for nf in agent.name_forms}
    known.update(n.lower() for n in (agent.name, agent.authorized_form) if n)

    name_type = None
    added = 0
    for name in names:
        if name.lower() in known:
            continue
        if name_type is None:
            name_type = _get_or_create_former_name_type(institution_id, db, log)
        agent.name_forms.append(AgentNameForm(
            type_id=name_type.id,
            name=name,
            created_by_id=system_user_id,
        ))
        known.add(name.lower())
        added += 1
        log(f'    Added name form ({name_type.name}): {name}')

    return added


def _import_agent(el, institution_id: int, force: bool, db, log) -> tuple:
    from app.models.agent import Agent, AgentType, AgentNote, AgentIdentifier
    import sqlalchemy as sa
    system_user_id = _get_system_user_id(institution_id, db)

    name           = _txt(el, 'Arkivb_Namn') or _txt(el, 'Arkivb_NamnUtskr') or 'Unknown'
    ips_type       = _txt(el, 'Arkivb_IPSTyp', 'I')
    agent_type_str = _ips_to_agent_type(ips_type)
    date_from      = _txt(el, 'Arkivb_Verksamf') or None
    date_to        = _txt(el, 'Arkivb_Verksamt') or None
    description    = _txt(el, 'Arkivb_Sammanfattning') or None
    arkivb_id_org  = _txt(el, 'Arkivb_ID_Org') or None

    existing = db.session.execute(
        sa.select(Agent).where(
            Agent.institution_id == institution_id,
            Agent.name == name,
        )
    ).scalars().first()

    if existing and not force:
        log(f'  Agent exists (skipping): {name}')
        return existing, False, 0

    if existing and force:
        agent = existing
        agent.date_from = date_from
        agent.date_to = date_to
        agent.description = description
        created = False
        log(f'  Updated agent: {name}')
    else:
        agent = Agent(
            institution_id=institution_id,
            name=name,
            authorized_form=name,
            agent_type=AgentType(agent_type_str),
            date_from=date_from,
            date_to=date_to,
            description=description,
        )
        db.session.add(agent)
        db.session.flush()
        created = True
        log(f'  Created agent: {name}')

    if arkivb_id_org:
        va_scheme = _get_or_create_va_scheme(institution_id, db)
        _upsert_va_identifier(
            AgentIdentifier, 'agent_id', agent.id, va_scheme, arkivb_id_org,
            db, log, 'agent', created_by_id=system_user_id,
        )

    historik = _txt(el, './/Historik_Historik')
    if historik:
        existing_note = db.session.execute(
            sa.select(AgentNote).where(
                AgentNote.agent_id == agent.id,
                AgentNote.note_type == 'history',
            )
        ).scalars().first()
        if existing_note:
            existing_note.content = historik
        else:
            db.session.add(AgentNote(
                agent_id=agent.id,
                note_type='history',
                content=historik,
                created_by_id=system_user_id,
            ))

    name_forms_added = _import_name_forms(el, agent, institution_id, db, log, system_user_id)

    return agent, created, name_forms_added




def _import_arkiv(el, agent, institution_id: int, ht, db, log, system_user_id=None) -> object:
    from app.models.node import Node, NodeNote, NodeIdentifier
    import sqlalchemy as sa

    name         = _txt(el, 'Arkiv_Namn') or _txt(el, 'Arkiv_NamnUtskr') or 'Untitled'
    nr           = _txt(el, 'Arkiv_Nr', '1')
    date_from    = _txt(el, 'Arkiv_Tidarkivf') or None
    date_to      = _txt(el, 'Arkiv_Tidarkivt') or None
    notes_txt    = _txt(el, 'Arkiv_Anteckningar') or None
    placering    = _txt(el, 'Arkiv_Placering') or None
    sekretess    = _txt(el, 'Arkiv_Sekretess', '0')
    extent       = _hyllmeter(_txt(el, 'Arkiv_HyllmeterMetric'))
    arkiv_id_org = _txt(el, 'Arkiv_ID_Org') or None
    senastenot   = _txt(el, 'Arkiv_Senastenot') or None

    access_conditions = _va_access_conditions(sekretess, _txt(el, 'Arkiv_SekretessText'))
    metadata = _va_metadata(placement_note=placering)

    va_scheme = None
    existing_node = None
    if arkiv_id_org:
        va_scheme = _get_or_create_va_scheme(institution_id, db)
        candidate = _find_by_va_identifier(NodeIdentifier, 'node', va_scheme, arkiv_id_org, db)
        if candidate and candidate.institution_id == institution_id:
            existing_node = candidate

    if existing_node and existing_node.hierarchy_type_id != ht.id:
        from app.models import HierarchyType
        other = db.session.get(HierarchyType, existing_node.hierarchy_type_id)
        raise ValueError(
            f'arkiv "{name}" (Visual Arkiv ID {arkiv_id_org}) is already imported into '
            f'"{other.name if other else existing_node.hierarchy_type_id}" as {existing_node.ref_code}, '
            f'not "{ht.name}". Delete it first or import with the other --target.'
        )

    if existing_node:
        node = existing_node
        node.level_of_description = ht.level(ROLE_ARKIV)
        node.title = name
        node.date_start = _year_to_date(date_from)
        node.date_end = _year_to_date(date_to, end=True)
        node.description = None
        node.extent = extent
        node.access_conditions = access_conditions
        node.metadata_spec = {**(node.metadata_spec or {}), **metadata}
        log(f'    {node.level_of_description}: {node.ref_code} -- {name} (updated, Visual Arkiv ID {arkiv_id_org})')
    else:
        # The Visual Arkiv record id is stable and unique within one VA database,
        # unlike Arkiv_Nr which is only unique per archive creator.
        base_ref = arkiv_id_org or nr
        local_ref = _make_unique_ref(base_ref, institution_id, None, db, Node)
        if local_ref != base_ref:
            log(f'    WARNING: reference {base_ref} is already in use at the top level, '
                f'arkiv "{name}" gets {local_ref} instead')
        node = Node(
            institution_id=institution_id,
            parent_id=None,
            local_ref=local_ref,
            title=name,
            level_of_description=ht.level(ROLE_ARKIV),
            hierarchy_type_id=ht.id,
            date_start=_year_to_date(date_from),
            date_end=_year_to_date(date_to, end=True),
            extent=extent,
            access_conditions=access_conditions,
            metadata_spec=metadata,
        )
        from app.models import Institution as _Inst
        _inst = db.session.get(_Inst, institution_id)
        node.ref_code = f'{_inst.ref_prefix}/{local_ref}'
        db.session.add(node)
        db.session.flush()
        log(f'    {node.level_of_description}: {node.ref_code} -- {name}')

    if arkiv_id_org:
        _upsert_va_identifier(
            NodeIdentifier, 'node_id', node.id, va_scheme, arkiv_id_org,
            db, log, 'resource', created_by_id=system_user_id,
        )

    if senastenot:
        va_date, va_editor = _parse_senastenot(senastenot)
        if va_date and va_editor:
            desc = f'Last edited in Visual Arkiv on {va_date} by {va_editor}.'
        elif va_date:
            desc = f'Last edited in Visual Arkiv on {va_date}.'
        elif va_editor:
            desc = f'Last edited in Visual Arkiv: {va_editor}.'
        else:
            desc = None
        if desc:
            _log_import_event(node.id, desc, db, system_user_id,
                             change_type='external_edit',
                             after_data={'senastenot': senastenot, 'date': va_date, 'editor': va_editor})

    _log_import_event(
        node.id,
        'Updated from a Visual Arkiv 7 import.' if existing_node else 'Created from a Visual Arkiv 7 import.',
        db, system_user_id,
        after_data={'arkiv_id_org': arkiv_id_org} if arkiv_id_org else None,
    )




    def _upsert_note(note_type, content):
        if not content:
            return
        existing = db.session.execute(
            sa.select(NodeNote).where(
                NodeNote.node_id == node.id,
                NodeNote.note_type == note_type,
            )
        ).scalars().first()
        if existing:
            existing.content = content
        else:
            db.session.add(NodeNote(node_id=node.id, note_type=note_type,
                                    content=content, created_by_id=system_user_id))

    _upsert_note('general', notes_txt)
    _upsert_note('administrative_history', _txt(el, 'Arkiv_Historik'))

    return node




def _build_serie_node(el, parent_node, level_name, local_ref, institution_id, ht, db, log, system_user_id=None):
    """Create a single Serie / Underserie / Under-underserie node from <SerieAA>."""
    from app.models.node import Node

    title     = _txt(el, 'Serie_Serierubrik') or 'Untitled series'
    notes_txt = _txt(el, 'Serie_Anmerkning') or None
    placering = _txt(el, 'Serie_Placering') or None
    sekretess = _txt(el, 'Serie_Sekretess', '0')
    gallr_ar  = _txt(el, 'Serie_GallrasAr') or None
    gallr_txt = _txt(el, 'Serie_GallrasText') or None

    node = Node(
        institution_id=institution_id,
        parent_id=parent_node.id,
        local_ref=local_ref,
        title=title,
        level_of_description=level_name,
        hierarchy_type_id=ht.id,
        access_conditions=_va_access_conditions(sekretess, _txt(el, 'Serie_SekretessText')),
        metadata_spec=_va_metadata(placement_note=placering, disposal_year=gallr_ar),
    )
    node.ref_code = f'{parent_node.ref_code}/{local_ref}'
    db.session.add(node)
    db.session.flush()

    _va_add_note(node.id, 'general', notes_txt, db, system_user_id)
    _va_add_note(node.id, 'appraisal', gallr_txt, db, system_user_id)

    _log_import_event(node.id, 'Created from a Visual Arkiv 7 import.', db, system_user_id)

    log(f'      {level_name}: {node.ref_code} -- {title}')
    return node


def _import_series_flat(arkiv_el, fonds_node, institution_id, ht, db, log, system_user_id, stats):
    """Import all SerieAA as Serie directly under Arkiv (no --parse-codes)."""
    from app.models.node import Node

    for serie_el in arkiv_el.findall('.//SerieAA'):
        code      = _serie_code(serie_el)
        local_ref = _make_unique_ref(code, institution_id, fonds_node.id, db, Node)
        serie     = _build_serie_node(
            serie_el, fonds_node, ht.level(ROLE_SERIE), local_ref,
            institution_id, ht, db, log, system_user_id
        )
        stats['series_created'] += 1

        for vol_idx, volym_el in enumerate(serie_el.findall('.//Volym'), start=1):
            _import_volym(volym_el, serie, institution_id, ht, db, log, vol_idx, system_user_id)
            stats['volumes_created'] += 1


def _import_series_parsed(arkiv_el, fonds_node, institution_id, ht, db, log, system_user_id, stats):
    """
    Import SerieAA building a real tree from Y / Y+Z / Y+Z+A code structure.

    Y        -> Serie            (child of Arkiv)
    Y+Z      -> Underserie       (child of Y)
    Y+Z+A    -> Under-underserie (child of Y+Z)

    If a parent code is missing from the export a stub node is created.
    """
    from app.models.node import Node

    series_els: dict[str, object] = {}
    for serie_el in arkiv_el.findall('.//SerieAA'):
        series_els[_serie_code(serie_el)] = serie_el

    serie_nodes: dict[str, Node] = {}

    def _get_or_create_parent(parent_code: str, parent_level: str, grandparent) -> object:
        if parent_code in serie_nodes:
            return serie_nodes[parent_code]
        local_ref = _make_unique_ref(parent_code, institution_id, grandparent.id, db, Node)
        stub = Node(
            institution_id=institution_id,
            parent_id=grandparent.id,
            local_ref=local_ref,
            title=parent_code,
            level_of_description=parent_level,
            hierarchy_type_id=ht.id,
        )
        stub.ref_code = f'{grandparent.ref_code}/{local_ref}'
        db.session.add(stub)
        db.session.flush()
        serie_nodes[parent_code] = stub
        _log_import_event(stub.id, 'Created from a Visual Arkiv 7 import (inferred parent).',
                          db, system_user_id)
        log(f'      {parent_level} (stub): {stub.ref_code} -- {parent_code}')
        return stub

    def _sort_key(code):
        y, z, a = _serie_parts(series_els[code])
        return (y, z or '', a or '')

    for code in sorted(series_els.keys(), key=_sort_key):
        serie_el = series_els[code]
        y, z, a  = _serie_parts(serie_el)

        if z and a:
            serie_node  = _get_or_create_parent(y, ht.level(ROLE_SERIE), fonds_node)
            parent_node = _get_or_create_parent(y + z, ht.level(ROLE_UNDERSERIE), serie_node)
            level_name  = ht.level(ROLE_UNDERUNDERSERIE)
        elif z:
            parent_node = _get_or_create_parent(y, ht.level(ROLE_SERIE), fonds_node)
            level_name  = ht.level(ROLE_UNDERSERIE)
        else:
            parent_node = fonds_node
            level_name  = ht.level(ROLE_SERIE)

        local_ref = _make_unique_ref(code, institution_id, parent_node.id, db, Node)
        node = _build_serie_node(
            serie_el, parent_node, level_name, local_ref,
            institution_id, ht, db, log, system_user_id
        )
        serie_nodes[code] = node
        stats['series_created'] += 1

        for vol_idx, volym_el in enumerate(serie_el.findall('.//Volym'), start=1):
            _import_volym(volym_el, node, institution_id, ht, db, log, vol_idx, system_user_id)
            stats['volumes_created'] += 1


def _import_volym(el, serie_node, institution_id: int, ht, db, log, vol_idx: int, system_user_id=None) -> object:
    """Create a Volym node from <Volym> (allmänna arkivschemat)."""
    from app.models.node import Node

    volnr     = _txt(el, 'Volym_Volnr') or str(vol_idx)
    date_from = _txt(el, 'Volym_TidFrom') or None
    date_to   = _txt(el, 'Volym_TidTom') or None
    anm       = _clean(_txt(el, 'Volym_Anm'))
    anmerkn   = _clean(_txt(el, 'Volym_Anmerkningar'))
    placering = _txt(el, 'Volym_Placering') or None
    sekretess = _txt(el, 'Volym_Sekretess', '0')
    gallr_ar  = _txt(el, 'Volym_GallrasAr') or None
    gallr_txt = _txt(el, 'Volym_GallrasText') or None
    forvtyp, forvtyp_raw = _va_storage_unit_type(_txt_any(
        el, 'Volyml_FörvaringsenhetTyp', 'Volyml_ForvaringsenhetTyp',
        'Volym_FörvaringsenhetTyp', 'Volym_ForvaringsenhetTyp',
    ))

    title     = f'Vol. {volnr}'
    local_ref = _make_unique_ref(volnr, institution_id, serie_node.id, db, Node)

    node = Node(
        institution_id=institution_id,
        parent_id=serie_node.id,
        local_ref=local_ref,
        title=title,
        level_of_description=ht.level(ROLE_VOLYM),
        hierarchy_type_id=ht.id,
        date_start=_year_to_date(date_from),
        date_end=_year_to_date(date_to, end=True),
        scope_and_content=anm,
        extent=_va_extent(_txt(el, 'Volym_OmfMgd'), _txt(el, 'Volym_OmfEnhet')),
        access_conditions=_va_access_conditions(sekretess, _txt(el, 'Volym_SekretessText')),
        metadata_spec=_va_metadata(
            storage_unit_type=forvtyp,
            placement_note=placering,
            disposal_year=gallr_ar,
        ),
    )
    node.ref_code = f'{serie_node.ref_code}/{local_ref}'
    db.session.add(node)
    db.session.flush()
    _log_import_event(node.id, 'Created from a Visual Arkiv 7 import.', db, system_user_id)

    if anmerkn and anmerkn != anm:
        _va_add_note(node.id, 'general', anmerkn, db, system_user_id)
    _va_add_note(node.id, 'appraisal', gallr_txt, db, system_user_id)
    _note_unknown_storage_unit_type(node.id, forvtyp_raw, forvtyp, db, log, system_user_id)

    log(f'        {node.level_of_description}: {node.ref_code} -- {title}')
    return node


def _ensure_klass_root(institution_id: int, ht, version_label: str, db, log, system_user_id=None) -> object:
    """
    Find or create the root Classification node 'Klassificeringsstruktur'.
    All KlassStrukt nodes are parented under this root.
    """
    from app.models.classification import Classification
    import sqlalchemy as sa

    root_name = 'Klassificeringsstruktur'
    root_code = re.sub(r'[^A-Za-z0-9-]', '-', version_label)[:50]

    existing = db.session.execute(
        sa.select(Classification).where(
            Classification.institution_id == institution_id,
            Classification.parent_id == None,
            Classification.hierarchy_type_id == ht.id,
            Classification.code == root_code,
        )
    ).scalars().first()

    if existing:
        return existing

    root = Classification(
        institution_id=institution_id,
        name=root_name,
        code=root_code,
        level_name='Klassificeringsstruktur',
        hierarchy_type_id=ht.id,
        parent_id=None,
        status='published',
        version_label=version_label,
        created_by_id=system_user_id,
    )
    db.session.add(root)
    db.session.flush()
    log(f'      Classification root: {root_name} ({version_label})')
    return root


def _import_klass_strukt_tree(arkiv_el, institution_id: int, ht, db, log, system_user_id=None) -> dict[str, object]:
    """
    Parse all <KlassStrukt> elements nested inside <Arkiv> and create
    Classification rows under a root 'Klassificeringsstruktur' node.

    Levels:  Nivaa 0 -> Verksamhetsomrade
             Nivaa 1 -> Processgrupp
             Nivaa 2 -> Process

    Returns dict: Strukturenhet -> Classification instance.
    """
    from app.models.classification import Classification
    import sqlalchemy as sa

    klass_ver_el  = arkiv_el.find('KlassStruktVersion')
    version_label = (
        _txt(klass_ver_el, 'KlassStruktVer_KlassStruktVersion', 'KS')
        if klass_ver_el is not None else 'KS'
    )

    root = _ensure_klass_root(institution_id, ht, version_label, db, log, system_user_id)
    strukt_map: dict[str, Classification] = {}

    def _process_klass_el(el, parent_classification):
        strukturenhet = _txt(el, 'KlassStrukt_Strukturenhet')
        namn          = _txt(el, 'KlassStrukt_StruktNamn')
        nivaa         = _txt(el, 'KlassStrukt_Nivaa', '0')

        if not strukturenhet or not namn:
            return

        level_name = _nivaa_to_level_name(nivaa)
        code       = strukturenhet.split('.')[-1].lstrip('0') or '0'

        existing = db.session.execute(
            sa.select(Classification).where(
                Classification.institution_id == institution_id,
                Classification.code == code,
                Classification.parent_id == parent_classification.id,
                Classification.hierarchy_type_id == ht.id,
            )
        ).scalars().first()

        if existing:
            strukt_map[strukturenhet] = existing
        else:
            c = Classification(
                institution_id=institution_id,
                name=namn,
                code=code,
                level_name=level_name,
                hierarchy_type_id=ht.id,
                parent_id=parent_classification.id,
                status='published',
                version_label=version_label,
                created_by_id=system_user_id,
            )
            db.session.add(c)
            db.session.flush()
            strukt_map[strukturenhet] = c
            log(f'      Classification: {strukturenhet} -- {namn}')

        for child_el in el.findall('KlassStrukt'):
            _process_klass_el(child_el, strukt_map[strukturenhet])

    for top_el in arkiv_el.findall('KlassStrukt'):
        _process_klass_el(top_el, root)

    return strukt_map


def _resolve_hs_classification(hs_el, strukt_map: dict) -> object | None:
    """
    Resolve Classification for a HandlingsSlag via HS_StrukturSort.
    '0000100000.0000500000' -> strukturenhet '00001.00005'
    """
    struktur_sort = _txt(hs_el, 'HS_StrukturSort')
    if not struktur_sort or not strukt_map:
        return None
    try:
        segments      = struktur_sort.split('.')
        ident_parts   = [seg[:5] for seg in segments if seg.strip('0')]
        if not ident_parts:
            return None
        strukturenhet = '.'.join(ident_parts)
        return strukt_map.get(strukturenhet)
    except Exception:
        return None


def _link_node_to_classification(node, classification, db) -> None:
    from app.models.classification import classification_node_association
    import sqlalchemy as sa

    if classification is None:
        return
    exists = db.session.execute(
        sa.select(classification_node_association).where(
            classification_node_association.c.classification_id == classification.id,
            classification_node_association.c.node_id == node.id,
        )
    ).first()
    if not exists:
        db.session.execute(
            classification_node_association.insert().values(
                classification_id=classification.id,
                node_id=node.id,
            )
        )




def _build_handlingsslag_node(hs_el, parent_node, institution_id, ht, strukt_map,
                               db, log, system_user_id, level_name: str) -> object:
    """Create a Handlingsslag node from <HandlingsSlag> and link it to its Classification."""
    from app.models.node import Node

    namn      = _txt(hs_el, 'HS_Namn') or 'Untitled'
    struktur  = _txt(hs_el, 'HS_Struktur') or ''
    beskr     = _clean(_txt(hs_el, 'HS_Beskr'))
    anm       = _txt(hs_el, 'HS_Anmerkning') or None
    placering = _txt(hs_el, 'HS_Placering') or None
    sekretess = _txt(hs_el, 'HS_Sekretess', '0')
    gallr_ar  = _txt(hs_el, 'HS_GallrasAr') or None
    gallr_txt = _txt(hs_el, 'HS_GallrasText') or None

    local_ref = _make_unique_ref(
        struktur or namn[:20], institution_id, parent_node.id, db, Node
    )

    node = Node(
        institution_id=institution_id,
        parent_id=parent_node.id,
        local_ref=local_ref,
        title=namn,
        level_of_description=level_name,
        hierarchy_type_id=ht.id,
        description=beskr,
        access_conditions=_va_access_conditions(sekretess, _txt(hs_el, 'HS_SekretessText')),
        metadata_spec=_va_metadata(placement_note=placering, disposal_year=gallr_ar),
    )
    node.ref_code = f'{parent_node.ref_code}/{local_ref}'
    db.session.add(node)
    db.session.flush()
    _log_import_event(node.id, 'Created from a Visual Arkiv 7 import.', db, system_user_id)

    _va_add_note(node.id, 'general', anm, db, system_user_id)
    _va_add_note(node.id, 'appraisal', gallr_txt, db, system_user_id)

    classification = _resolve_hs_classification(hs_el, strukt_map)
    if classification:
        _link_node_to_classification(node, classification, db)
        log(f'      {level_name}: {node.ref_code} -- {namn} -> [{classification.get_full_code()}]')
    else:
        log(f'      {level_name}: {node.ref_code} -- {namn}')

    return node


def _import_handlingsslag_flat(hs_grupp, fonds_node, institution_id, ht,
                                strukt_map, db, log, system_user_id, stats):
    """Import all HandlingsSlag as Handlingsslag directly under Arkiv (no --parse-codes)."""
    for hs_el in hs_grupp.findall('HandlingsSlag'):
        hs_node = _build_handlingsslag_node(
            hs_el, fonds_node, institution_id, ht, strukt_map,
            db, log, system_user_id, level_name=ht.level(ROLE_HANDLINGSSLAG)
        )
        stats['series_created'] += 1
        for vol_idx, fe_el in enumerate(
            hs_el.findall('.//ForvenhRelGrupp/FörvaringsenhetRel'), start=1
        ):
            _import_forvenhrel(fe_el, hs_node, institution_id, ht, db, log, vol_idx, system_user_id)
            stats['volumes_created'] += 1


def _import_handlingsslag_parsed(hs_grupp, fonds_node, institution_id, ht,
                                  strukt_map, db, log, system_user_id, stats):
    """
    Import HandlingsSlag building a tree from HS_Struktur dot-notation (--parse-codes).

    HS_Struktur '1'     -> Handlingsslag            under Arkiv
    HS_Struktur '1.1'   -> Underhandlingsslag       under '1'
    HS_Struktur '1.1.1' -> Under-underhandlingsslag under '1.1'

    A handlingsslag is placed under its nearest ancestor present in the export.
    Deeper than three levels it is placed beside its parent, since a level
    cannot be a child of itself.
    """
    hs_list = hs_grupp.findall('HandlingsSlag')
    struktur_nodes: dict[str, tuple[object, int]] = {}

    def _sort_key(el):
        s = _txt(el, 'HS_Struktur', '')
        try:
            return tuple(float(p) for p in s.split('.'))
        except ValueError:
            return (0,)

    for hs_el in sorted(hs_list, key=_sort_key):
        struktur = _txt(hs_el, 'HS_Struktur', '').strip()
        parts = struktur.split('.') if struktur else []

        parent_node, parent_depth = fonds_node, 0
        for i in range(len(parts) - 1, 0, -1):
            entry = struktur_nodes.get('.'.join(parts[:i]))
            if entry and entry[1] < len(HS_ROLES):
                parent_node, parent_depth = entry
                break

        if len(parts) > len(HS_ROLES):
            log(f'      WARNING: handlingsslag {struktur} is deeper than {len(HS_ROLES)} levels '
                f'— placed as {ht.level(HS_ROLES[parent_depth])}')

        depth = parent_depth + 1
        node = _build_handlingsslag_node(
            hs_el, parent_node, institution_id, ht, strukt_map,
            db, log, system_user_id, level_name=ht.level(HS_ROLES[depth - 1])
        )
        stats['series_created'] += 1

        if struktur:
            struktur_nodes[struktur] = (node, depth)

        for vol_idx, fe_el in enumerate(
            hs_el.findall('.//ForvenhRelGrupp/FörvaringsenhetRel'), start=1
        ):
            _import_forvenhrel(fe_el, node, institution_id, ht, db, log, vol_idx, system_user_id)
            stats['volumes_created'] += 1


def _import_forvenhrel(el, serie_node, institution_id: int, ht, db, log,
                        vol_idx: int, system_user_id=None) -> object:
    """Create a Förvaringsenhet node from <FörvaringsenhetRel> (verksamhetsbaserad arkivredovisning)."""
    from app.models.node import Node

    beteckning = _txt(el, 'ForvenhRel_Beteckning') or str(vol_idx)
    date_from  = _txt(el, 'ForvenhRel_TidFrom') or None
    date_to    = _txt(el, 'ForvenhRel_TidTom') or None
    anm        = _clean(_txt(el, 'ForvenhRel_Anm'))
    anmerkn    = _clean(_txt(el, 'ForvenhRel_Anmerkningar'))
    placering  = _txt(el, 'ForvenhRel_Placering') or None
    sekretess  = _txt(el, 'ForvenhRel_Sekretess', '0')
    gallr_ar   = _txt(el, 'ForvenhRel_GallrasAr') or None
    gallr_txt  = _txt(el, 'ForvenhRel_GallrasText') or None
    forvtyp, forvtyp_raw = _va_storage_unit_type(_txt_any(
        el, 'ForvenhRel_FörvaringsenhetTyp', 'ForvenhRel_ForvaringsenhetTyp',
    ))

    title     = f'Vol. {beteckning}'
    ref_base  = beteckning if beteckning != '-' else str(vol_idx)
    local_ref = _make_unique_ref(ref_base, institution_id, serie_node.id, db, Node)

    node = Node(
        institution_id=institution_id,
        parent_id=serie_node.id,
        local_ref=local_ref,
        title=title,
        level_of_description=ht.level(ROLE_FORVARINGSENHET),
        hierarchy_type_id=ht.id,
        date_start=_year_to_date(date_from),
        date_end=_year_to_date(date_to, end=True),
        scope_and_content=anm,
        extent=_va_extent(_txt(el, 'ForvenhRel_OmfMgd'), _txt(el, 'ForvenhRel_OmfEnhet')),
        access_conditions=_va_access_conditions(sekretess, _txt(el, 'ForvenhRel_SekretessText')),
        metadata_spec=_va_metadata(
            storage_unit_type=forvtyp,
            placement_note=placering,
            disposal_year=gallr_ar,
        ),
    )
    node.ref_code = f'{serie_node.ref_code}/{local_ref}'
    db.session.add(node)
    db.session.flush()
    _log_import_event(node.id, 'Created from a Visual Arkiv 7 import.', db, system_user_id)

    if anmerkn and anmerkn != anm:
        _va_add_note(node.id, 'general', anmerkn, db, system_user_id)
    _va_add_note(node.id, 'appraisal', gallr_txt, db, system_user_id)
    _note_unknown_storage_unit_type(node.id, forvtyp_raw, forvtyp, db, log, system_user_id)

    log(f'        {node.level_of_description}: {node.ref_code} -- {title}')
    return node


def _link_agent_to_node(agent, fonds_node, institution_id: int, db) -> None:
    from app.models.agent import agent_node_association
    import sqlalchemy as sa

    exists = db.session.execute(
        sa.select(agent_node_association).where(
            agent_node_association.c.agent_id == agent.id,
            agent_node_association.c.node_id == fonds_node.id,
        )
    ).first()
    if not exists:
        db.session.execute(
            agent_node_association.insert().values(
                agent_id=agent.id,
                node_id=fonds_node.id,
                relation_type='creator',
            )
        )




def _detect_schema(arkiv_el) -> str:
    """Return 'klass' if classification-based, else 'aa'."""
    if arkiv_el.find('KlassStrukt') is not None:
        return 'klass'
    if arkiv_el.find('HandlingsslagGrupp') is not None:
        return 'klass'
    return 'aa'




def _stream_import(filepath: str, institution_id: int, force_agents: bool,
                   dry_run: bool, batch_size: int, parse_codes: bool, target: str, db, log) -> dict:
    stats = {
        'agents_created': 0, 'agents_skipped': 0,
        'name_forms_created': 0,
        'fonds_created': 0,
        'classifications_created': 0,
        'series_created': 0, 'volumes_created': 0,
        'errors': [],
    }

    hierarchies: dict[str, VATarget] = {}
    templates: dict[str, object] = {}

    def get_hierarchy(schema_key: str) -> VATarget:
        spec = TARGET_SPECS[target][schema_key]
        if spec['name'] not in hierarchies:
            hierarchies[spec['name']] = _ensure_va_hierarchy(institution_id, spec, db, log, templates)
        return hierarchies[spec['name']]

    from lxml import etree as lxmletree

    context = lxmletree.iterparse(filepath, events=('start', 'end'), recover=True)

    current_arkivbildare = None
    depth = 0
    inside = False
    arkivbildare_count = 0

    for event, el in context:
        tag = el.tag.split('}')[-1] if '}' in el.tag else el.tag

        if event == 'start' and tag == 'Arkivbildare':
            inside = True
            depth = 1
            current_arkivbildare = el
            continue

        if inside:
            if event == 'start':
                depth += 1
            elif event == 'end':
                depth -= 1
                if depth == 0:
                    inside = False
                    arkivbildare_count += 1
                    log(f'\nProcessing Arkivbildare #{arkivbildare_count}...')

                    try:
                        if not dry_run:
                            _process_arkivbildare(
                                current_arkivbildare, institution_id,
                                force_agents, get_hierarchy, parse_codes, db, log, stats
                            )
                            if arkivbildare_count % batch_size == 0:
                                db.session.flush()
                                log(f'  [flushed at {arkivbildare_count}]')
                        else:
                            _dry_run_arkivbildare(current_arkivbildare, target, log, stats)

                    except Exception as e:
                        name = _txt(current_arkivbildare, 'Arkivb_Namn', '?')
                        msg = f'Error on Arkivbildare "{name}": {e}'
                        stats['errors'].append(msg)
                        log(f'  ERROR: {msg}')
                        if not dry_run:
                            db.session.rollback()
                            hierarchies.clear()
                            templates.clear()

                    current_arkivbildare = None
                    el.clear()

    return stats


def _process_arkivbildare(el, institution_id, force_agents, get_hierarchy, parse_codes, db, log, stats):
    system_user_id = _get_system_user_id(institution_id, db)
    agent, created, name_forms_added = _import_agent(el, institution_id, force_agents, db, log)
    if created:
        stats['agents_created'] += 1
    else:
        stats['agents_skipped'] += 1
    stats['name_forms_created'] += name_forms_added

    for arkiv_el in el.findall('.//Arkiv'):
        schema = _detect_schema(arkiv_el)
        ht = get_hierarchy(schema)

        fonds = _import_arkiv(arkiv_el, agent, institution_id, ht, db, log, system_user_id)
        stats['fonds_created'] += 1
        _link_agent_to_node(agent, fonds, institution_id, db)

        if schema == 'klass':
            strukt_map = _import_klass_strukt_tree(
                arkiv_el, institution_id, ht, db, log, system_user_id
            )
            stats['classifications_created'] += len(strukt_map)

            hs_grupp = arkiv_el.find('HandlingsslagGrupp')
            if hs_grupp is not None:
                importer = _import_handlingsslag_parsed if parse_codes else _import_handlingsslag_flat
                importer(hs_grupp, fonds, institution_id, ht, strukt_map,
                         db, log, system_user_id, stats)
        else:
            importer = _import_series_parsed if parse_codes else _import_series_flat
            importer(arkiv_el, fonds, institution_id, ht, db, log, system_user_id, stats)


def _dry_run_arkivbildare(el, target, log, stats):
    name = _txt(el, 'Arkivb_Namn', '?')
    log(f'  Would import agent: {name}')
    stats['agents_created'] += 1
    for alt_name in _split_va_names(_txt(el, 'Arkivb_Tidnamn')):
        log(f'    Would add name form (tidigare namn): {alt_name}')
        stats['name_forms_created'] += 1
    for arkiv_el in el.findall('.//Arkiv'):
        schema = _detect_schema(arkiv_el)
        log(f'    Would import arkiv into "{TARGET_SPECS[target][schema]["name"]}": '
            f'{_txt(arkiv_el, "Arkiv_Namn", "?")}')
        stats['fonds_created'] += 1
        if schema == 'klass':
            stats['classifications_created'] += len(arkiv_el.findall('.//KlassStrukt'))
            hs_grupp = arkiv_el.find('HandlingsslagGrupp')
            if hs_grupp is not None:
                for hs_el in hs_grupp.findall('HandlingsSlag'):
                    stats['series_created'] += 1
                    for fe_el in hs_el.findall('.//ForvenhRelGrupp/FörvaringsenhetRel'):
                        stats['volumes_created'] += 1
                        _dry_run_storage_unit_type(_txt_any(
                            fe_el, 'ForvenhRel_FörvaringsenhetTyp', 'ForvenhRel_ForvaringsenhetTyp',
                        ), log)
        else:
            for serie_el in arkiv_el.findall('.//SerieAA'):
                stats['series_created'] += 1
                for volym_el in serie_el.findall('.//Volym'):
                    stats['volumes_created'] += 1
                    _dry_run_storage_unit_type(_txt_any(
                        volym_el, 'Volyml_FörvaringsenhetTyp', 'Volyml_ForvaringsenhetTyp',
                        'Volym_FörvaringsenhetTyp', 'Volym_ForvaringsenhetTyp',
                    ), log)


def _dry_run_storage_unit_type(raw: str, log) -> None:
    mapped, raw = _va_storage_unit_type(raw)
    if raw:
        log(f'      Förvaringsenhetstyp: "{raw}" -> {mapped or "(okänd, sparas som anteckning)"}')




def register_visual_arkiv_import(app):
    @app.cli.command('import-visual-arkiv')
    @click.option('--institution-id', required=True, type=int, help='Target institution ID')
    @click.option('--file', 'filepath', required=True, type=click.Path(exists=True),
                  help='Path to Visual Arkiv XML export file')
    @click.option('--force-agents', is_flag=True, default=False,
                  help='Update existing agents instead of skipping them')
    @click.option('--dry-run', is_flag=True, default=False,
                  help='Parse and count without writing to database')
    @click.option('--batch-size', default=50, type=int,
                  help='Flush session every N Arkivbildare (default 50)')
    @click.option('--verbose', is_flag=True, default=False,
                  help='Print every node as it is created')
    @click.option('--target', type=click.Choice([TARGET_VA, TARGET_ISAD]), default=TARGET_VA,
                  show_default=True,
                  help='va: Visual Arkiv – AAS / – VBA hierarchies. '
                       'isad: the institution\'s ISAD(G) hierarchy (Fonds/Series/…/Volume).')
    @click.option('--parse-codes', is_flag=True, default=False,
                  help='Build hierarchical trees from codes. '
                       'AAS: Y+Z becomes a child of Y, Y+Z+A a child of Y+Z. '
                       'VBA: HS_Struktur dot-notation (1.5 becomes a child of 1).')
    def import_visual_arkiv(institution_id, filepath, force_agents, dry_run,
                             batch_size, verbose, target, parse_codes):
        """Import a Visual Arkiv 7 XML export into Kurbits."""
        from app.extensions import db
        from app.models import Institution

        institution = Institution.query.get(institution_id)
        if not institution:
            click.echo(f'ERROR: Institution {institution_id} not found.', err=True)
            sys.exit(1)

        click.echo(f'Visual Arkiv import')
        click.echo(f'  Institution : {institution.name} (ID {institution_id})')
        click.echo(f'  File        : {filepath}')
        click.echo(f'  Dry run     : {dry_run}')
        click.echo(f'  Force agents: {force_agents}')
        click.echo(f'  Target      : {target}')
        click.echo(f'  Parse codes : {parse_codes}')
        click.echo()

        def log(msg):
            if verbose or msg.startswith('\n') or any(
                key in msg for key in ('ERROR', 'WARNING', 'Created', 'Arkiv:', 'Fonds:')
            ):
                click.echo(msg)

        try:
            stats = _stream_import(
                filepath=filepath,
                institution_id=institution_id,
                force_agents=force_agents,
                dry_run=dry_run,
                batch_size=batch_size,
                parse_codes=parse_codes,
                target=target,
                db=db,
                log=log,
            )

            if not dry_run:
                db.session.commit()
                click.echo('\nCommitted.')
            else:
                db.session.rollback()
                click.echo('\nDry run -- no changes written.')

        except Exception as e:
            db.session.rollback()
            click.echo(f'\nFATAL: {e}', err=True)
            import traceback
            traceback.print_exc()
            sys.exit(1)

        click.echo('\n-- Import summary -----------------------------')
        click.echo(f'  Agents created          : {stats["agents_created"]}')
        click.echo(f'  Agents skipped          : {stats["agents_skipped"]}')
        click.echo(f'  Name forms created      : {stats["name_forms_created"]}')
        click.echo(f'  Arkiv created           : {stats["fonds_created"]}')
        click.echo(f'  Classifications created : {stats["classifications_created"]}')
        click.echo(f'  Serier/handlingsslag    : {stats["series_created"]}')
        click.echo(f'  Volymer/förv.enheter    : {stats["volumes_created"]}')
        if stats['errors']:
            click.echo(f'\n  Errors ({len(stats["errors"])}):')
            for err in stats['errors']:
                click.echo(f'    - {err}')
        else:
            click.echo('\n  No errors.')