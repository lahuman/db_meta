import unicodedata
from uuid import uuid4

from sqlalchemy import and_, or_, select

from dictionary.models import Audit
from dictionary.public_seed import REASON, SOURCE
from dictionary.rules import INPUTS, RuleError, validate_domain
from dictionary.service import MODELS, change_confirmation, mutate, snapshot


KINDS = ("words", "domains", "terms")
RELEASE_EVENT = "public_release"


def editable(kind, row):
    data = {name: row[name] for name in INPUTS[kind].model_fields}
    if kind == "domains":
        data["mappings"] = sorted(data["mappings"], key=lambda mapping: mapping["dbms"])
    return data


def upstream(kind, data, domain_names, word_names):
    fields = {key: value for key, value in data.items() if key not in {"status", "source"}}
    if kind == "terms":
        fields["physical_name"] = fields["physical_name"].lower()
        fields["word_names"] = [word_names[key] for key in fields.pop("word_ids")]
        fields["domain"] = domain_names[fields.pop("domain_id")]
    return fields


def locally_edited(kind, current, original):
    if current is None:
        return True
    current_data, original_data = editable(kind, current), editable(kind, original)
    if kind == "terms":
        current_data["physical_name"] = current_data["physical_name"].lower()
        original_data["physical_name"] = original_data["physical_name"].lower()
    return current_data != original_data


def release_rows(request, naming):
    prepared = {}
    word_names, domain_names, physical_names = {}, {}, set()
    for kind in KINDS:
        for number, incoming in enumerate(getattr(request.snapshot, kind), 1):
            data = {**incoming, "status": "ACTIVE", "source": request.release}
            if kind == "terms":
                physical = data.get("physical_name")
                domain = data.pop("domain", None)
                if not isinstance(physical, str) or not isinstance(domain, str):
                    raise RuleError("RELEASE_REFERENCE", "공공 용어의 물리명과 도메인명을 확인하세요.", {"row": number})
                domain = unicodedata.normalize("NFC", domain.strip())
                parts = physical.strip().lower().split("_")
                if domain not in domain_names or any(part not in word_names for part in parts):
                    raise RuleError("RELEASE_REFERENCE", "개정판 안에 용어의 도메인과 구성 단어가 모두 있어야 합니다.", {"row": number})
                data.update(physical_name=physical.upper() if naming == "upper" else physical.lower(),
                            domain_id=domain, word_ids=[word_names[part] for part in parts])
            item = INPUTS[kind].model_validate(data)
            if kind == "domains":
                validate_domain(item)
            data = editable(kind, item.model_dump())
            data["name"] = unicodedata.normalize("NFC", data["name"])
            key = kind, data["name"]
            if (key in prepared or (kind == "words" and item.abbreviation in word_names)
                    or (kind == "terms" and item.physical_name in physical_names)):
                raise RuleError("RELEASE_DUPLICATE", "개정판의 이름 또는 물리명·약어가 중복됩니다.", {"kind": kind, "row": number, "name": key[1]})
            if kind == "words":
                word_names[item.abbreviation] = data["name"]
            elif kind == "domains":
                domain_names[data["name"]] = data["name"]
            else:
                physical_names.add(item.physical_name)
            prepared[key] = data, upstream(kind, data, domain_names, {key: key for key in data.get("word_ids", [])})
    return prepared


def baseline(db, request):
    events = db.scalars(select(Audit).where(or_(
        Audit.kind == RELEASE_EVENT,
        and_(Audit.revision == 1, Audit.reason == REASON, Audit.kind.in_(KINDS)),
    )).order_by(Audit.id))
    entries, domains, words = {}, {}, {}
    newest = SOURCE
    for event in events:
        row = event.after
        if event.kind == RELEASE_EVENT:
            if row["release"] == request.release and row["workbook_sha256"] != request.snapshot.workbook_sha256:
                raise RuleError("RELEASE_CHECKSUM_MISMATCH", "같은 개정판으로 이미 반영한 원본과 체크섬이 다릅니다.", status=409)
            newest = max(newest, row["release"])
            entries[tuple(row["key"])] = (row["record"], row["upstream"])
        elif row["source"] == SOURCE:
            if event.kind == "domains":
                domains[event.record_id] = row["name"]
            if event.kind == "words":
                words[event.record_id] = row["name"]
            entries[event.kind, row["name"]] = (row, upstream(event.kind, editable(event.kind, row), domains, words))
    if request.release <= SOURCE or request.release < newest:
        raise RuleError("RELEASE_OUTDATED", "현재보다 이전인 공공 표준 개정판은 반영할 수 없습니다.", status=409)
    return entries


def plan_release(db, policy, request):
    prior = baseline(db, request)
    incoming = release_rows(request, policy.naming)
    by_name, by_id, unique, dependants = {}, {}, {}, {}
    for kind in KINDS:
        for model in db.scalars(select(MODELS[kind])):
            row = snapshot(model)
            by_name.setdefault((kind, row["name"]), []).append(row)
            by_id[row["id"]] = row
            if kind == "terms" or (kind == "words" and row["status"] == "ACTIVE"):
                field = "physical_name" if kind == "terms" else "abbreviation"
                unique[kind, row[field].lower()] = row
            if kind == "terms" and row["status"] == "ACTIVE":
                for ref in {row["domain_id"], *row["word_ids"]}:
                    dependants.setdefault(ref, set()).add(row["name"])
    changes = {}
    for key in sorted(incoming.keys() | prior.keys()):
        kind, name = key
        old, published = prior.get(key, (None, None))
        proposed, publication = incoming.get(key, (None, None))
        if published == publication:
            continue
        candidates = by_name.get(key, [])
        current = by_id.get(old["id"]) if old else (candidates[0] if candidates else None)
        action = "RETIRE" if proposed is None else "UPDATE" if old else "ADD"
        conflict = None
        if old and locally_edited(kind, current, old):
            conflict = "LOCAL_EDIT"
        elif not old and candidates:
            conflict = "LOCAL_COLLISION"
        if proposed is not None and kind in {"words", "terms"}:
            field = "physical_name" if kind == "terms" else "abbreviation"
            owner = unique.get((kind, proposed[field].lower()))
            if owner and (not old or owner["id"] != old["id"]):
                conflict = conflict or "LOCAL_COLLISION"
        if proposed is not None and kind == "words" and old and any(row["id"] != old["id"] and row["status"] == "ACTIVE" for row in candidates):
            conflict = conflict or "LOCAL_COLLISION"
        changes[key] = {"kind": kind, "name": name, "action": action, "conflict": conflict,
                        "current": current, "baseline": old, "proposed": proposed}
        if current and kind in {"words", "domains"}:
            changes[key]["affected_terms"] = sorted(dependants.get(current["id"], ()))
    for plan in changes.values():
        data = plan["proposed"]
        if plan["kind"] == "terms" and data:
            references = [("domains", data["domain_id"]), *(("words", name) for name in data["word_ids"])]
            plan["requires"] = list(dict.fromkeys(key for key in references if key in changes))
    signature = change_confirmation(policy.revision, request.snapshot.model_dump(), policy.naming, request.release)
    return signature, changes, incoming, by_name, prior


def approve_release(db, policy, request, actor):
    signature, plans, incoming, by_name, prior = plan_release(db, policy, request)
    if signature != request.confirmation:
        raise RuleError("CONFIRMATION_REQUIRED", "같은 원본으로 개정판 미리보기를 다시 요청하세요.", status=409)
    selected = set(request.selected)
    if len(selected) != len(request.selected):
        raise RuleError("RELEASE_SELECTION", "중복 승인 항목을 제거하세요.")
    for key in selected:
        if key not in plans or plans[key]["conflict"]:
            raise RuleError("RELEASE_SELECTION", "미리보기에서 충돌이 없는 변경 항목만 승인할 수 있습니다.", {"item": key}, 409)

    reference_ids = {}
    for key, candidates in by_name.items():
        if any(row["status"] == "ACTIVE" for row in candidates):
            reference_ids[key] = next(row["id"] for row in candidates if row["status"] == "ACTIVE")
    new_ids = {key: str(uuid4()) for key in selected if plans[key]["action"] == "ADD"}
    for key in selected:
        row = plans[key]
        if row["action"] == "RETIRE":
            reference_ids.pop(key, None)
        else:
            reference_ids[key] = new_ids[key] if key in new_ids else row["current"]["id"]

    def reference(kind, name):
        key = kind, name
        if key in plans and (key not in selected or plans[key]["action"] == "RETIRE"):
            raise RuleError("RELEASE_DEPENDENCY", "연결된 공공 표준 변경을 함께 승인하거나 해당 용어를 보류하세요.", {"item": key}, 409)
        if key not in reference_ids:
            raise RuleError("RELEASE_DEPENDENCY", "연결된 공공 표준 항목을 먼저 등록하세요.", {"item": key}, 409)
        return reference_ids[key]

    ordered = sorted(selected, key=lambda key: (KINDS.index(key[0]), key[1]))
    updates = []
    for key in ordered:
        kind, _ = key
        plan = plans[key]
        current = plan["current"]
        if plan["action"] == "RETIRE":
            data = editable(kind, current) | {"status": "DEPRECATED", "source": request.release}
        else:
            data = dict(plan["proposed"])
            if kind == "terms":
                data["domain_id"] = reference("domains", data["domain_id"])
                data["word_ids"] = [reference("words", name) for name in data["word_ids"]]
        updates.append({"kind": kind, "id": current["id"] if current else None,
                        "record_version": current["record_version"] if current else None,
                        "new_id": new_ids.get(key), "data": data})
    reason = f"{request.release} · {request.reason}"
    confirmed = change_confirmation(policy.revision, updates, None, reason)
    result = mutate(db, policy, updates, actor, reason, confirmation=confirmed, require_confirmation=True,
                    public_approval=True)
    for key, row in zip(ordered, result["records"], strict=True):
        previous, previous_upstream = prior.get(key, (None, None))
        publication = incoming[key][1] if key in incoming else None
        db.add(Audit(revision=policy.revision, kind=RELEASE_EVENT, actor=actor, reason=reason, record_id=row["id"],
                     before={"record": previous, "upstream": previous_upstream} if previous else None,
                     after={"release": request.release, "workbook_sha256": request.snapshot.workbook_sha256,
                            "key": key, "record": row, "upstream": publication}))
    return {"approved": len(updates), "affected_term_ids": result["affected_term_ids"]}
