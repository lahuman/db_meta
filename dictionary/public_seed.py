import gzip
import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, insert, select

from dictionary.lookup import lookup_entries
from dictionary.models import Audit, Domain, LookupKey, Mapping, Term, TermWord, User, Word, now
from dictionary.rules import INPUTS, validate_domain
from dictionary.service import check_terms, dictionary


SOURCE = "MOIS_2025_11"
REASON = "행정안전부 공공데이터 공통표준 8차(2025.11) 초기 등록"
DATA_PATH = Path(__file__).parent / "data" / "public-standards-2025-11.json.gz"
COUNTS = {"words": 3280, "domains": 126, "terms": 13159}


def seed_public(db, policy, actor):
    counts = {kind: db.scalar(select(func.count()).select_from(model))
              for kind, model in (("words", Word), ("domains", Domain), ("terms", Term))}
    if any(counts.values()) or policy.revision:
        raise ValueError("공공데이터 초기 등록에는 revision 0의 빈 사전이 필요합니다.")

    with gzip.open(DATA_PATH, "rt", encoding="utf-8") as file:
        raw = json.load(file)
    if any(len(raw[kind]) != count for kind, count in COUNTS.items()):
        raise ValueError("공공데이터 원본의 항목 수를 확인하세요.")

    timestamp = now()
    common_fields = {"status": "ACTIVE", "source": SOURCE}
    audit_fields = {"revision": 1, "actor": actor, "reason": REASON, "occurred_at": timestamp}
    word_ids, domain_ids = {}, {}
    audit, mappings, links = [], [], []

    for kind, model in (("words", Word), ("domains", Domain), ("terms", Term)):
        records = []
        keys = []
        for incoming in raw[kind]:
            data = {**incoming, **common_fields}
            if kind == "terms":
                data["domain_id"] = domain_ids[data.pop("domain")]
                data["word_ids"] = [word_ids[part] for part in data["physical_name"].split("_")]
                if policy.naming == "upper":
                    data["physical_name"] = data["physical_name"].upper()
            checked = INPUTS[kind].model_validate(data)
            if kind == "domains":
                validate_domain(checked)
            record_id = str(uuid4())
            values = {**checked.model_dump(), "id": record_id, "record_version": 1, "created_at": timestamp,
                      "updated_at": timestamp, "created_by": actor, "updated_by": actor}
            after = values.copy()
            if kind == "words":
                word_ids[checked.abbreviation] = record_id
                after["korean_name"] = checked.name
            elif kind == "domains":
                domain_ids[checked.name] = record_id
                mappings.extend({**mapping, "domain_id": record_id} for mapping in values.pop("mappings"))
            else:
                links.extend({"term_id": record_id, "position": index, "word_id": word_id}
                             for index, word_id in enumerate(values.pop("word_ids"), 1))
                after["logical_name"] = checked.name
            records.append({**values, "public_approved": True})
            keys.extend(lookup_entries(kind, record_id, values))
            audit.append({**audit_fields, "record_id": record_id, "kind": kind, "after": after})
        db.execute(insert(model), records)
        if keys:
            db.execute(insert(LookupKey), keys)
    db.execute(insert(Mapping), mappings)
    db.execute(insert(TermWord), links)
    check_terms(db, policy.naming)
    db.execute(insert(Audit), audit)
    policy.revision = 1
    return dict(COUNTS)


def main():
    with dictionary(write=True) as (db, policy):
        existing = db.scalar(select(Audit.id).where(Audit.reason == REASON).limit(1))
        if existing is not None:
            print("공공데이터 초기 등록이 이미 완료되었습니다.")
            return
        actor = db.scalar(select(User.username).where(User.role == "ADMIN").order_by(User.username).limit(1))
        if actor is None:
            raise SystemExit("관리자 계정을 먼저 초기화하세요.")
        counts = seed_public(db, policy, actor)
    print(json.dumps(counts, ensure_ascii=False))


if __name__ == "__main__":
    main()
