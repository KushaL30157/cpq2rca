"""Phase 36 (D-154): apply the custom mappings in a migration run.

for_run() is called once per batch. It reads the in-memory cache (cache.py, no Salesforce query for the mappings) and
re-validates every active mapping of the migration against the describes the batch already caches (CapabilityCache).

Custom mappings never fail a job (D-154): the job's result depends on the built-in fields only.
  - a mapping that no longer passes the rules of D-152 is skipped for the batch;
  - a value the target can't hold (too long, not in a restricted picklist, not a number) is left out;
  - custom-mapped fields are not read back or compared after the load.
What was skipped is listed in the job snapshot ("customMappingsSkipped").

An empty MappingSet (no active mappings, or CUSTOM_MAPPINGS_ENABLED off) changes nothing: the plans, CSVs and snapshots
are exactly those of the built-in mapping.

Values are written as strings, as the built-in plan does (Bulk CSV and REST both accept them):
  number   plain decimal ('12', '1250.5')      boolean  'true' / 'false'
  date     'YYYY-MM-DD'                         datetime 'YYYY-MM-DDTHH:MM:SS.mmmZ' (UTC)
  text / picklist  the value as is (trimmed)
"""
import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from app.core.config import Settings, get_settings
from app.mappings import rules
from app.mappings.cache import CACHE, MappingCache
from app.mappings.store import pair_of
from app.migration.values import boolean, day, fmt, number, text

log = logging.getLogger("migration.mappings")


class CustomValueInvalid(ValueError):
    """One record's value can't be written (e.g. not a value of the restricted target picklist): it is left out."""


@dataclass(frozen=True)
class Mapping:
    id: str
    name: str
    pair: rules.Pair
    mapping_type: str
    target_field: str
    source_field: str | None
    constant: str | None
    source_meta: dict | None
    target_meta: dict

    @property
    def label(self) -> str:
        return f"{self.name} ({self.pair.target_object}.{self.target_field})"

    def describe(self) -> dict:
        """What the job snapshot records (D-154): the definition, not the values."""
        out = {"id": self.id[:15], "target": f"{self.pair.target_object}.{self.target_field}", "type": self.mapping_type}
        if self.mapping_type == rules.FIELD_COPY:
            out["source"] = f"{self.pair.source_object}.{self.source_field}"
        else:
            out["constant"] = self.constant
        return out

    def value(self, row: dict) -> str | None:
        if self.mapping_type == rules.CONSTANT:
            return self.constant
        raw = row.get(self.source_field)
        converted = convert(raw, self.source_meta or {}, self.target_meta)
        return check_value(converted, self.target_meta, self.label)


def _iso_datetime(raw) -> str | None:
    value = text(raw)
    if value is None:
        return None
    value = value.replace("Z", "+00:00")
    if len(value) > 5 and value[-5] in "+-" and value[-3] != ":":          # +0000 -> +00:00 (REST format)
        value = f"{value[:-2]}:{value[-2:]}"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    parsed = parsed.astimezone(timezone.utc)
    return parsed.strftime("%Y-%m-%dT%H:%M:%S.") + f"{parsed.microsecond // 1000:03d}Z"


def convert(raw, source_meta: dict, target_meta: dict) -> str | None:
    """A CPQ value (Bulk CSV string or REST JSON value) as the string written to the target. None = no value."""
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None
    s = source_meta.get("type")
    if s == "boolean" or isinstance(raw, bool):
        return "true" if (raw is True or boolean(raw)) else "false"
    if s in rules.NUMBER:
        value = number(str(raw))
        if value is None:
            raise CustomValueInvalid(f"not a number: {raw!r}")
        if target_meta.get("type") in rules.INTEGER:
            return str(int(value))
        return fmt(value)
    if s == "date":
        return day(str(raw)).isoformat()
    if s == "datetime":
        return _iso_datetime(raw)
    return text(raw)


def check_value(value: str | None, target_meta: dict, label: str) -> str | None:
    if value is None:
        return None
    t = target_meta.get("type")
    if t in rules.TEXT_LIKE and len(value) > int(target_meta.get("length") or 0):
        raise CustomValueInvalid(f"{label}: the value is longer than {target_meta.get('length')} characters")
    if t == "picklist" and target_meta.get("restrictedPicklist") and value not in rules.picklist_values(target_meta):
        raise CustomValueInvalid(f"{label}: '{value}' is not a value of the restricted target picklist")
    return value


class MappingSet:
    def __init__(self, mappings: list[Mapping] | None = None, skipped: list[str] | None = None):
        self.mappings = sorted(mappings or [], key=lambda m: (m.pair.key, m.target_field))
        self.skipped = list(skipped or [])      # mappings left out of this batch, and why

    def __bool__(self) -> bool:
        return bool(self.mappings or self.skipped)

    def for_pair(self, pair_key: str) -> list[Mapping]:
        return [m for m in self.mappings if m.pair.key == pair_key]

    def source_fields(self, source_object: str) -> list[str]:
        return sorted({m.source_field for m in self.mappings
                       if m.pair.source_object == source_object and m.mapping_type == rules.FIELD_COPY})

    def values(self, pair_key: str, row: dict, keep_nulls: bool = False, skipped: list[str] | None = None) -> dict:
        """The custom values for one record. A value the target can't hold is left out (empty with keep_nulls) and
        noted in skipped; it never fails the record."""
        out = {}
        for m in self.for_pair(pair_key):
            try:
                value = m.value(row or {})
            except ValueError as e:                  # CustomValueInvalid, or a source value that doesn't parse
                value = None
                note = f"{m.label} on {(row or {}).get('Id') or 'the record'}: {e}"
                log.warning("custom value left out: %s", note)
                if skipped is not None:
                    skipped.append(note)
            if value is not None or keep_nulls:
                out[m.target_field] = value
        return out

    def fields(self, pair_key: str) -> list[str]:
        return [m.target_field for m in self.for_pair(pair_key)]

    def describe(self, *pair_keys: str) -> list[dict]:
        return [m.describe() for m in self.mappings if m.pair.key in pair_keys]

    def summary(self, pair_keys: tuple[str, ...], skipped: list[str]) -> dict | None:
        """What a plan records: the mappings applied and what was left out (batch-level and value-level)."""
        mappings, notes = self.describe(*pair_keys), self.skipped + skipped
        if not mappings and not notes:
            return None
        out = {"mappings": mappings}
        if notes:
            out["skipped"] = notes
        return out

    # ------------------------------------------------------------------ quote migration
    def apply_quote_plan(self, plan, quote: dict, lines_by_id: dict[str, dict]) -> None:
        """Adds the custom values to a built Phase 19 plan (after transform_phase19). Line copies made for ramps and
        bundle segments take their CPQ line's value (baseline lineage). A CPQ line without a value gets an explicit
        empty value, so a segment RCA generates from another line can't keep that line's value."""
        skipped: list[str] = []
        if self.for_pair("quote") or self.for_pair("quote_line"):
            plan.header.update(self.values("quote", quote, skipped=skipped))
            lineage = plan.baseline.lineage or {}
            for key, row in plan.lines.items():
                source = (lineage.get(key) or {}).get("source", key)
                row.update(self.values("quote_line", lines_by_id.get(source, {}), keep_nulls=True, skipped=skipped))
        summary = self.summary(("quote", "quote_line"), skipped)
        if summary:
            summary["fields"] = {"Quote": self.fields("quote"), "QuoteLineItem": self.fields("quote_line")}
        plan.custom = summary

    # ------------------------------------------------------------------ contract migration (36d)
    def apply_contract(self, d, plan, amendment_plans) -> dict | None:
        """Adds the custom values to the built contract plans (contracts/plan.py), before the snapshot and any write:
        the RCA Contract (from the CPQ contract), the initial Order (from the CPQ original order) and its lines, each
        amendment Order (from its CPQ order) and its changed lines. Ramp copies ('<line>#n') take their CPQ line's
        value; bundle 'nochange' parents have no CPQ line of their own and get none. Returns the snapshot summary."""
        skipped: list[str] = []
        lines_by_id = {line["Id"]: line for line in d.lines}

        def line_values(source: str) -> dict:
            return self.values("order_item", lines_by_id.get(source.split("#")[0], {}), skipped=skipped)

        if self.mappings:
            plan.contract.update(self.values("contract", d.contract, skipped=skipped))
            plan.order.update(self.values("order", d.original_order, skipped=skipped))
            for ln in plan.lines:
                ln["record"].update(line_values(ln["source"]))
            for ap in amendment_plans:
                ap.order.update(self.values("order", ap.cpq_order, skipped=skipped))
                for ln in ap.lines:
                    if ln["kind"] != "nochange":
                        ln["record"].update(line_values(ln["source"]))
        return self.summary(("contract", "order", "order_item"), skipped)


def _fields(caps, sobject: str) -> dict[str, dict] | None:
    describe = caps.object(sobject)
    if describe is None:
        return None
    return {f["name"]: f for f in describe.get("fields", []) if not f.get("deprecatedAndHidden")}


def for_run(caps, partition: str, settings: Settings | None = None, cache: MappingCache = CACHE,
            sf_factory=None) -> MappingSet:
    """The batch's mapping set for one migration ('quote' or 'contract'). Mappings that fail their rules are skipped
    (listed in MappingSet.skipped); this never raises for a mapping problem."""
    settings = settings or get_settings()
    if not settings.custom_mappings_enabled:
        return MappingSet()
    if not cache.loaded:
        try:
            cache.ensure_loaded(sf_factory or (lambda: caps.client))
        except Exception as e:  # noqa: BLE001
            note = f"Custom mappings could not be loaded from Salesforce, none applied: {cache.error or e}"
            log.warning(note)
            return MappingSet(skipped=[note])
    records = [r for r in cache.records() if (pair_of(r) and pair_of(r).partition == partition)]
    if not records:
        return MappingSet()
    mappings, problems = [], []
    for r in records:
        pair = pair_of(r)
        spec = rules.Spec(pair=pair.key, mapping_type=r.get("Mapping_Type__c"), target_field=r.get("Target_Field__c"),
                          source_field=r.get("Source_Field__c") if r.get("Mapping_Type__c") == rules.FIELD_COPY else None,
                          constant_value=r.get("Constant_Value__c") if r.get("Mapping_Type__c") == rules.CONSTANT else None)
        sources = _fields(caps, pair.source_object) if spec.mapping_type == rules.FIELD_COPY else {}
        targets = _fields(caps, pair.target_object)
        others = cache.active_targets(pair.target_object, exclude_id=r["Id"])
        result = rules.check(spec, sources, targets, others)
        label = f"{r.get('Name')} ({pair.target_object}.{spec.target_field})"
        if not result.ok:
            problems.append(f"{label}: " + " ".join(i.message for i in result.issues))
            continue
        mappings.append(Mapping(
            id=r["Id"], name=r.get("Name") or r["Id"], pair=pair, mapping_type=spec.mapping_type,
            target_field=spec.target_field, source_field=spec.source_field,
            constant=result.resolved.get("constantValue"),
            source_meta=(sources or {}).get(spec.source_field) if spec.source_field else None,
            target_meta=targets[spec.target_field]))
    for p in problems:
        log.warning("custom mapping skipped: %s", p)
    return MappingSet(mappings, [f"Skipped, no longer valid: {p}" for p in problems])
