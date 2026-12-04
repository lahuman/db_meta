import csv
import hashlib
import io
import json
import re
import unicodedata
from contextlib import contextmanager
from functools import lru_cache
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased, lazyload

from dictionary.ddl import type_signature
from dictionary.lookup import lookup_digest, lookup_entries
from dictionary.models import Audit, Domain, LookupKey, Mapping, Policy, Session, Term, TermWord, Word
from dictionary.public_mydata import KINDS as MYDATA_KINDS, SOURCE as MYDATA_SOURCE, search_public_mydata
from dictionary.rules import DDL_DBMS, INPUTS, RuleError, compose, identifier_issue, normalize, pg_type, validate_domain


MODELS = {"words": Word, "terms": Term, "domains": Domain}
PUBLIC_FIELDS = {
    Word: {"korean_name", "english_name", "abbreviation", "synonyms", "is_type_word"},
    Domain: {"logical_type", "length", "length_unit", "precision", "scale", "allowed_values",
             "format_description", "mappings"},
    Term: {"logical_name", "physical_name", "domain_id", "word_ids", "synonyms"},
}
PUBLIC_RECORD_FIELDS = {"id", "name", "definition", "status", "source", "record_version"}
PUBLIC_MAPPING_FIELDS = {"dbms", "verified_version", "physical_type", "length", "precision", "scale", "verification"}


def public_record(model):
    active = (model.status == "ACTIVE") & model.public_approved.is_(True)
    if model is Term:
        return active & Term.domain.has(public_record(Domain)) & ~Term.words.any(~TermWord.word.has(public_record(Word)))
    return active


@contextmanager
def dictionary(write=False, expected_revision=None):
    try:
        with Session.begin() as db:
            if db.bind.dialect.name == "sqlite":
                db.connection().exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
            statement = select(Policy).where(Policy.id == 1).with_for_update(read=not write)
            policy = db.scalar(statement)
            if expected_revision is not None and expected_revision != policy.revision:
                raise RuleError("REVISION_MISMATCH", "현재 revision의 사전을 다시 조회하세요.", {"dictionary_revision": policy.revision}, 409)
            yield db, policy
    except IntegrityError as error:
        raise RuleError("CONSTRAINT_CONFLICT", "중복 이름, 약어, 물리명 또는 참조를 확인하세요.", status=409) from error


def envelope(policy, result):
    return {"schema_version": "1.0", "dictionary_revision": policy.revision, "result": result, "warnings": []}


def snapshot(record, *, public_only=False):
    values = {field.name: getattr(record, field.name) for field in record.__table__.columns
              if field.name != "public_approved"}
    if isinstance(record, Word):
        values["korean_name"] = record.name
    if isinstance(record, Term):
        values.update(logical_name=record.name, word_ids=[link.word_id for link in record.words])
    if isinstance(record, Domain):
        values["mappings"] = [
            {field.name: getattr(row, field.name) for field in row.__table__.columns
             if field.name != "domain_id" and (not public_only or field.name in PUBLIC_MAPPING_FIELDS)}
            for row in sorted(record.mappings, key=lambda row: row.dbms)
        ]
    if public_only:
        allowed = PUBLIC_RECORD_FIELDS | PUBLIC_FIELDS[type(record)]
        return {key: value for key, value in values.items() if key in allowed}
    return values


def record(db, kind, key, *, public_only=False):
    model = MODELS[kind]
    row = (db.scalar(select(model).where(model.id == key, public_record(model)))
           if public_only else db.get(model, key))
    if row is None:
        raise RuleError("NOT_FOUND", "항목을 찾을 수 없습니다.", {"id": key}, 404)
    return row


def apply_record(db, kind, key, version, data, actor, *, new_id=None, public_approval=False):
    data = INPUTS[kind].model_validate(data)
    values = data.model_dump()
    values["name"] = unicodedata.normalize("NFC", data.name)
    before = None
    if key:
        row = record(db, kind, key)
        if row.record_version != version:
            raise RuleError("VERSION_CONFLICT", "항목을 다시 열어 최신 버전을 확인하세요.", snapshot(row), 409)
        before = snapshot(row)
        row.record_version += 1
    else:
        row = MODELS[kind](id=new_id or str(uuid4()), created_by=actor, record_version=1)
    if kind == "domains":
        validate_domain(data)
        rows = {mapping.dbms: mapping for mapping in row.mappings}
        row.mappings = [rows.get(mapping["dbms"]) or Mapping(dbms=mapping["dbms"]) for mapping in values["mappings"]]
        for mapping, inputs in zip(row.mappings, values.pop("mappings"), strict=True):
            for name, value in inputs.items():
                setattr(mapping, name, value)
    if kind == "terms":
        record(db, "domains", data.domain_id)
        if data.replacement_term_id:
            record(db, "terms", data.replacement_term_id)
        links = {link.position: link for link in row.words}
        row.words = [links.get(i) or TermWord(position=i) for i in range(1, len(data.word_ids) + 1)]
        for link, word_id in zip(row.words, values.pop("word_ids"), strict=True):
            link.word = record(db, "words", word_id)
            link.word_id = word_id
    for name, value in values.items():
        setattr(row, name, value)
    row.public_approved = public_approval and row.status == "ACTIVE"
    row.updated_by = actor
    db.add(row)
    db.flush()
    if kind in {"words", "terms"}:
        if key:
            db.execute(delete(LookupKey).where(LookupKey.record_id == key))
        db.execute(insert(LookupKey), lookup_entries(kind, row.id, values))
    if kind == "terms":
        db.expire(row, ["domain"])
    return row, before


def check_terms(db, naming):
    for term in db.scalars(select(Term)):
        if term.replacement_term_id:
            replacement = record(db, "terms", term.replacement_term_id)
            if term.status != "DEPRECATED" or replacement.status != "ACTIVE":
                raise RuleError("INVALID_REPLACEMENT", "사용 중지 용어는 활성 용어로만 대체할 수 있습니다.", {"term_id": term.id})
        if term.status != "ACTIVE":
            continue
        words = [link.word for link in term.words]
        detail = {"term_id": term.id, "logical_name": term.name}
        if term.domain.status != "ACTIVE" or any(word.status != "ACTIVE" for word in words):
            raise RuleError("ACTIVE_REFERENCE", "참조 중인 용어를 함께 수정하거나 사용 중지하세요.", detail, 409)
        expected = compose(words, naming)
        if normalize(term.name).replace(" ", "") != normalize("".join(word.name for word in words)).replace(" ", ""):
            raise RuleError("WORD_ORDER", "논리명과 단어 구성 순서를 맞추세요.", detail)
        if term.physical_name != expected or identifier_issue(expected, naming, naming == "upper"):
            raise RuleError("PHYSICAL_NAME", "단어 조합 및 식별자 정책에 맞는 물리명을 입력하세요.", {**detail, "expected": expected})


def change_confirmation(revision, changes, naming, reason):
    return hashlib.sha256(json.dumps([revision, changes, naming, reason], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def mutate(db, policy, changes, actor, reason, preview=False, confirmation=None, naming=None,
           require_confirmation=False, *, public_approval=False):
    if not reason.strip():
        raise RuleError("REASON_REQUIRED", "변경 사유를 입력하세요.")
    signature = change_confirmation(policy.revision, changes, naming, reason)
    audit = []
    impacts = set()
    for change in changes:
        kind, key = change["kind"], change.get("id")
        row, before = apply_record(db, kind, key, change.get("record_version"), change["data"], actor,
                                   new_id=change.get("new_id"), public_approval=public_approval)
        after = snapshot(row)
        audit.append((kind, row.id, before, after))
        fields = {
            "words": ("name", "abbreviation", "status"),
            "domains": ("mappings", "status", "logical_type", "length", "length_unit", "precision", "scale", "allowed_values", "format_description"),
            "terms": ("name", "physical_name", "word_ids", "domain_id", "status", "replacement_term_id"),
        }[kind]
        if before and any(before[field] != after[field] for field in fields):
            if kind == "words":
                impacts.update(db.scalars(select(TermWord.term_id).where(TermWord.word_id == key)))
            if kind == "domains":
                impacts.update(db.scalars(select(Term.id).where(Term.domain_id == key)))
            if kind == "terms":
                impacts.add(key)
    if naming is not None and naming != policy.naming:
        impacts.update(db.scalars(select(Term.id)))
        audit.append(("policy", "1", {"naming": policy.naming}, {"naming": naming}))
        policy.naming = naming
    if not audit:
        raise RuleError("NO_CHANGES", "반영할 변경이 없습니다.")
    try:
        check_terms(db, policy.naming)
    except RuleError as error:
        if impacts:
            error.details = {**(error.details or {}), "affected_terms": [
                {"id": key, "name": db.get(Term, key).name} for key in sorted(impacts)
            ]}
        raise
    revision = policy.revision + 1
    if preview:
        return {"confirmation": signature, "changes": [{"kind": kind, "before": before, "after": after}
                 for kind, _, before, after in audit], "affected_terms": [snapshot(db.get(Term, key)) for key in sorted(impacts)]}
    if (impacts or naming is not None or require_confirmation) and confirmation != signature:
        raise RuleError("CONFIRMATION_REQUIRED", "최신 변경 미리보기와 영향 범위를 확인한 후 반영하세요.", status=409)
    policy.revision = revision
    db.add_all(Audit(revision=revision, kind=kind, record_id=key, actor=actor, reason=reason, before=before, after=after)
               for kind, key, before, after in audit)
    return {"records": [after for _, _, _, after in audit], "affected_term_ids": sorted(impacts)}


def search(db, kind, q, status, page, page_size, sort, descending, source=None, *, public_only=False):
    if kind in MYDATA_KINDS or (kind is None and source == MYDATA_SOURCE):
        return search_public_mydata(db, kind, source, q, status, page, page_size, sort, descending)
    needle = normalize(q)
    rows = []
    alias_targets = []
    for group in ([kind] if kind else MODELS):
        model = MODELS[group]
        columns = model.__table__.columns
        names = [key for key in ("name", "english_name", "physical_name", "abbreviation") if key in columns]
        fields = list(dict.fromkeys(["id", *names, *(key for key in ("synonyms", sort) if key in columns)]))
        statement = select(*(columns[key] for key in fields))
        if group == "terms" and sort == "postgresql_type":
            statement = statement.add_columns(Mapping.physical_type.label("postgresql_type")).outerjoin(
                Mapping, (Mapping.domain_id == Term.domain_id) & (Mapping.dbms == "postgresql"))
        if status:
            statement = statement.where(model.status == status)
        if source:
            statement = statement.where(model.source == source)
        if public_only:
            statement = statement.where(public_record(model))
        for row in db.execute(statement).mappings():
            direct = not needle or any(needle in normalize(row[key]) for key in names)
            aliases = [(value, normalize(value)) for value in row.get("synonyms", [])] if needle else []
            alias = [value for value, normalized in aliases if needle in normalized]
            if any(needle == normalized for _, normalized in aliases):
                alias_targets.append(row["id"])
            if direct or alias:
                rows.append((row["name"], group, row["id"], row.get(sort), alias, direct))
    rows.sort(key=lambda row: row[:3])
    if sort != "name" or descending:
        rows.sort(key=lambda row: normalize(str(row[3] or "")), reverse=descending)
    start, end = (page - 1) * page_size, page * page_size
    window = rows[start:end]
    records = {}
    for group, model in MODELS.items():
        ids = [row[2] for row in window if row[1] == group]
        if ids:
            records.update({(group, row.id): row for row in db.scalars(select(model).where(model.id.in_(ids)))})
    items = []
    for _, group, key, _, alias, direct in window:
        row = records[group, key]
        item = {"kind": group, **snapshot(row, public_only=public_only), "matched_synonyms": alias,
                "matched_by": "STANDARD" if direct else "ALIAS"}
        if group == "terms":
            item["postgresql_type"] = mapping_for(row.domain, "postgresql").get("physical_type")
            item["code_name"] = format_code_name(row.physical_name, "lowerCamel")
            item["code_style"] = "lowerCamel"
        items.append(item)
    return {"items": items, "page": page, "page_size": page_size, "total": len(rows), "next_page": page + 1 if end < len(rows) else None,
            "alias_status": "AMBIGUOUS" if len(alias_targets) > 1 else None, "alias_targets": alias_targets}


def mapping_for(domain, target, *, public_only=False):
    mapping = next((row for row in domain.mappings if row.dbms == target), None)
    result = {"target_dbms": target, "mapping_status": "UNSUPPORTED_MAPPING"}
    if mapping is None:
        return result
    result.update({field.name: getattr(mapping, field.name) for field in mapping.__table__.columns
                   if field.name != "domain_id" and (not public_only or field.name in PUBLIC_MAPPING_FIELDS)})
    if target != "postgresql":
        result["mapping_status"] = "STORED_ONLY"
    elif mapping.verification == "CONDITIONAL" or (mapping.verification == "VERIFIED" and mapping.conditions):
        result["mapping_status"] = "CONDITIONS_REQUIRED"
    elif mapping.verification == "VERIFIED":
        result["mapping_status"] = "SUPPORTED"
        actual = pg_type(mapping.physical_type, mapping.length, mapping.precision, mapping.scale)
        if actual[0] in {"varchar", "char"}:
            result["length"] = actual[1]
        elif actual[0] == "numeric" and len(actual) == 3:
            result["precision"], result["scale"] = actual[1:]
        elif actual[0] in {"timestamp", "timestamptz"}:
            result["precision"] = actual[1]
    return result


def format_code_name(physical_name, style):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*", physical_name):
        return None
    parts = physical_name.lower().split("_")
    if style == "snake":
        return "_".join(parts)
    pascal = "".join(part.capitalize() for part in parts)
    return pascal if style == "upperCamel" else pascal[0].lower() + pascal[1:]


def term_detail(row, target, code_style="lowerCamel", *, public_only=False):
    mapping = mapping_for(row.domain, target, public_only=public_only)
    replacement = {"term_id": row.replacement_term_id} if row.replacement_term_id else None
    code_name = format_code_name(row.physical_name, code_style)
    return {**snapshot(row, public_only=public_only), "term_id": row.id, "logical_name": row.name,
            "code_name": code_name, "code_style": code_style,
            "ready_for_code_naming": row.status == "ACTIVE" and code_name is not None,
            "words": [{"word_id": link.word_id, "position": link.position, **snapshot(link.word, public_only=public_only)}
                      for link in row.words],
            "domain": snapshot(row.domain, public_only=public_only),
            **({} if public_only else {"replacement": replacement}), **mapping,
            "ready_for_generation": row.status == "ACTIVE" and mapping["mapping_status"] == "SUPPORTED"}


def resolve(db, policy, names, target, code_style="lowerCamel", *, public_only=False):
    normalized = [normalize(name) for name in names]
    keys = [lookup_digest(name) for name in normalized]
    matches = {}
    statement = (
        select(Term, LookupKey.kind, LookupKey.digest)
        .join(LookupKey, LookupKey.record_id == Term.id)
        .where(LookupKey.kind.in_(("term_name", "term_physical_normalized", "term_synonym")),
               LookupKey.digest.in_(keys), Term.status.in_(("ACTIVE", "DEPRECATED")))
        .order_by(Term.name, Term.id)
    )
    if public_only:
        statement = statement.where(public_record(Term))
    for term, kind, digest in db.execute(statement):
        status = ("DEPRECATED" if term.status == "DEPRECATED" else
                  "ALIAS_MATCH" if kind == "term_synonym" else "EXACT_MATCH")
        matches.setdefault((digest, status), {})[term.id] = term

    results = []
    for name, needle, digest in zip(names, normalized, keys, strict=True):
        compact = needle.replace(" ", "")
        for status in ("EXACT_MATCH", "ALIAS_MATCH", "DEPRECATED"):
            found = list(matches.get((digest, status), {}).values())
            if found:
                break
        if found:
            if len(found) == 1:
                detail = term_detail(found[0], target, code_style, public_only=public_only)
                results.append({"input": name, "status": status, "reason": status, "term": detail,
                                "ready_for_generation": detail["ready_for_generation"], "mapping_status": detail["mapping_status"],
                                "ready_for_code_naming": detail["ready_for_code_naming"]})
            else:
                results.append({"input": name, "status": "AMBIGUOUS", "reason": status,
                                "terms": [term_detail(term, target, code_style, public_only=public_only) for term in found],
                                "ready_for_generation": False, "mapping_status": "NOT_APPLICABLE"})
            continue
        words = decomposition_words(db, compact, public_only=public_only)
        segments = [(normalize(word.name).replace(" ", ""), word) for word in words
                    if normalize(word.name).replace(" ", "")]
        forbidden = [(normalize(alias).replace(" ", ""), word, guidance) for word in words
                     for alias, guidance in word.forbidden_aliases.items() if normalize(alias) and not public_only]
        blocked = [{"alias": alias, "word_id": word.id, "replacement": word.name, "guidance": guidance}
                   for alias, word, guidance in forbidden if alias in compact]
        reached = {0}

        @lru_cache(maxsize=None)
        def split(pos):
            reached.add(pos)
            if pos == len(compact):
                return [()]
            matches = []
            for prefix, word in segments:
                if compact.startswith(prefix, pos):
                    for tail in split(pos + len(prefix)):
                        matches.append((word, *tail))
                        if len(matches) == 20:
                            return matches
            return matches

        paths = split(0) if compact else []
        candidates = []
        options = candidate_domains(db, {path[-1].id for path in paths}, public_only=public_only)
        for path in paths:
            physical = compose(path, policy.naming)
            choices = options.get(path[-1].id, [])
            candidates.append({
                "physical_name": physical, "word_ids": [word.id for word in path],
                "words": [snapshot(word, public_only=public_only) for word in path],
                "identifier_issue": identifier_issue(physical, policy.naming, policy.naming == "upper") if target == "postgresql" else None,
                "domain_options": [{"domain_id": key, "name": label, "reason": "SAME_FINAL_WORD_IN_ACTIVE_TERM"} for key, label in choices],
            })
        results.append({"input": name, "status": "AMBIGUOUS" if len(paths) > 1 else "CANDIDATE" if paths else "NOT_FOUND",
                        "reason": "FORBIDDEN_ALIAS" if blocked else "WORD_DECOMPOSITION" if paths else "UNREGISTERED_SEGMENT",
                        "candidates": candidates, "unmatched": compact[max(reached):] if not paths else "",
                        "forbidden_aliases": blocked, "allowed": not blocked, "ready_for_generation": False, "mapping_status": "NOT_APPLICABLE"})
    return results


def resolve_code_names(db, names, target, code_style, *, public_only=False):
    normalized = [unicodedata.normalize("NFKC", name) for name in names]
    keys = {name.lower().replace("_", "") for name in normalized if format_code_name(name, "snake") is not None}
    grouped = {}
    if keys:
        statement = select(Term).where(
            Term.status.in_(("ACTIVE", "DEPRECATED")),
            func.lower(func.replace(Term.physical_name, "_", "")).in_(keys),
        ).order_by(Term.name, Term.id)
        if public_only:
            statement = statement.where(public_record(Term))
        for term in db.scalars(statement):
            if format_code_name(term.physical_name, "snake") is not None:
                grouped.setdefault(term.physical_name.lower().replace("_", ""), []).append(term)

    results = []
    for name, identifier in zip(names, normalized, strict=True):
        found = []
        reason = "UNREGISTERED_CODE_NAME"
        if format_code_name(identifier, "snake") is not None:
            candidates = grouped.get(identifier.lower().replace("_", ""), [])
            if "_" in identifier:
                found = [term for term in candidates if term.physical_name.lower() == identifier.lower()]
                reason = "PHYSICAL_NAME"
            else:
                found = [term for term in candidates if identifier in {
                    format_code_name(term.physical_name, "lowerCamel"), format_code_name(term.physical_name, "upperCamel"),
                }]
                reason = "CODE_NAME"
                if not found:
                    found = candidates
                    reason = "NORMALIZED_CODE_NAME"
        found = [term for term in found if term.status == "ACTIVE"] or found
        result = {"input": name, "status": "NOT_FOUND", "reason": "UNREGISTERED_CODE_NAME",
                  "mapping_status": "NOT_APPLICABLE", "ready_for_generation": False, "ready_for_code_naming": False}
        if len(found) == 1:
            detail = term_detail(found[0], target, code_style, public_only=public_only)
            status = "ALIAS_MATCH" if reason == "NORMALIZED_CODE_NAME" else "EXACT_MATCH"
            result.update(status=status if found[0].status == "ACTIVE" else "DEPRECATED", reason=reason,
                          term=detail, mapping_status=detail["mapping_status"], ready_for_generation=detail["ready_for_generation"],
                          ready_for_code_naming=detail["ready_for_code_naming"])
        elif found:
            result.update(status="AMBIGUOUS", reason=reason,
                          terms=[term_detail(term, target, code_style, public_only=public_only) for term in found])
        results.append(result)
    return results


def decomposition_words(db, compact, *, public_only=False):
    if not compact:
        return []
    substring_position = func.instr if db.bind.dialect.name == "sqlite" else func.strpos
    ids = select(LookupKey.record_id).where(
        LookupKey.kind.in_(("word_name",) if public_only else ("word_name", "word_forbidden")),
        LookupKey.value != "",
        substring_position(compact, LookupKey.value) > 0,
    )
    statement = select(Word).where(
        Word.status == "ACTIVE", Word.id.in_(ids),
    ).order_by(Word.name, Word.id)
    if public_only:
        statement = statement.where(public_record(Word))
    return list(db.scalars(statement))


def candidate_domains(db, word_ids, *, public_only=False):
    if not word_ids:
        return {}
    later = aliased(TermWord)
    has_later_word = select(later.term_id).where(
        later.term_id == TermWord.term_id, later.position > TermWord.position,
    ).exists()
    query = (
        select(TermWord.word_id, Domain.id, Domain.name)
        .join(Term, Term.id == TermWord.term_id)
        .join(Domain, Domain.id == Term.domain_id)
        .where(TermWord.word_id.in_(word_ids), Term.status == "ACTIVE", ~has_later_word)
        .distinct()
    )
    if public_only:
        query = query.where(public_record(Term))
    result = {}
    for word_id, domain_id, name in db.execute(query):
        result.setdefault(word_id, []).append((domain_id, name))
    return {word_id: sorted(choices) for word_id, choices in result.items()}


def validate(db, policy, columns, target, *, public_only=False):
    issues, applied = [], []
    seen = set()
    ids = {col.term_id for col in columns if col.term_id}
    name_keys = {lookup_digest(normalize(col.logical_name)) for col in columns if not col.term_id and col.logical_name}
    physical_keys = {lookup_digest(col.physical_name) for col in columns if not col.term_id and not col.logical_name}
    filters = []
    if ids:
        filters.append(Term.id.in_(ids))
    if name_keys or physical_keys:
        selector = select(LookupKey.record_id).where(or_(
            (LookupKey.kind == "term_name") & LookupKey.digest.in_(name_keys),
            (LookupKey.kind == "term_physical") & LookupKey.digest.in_(physical_keys),
        ))
        filters.append(Term.id.in_(selector))
    statement = select(Term).options(lazyload(Term.words)).where(or_(*filters))
    if public_only:
        statement = statement.where(public_record(Term))
    by_id, by_name, by_physical = {}, {}, {}
    for term in db.scalars(statement):
        by_id[term.id] = term
        by_name.setdefault(normalize(term.name), term)
        by_physical[term.physical_name] = term
    for col in columns:
        def issue(code, expected, actual, guidance, incomplete=False):
            issues.append({"rule_code": code, "table": col.table, "column": col.physical_name, "expected": expected,
                           "actual": actual, "guidance": guidance, "severity": "INCOMPLETE" if incomplete else "FAIL"})

        if target in DDL_DBMS:
            effective = (col.physical_name if col.quoted else col.physical_name.upper()) if target == "oracle" else (
                col.physical_name if target == "postgresql" and col.quoted else col.physical_name.lower())
            duplicate = (col.table, effective)
            if duplicate in seen:
                issue("DUPLICATE_COLUMN", "고유 컬럼명", effective, "중복 컬럼 정의를 제거하세요.")
            seen.add(duplicate)
        if target == "postgresql":
            violation = identifier_issue(col.physical_name, policy.naming, col.quoted)
            if violation:
                issue(violation, policy.naming, col.physical_name, "식별자 규칙과 인용 여부를 확인하세요.")
        term = (by_id.get(col.term_id) if col.term_id else
                by_name.get(normalize(col.logical_name)) if col.logical_name else by_physical.get(col.physical_name))
        if term is None:
            issue("UNKNOWN_TERM_ID" if col.term_id else "UNREGISTERED_TERM", "활성 등록 용어", col.term_id or col.logical_name or col.physical_name, "용어를 조회하고 term_id를 지정하세요.", not col.term_id)
            continue
        if term.status != "ACTIVE":
            issue("INACTIVE_TERM", term.replacement_term_id or "ACTIVE", term.status, "활성 대체 용어를 확인하세요.")
            continue
        if col.logical_name and normalize(col.logical_name) != normalize(term.name):
            issue("LOGICAL_NAME_MISMATCH", term.name, col.logical_name, "정식 논리명을 사용하세요.")
        if col.physical_name != term.physical_name:
            issue("PHYSICAL_NAME_MISMATCH", term.physical_name, col.physical_name, "등록 물리명을 사용하세요.")
        mapping = mapping_for(term.domain, target)
        can_compare = mapping["mapping_status"] == "SUPPORTED" or (
            target in {"oracle", "mysql"} and mapping["mapping_status"] == "STORED_ONLY")
        if not can_compare:
            issue(mapping["mapping_status"], "SUPPORTED", target, "검증된 DBMS 매핑과 적용 조건을 확인하세요.", True)
            continue
        expected = type_signature(target, mapping["physical_type"], mapping["length"], mapping["precision"], mapping["scale"])
        if expected is None:
            issue("UNSUPPORTED_MAPPING", "지원되는 스칼라 타입", mapping["physical_type"], "등록된 물리 타입과 타입 매개변수를 확인하세요.", True)
            continue
        actual = type_signature(target, col.physical_type, col.length, col.precision, col.scale)
        if actual != expected:
            issue("TYPE_MISMATCH", expected if target == "postgresql" else mapping["physical_type"],
                  col.model_dump(include={"physical_type", "length", "precision", "scale"}), "등록된 타입과 길이·정밀도·스케일을 적용하세요.")
        applied.append({"term_id": term.id, "domain_id": term.domain_id, "physical_name": term.physical_name, "physical_type": mapping["physical_type"]})
    return {"status": "FAIL" if any(item["severity"] == "FAIL" for item in issues) else "INCOMPLETE" if issues else "PASS",
            "violations": issues, "applied": applied, "scope": "제출된 컬럼의 물리명과 사전 매핑 타입 비교. 엔진 실행, 환경별 적용 조건과 제약 동작은 검사 범위 밖입니다."}


def export_csv(db, kind, template=False):
    output = io.StringIO()
    fields = list(INPUTS[kind].model_fields)
    writer = csv.DictWriter(output, fieldnames=["id", "record_version", *fields])
    writer.writeheader()
    if not template:
        for row in db.scalars(select(MODELS[kind]).order_by(MODELS[kind].name)):
            data = snapshot(row)
            encoded = {}
            for field in writer.fieldnames:
                value = data[field]
                if isinstance(value, (list, dict, bool)):
                    value = json.dumps(value, ensure_ascii=False)
                elif isinstance(value, str) and (value.startswith("'") or value.lstrip().startswith(("=", "+", "-", "@"))):
                    value = "'" + value
                encoded[field] = value
            writer.writerow(encoded)
    return output.getvalue()


def csv_changes(kind, content):
    fields = INPUTS[kind].model_fields
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")), strict=True)
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames) or not set(reader.fieldnames) <= {"id", "record_version", *fields}:
        raise RuleError("CSV_HEADER", "템플릿의 열 이름을 사용하세요.")
    changes, errors, seen = [], [], set()
    for row in reader:
        line = reader.line_num
        try:
            if None in row or None in row.values() or len(changes) + len(errors) >= 500:
                raise ValueError("열 개수와 최대 500행 제한을 확인하세요.")
            data = {key: json.loads(value) if key in {"synonyms", "forbidden_aliases", "is_type_word", "allowed_values", "mappings", "word_ids"}
                    else value[1:] if value.startswith("'") and (value[1:].startswith("'") or value[1:].lstrip().startswith(("=", "+", "-", "@"))) else value
                    for key, value in row.items() if key in fields and value != ""}
            data = INPUTS[kind].model_validate(data).model_dump()
            key = row.get("id") or None
            version = int(row["record_version"]) if row.get("record_version") else None
            if bool(key) != bool(version and version > 0):
                raise ValueError("수정 행에는 id와 양의 record_version을 함께 입력하세요.")
            identities = {("id", key)} if key else set()
            if kind != "words" or data["status"] == "ACTIVE":
                identities.add(("name", unicodedata.normalize("NFC", data["name"])))
            if kind == "terms":
                identities.add(("physical_name", data["physical_name"].lower()))
            if kind == "words" and data["status"] == "ACTIVE":
                identities.add(("abbreviation", data["abbreviation"].lower()))
            if identities & seen:
                raise ValueError("CSV에 중복 ID, 이름, 약어 또는 물리명이 있습니다.")
            seen.update(identities)
            changes.append({"kind": kind, "id": key, "record_version": version, "data": data, "line": line})
        except (ValueError, ValidationError) as error:
            errors.append({"line": line, "message": str(error)})
    return changes, errors
