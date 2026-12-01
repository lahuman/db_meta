import os

from sqlalchemy import select

from dictionary.auth import PASSWORDS
from dictionary.models import User
from dictionary.public_seed import seed_public
from dictionary.service import dictionary, mutate


def seed(db, policy, actor):
    words = {
        "고객": ("Customer", "cust"), "번호": ("Number", "no"), "명": ("Name", "nm"),
        "주문": ("Order", "ord"), "금액": ("Amount", "amt"), "등록": ("Registration", "reg"),
        "일시": ("Datetime", "dtm"), "사용": ("Use", "use"), "여부": ("Yes or no", "yn"),
    }
    domains = [
        ("번호문자20", "STRING", "varchar(20)", {"length": 20, "length_unit": "CHAR"}),
        ("명문자100", "STRING", "varchar(100)", {"length": 100, "length_unit": "CHAR"}),
        ("금액숫자15_2", "DECIMAL", "numeric(15,2)", {"precision": 15, "scale": 2}),
        ("시점일시", "INSTANT", "timestamp with time zone", {}),
        ("여부문자1", "STRING", "char(1)", {"length": 1, "length_unit": "CHAR", "allowed_values": ["Y", "N"]}),
    ]
    terms = [
        ("고객", "번호", "고객ID"), ("고객", "명", "고객이름"), ("주문", "금액", "주문액"),
        ("등록", "일시", "등록시각"), ("사용", "여부", "사용유무"),
    ]
    common = {"status": "ACTIVE", "source": "DEMO"}
    word_rows = mutate(db, policy, [
        {"kind": "words", "data": {**common, "name": name, "definition": name + " 예시", "english_name": english,
                                  "abbreviation": abbr, "is_type_word": name in {part for _, part, _ in terms}}}
        for name, (english, abbr) in words.items()
    ], actor, "데모 단어 등록")["records"]
    word_ids = {row["name"]: row["id"] for row in word_rows}
    domain_rows = mutate(db, policy, [
        {"kind": "domains", "data": {**common, "name": name, "definition": name + " 예시", "logical_type": logical, **properties,
                                    "mappings": [{"dbms": "postgresql", "verified_version": "17", "physical_type": physical,
                                                  "verification": "VERIFIED", **{key: properties[key] for key in ("length", "precision", "scale") if key in properties}}]}}
        for name, logical, physical, properties in domains
    ], actor, "데모 도메인 등록")["records"]
    mutate(db, policy, [
        {"kind": "terms", "data": {**common, "name": left + right, "definition": left + right + " 예시",
                                  "physical_name": words[left][1] + "_" + words[right][1],
                                  "word_ids": [word_ids[left], word_ids[right]], "domain_id": domain["id"], "synonyms": [alias]}}
        for (left, right, alias), domain in zip(terms, domain_rows, strict=True)
    ], actor, "데모 용어 등록")


def main():
    with dictionary(write=True) as (db, policy):
        username = db.scalar(select(User.username).where(User.role == "ADMIN").order_by(User.username).limit(1))
        fresh = username is None
        if fresh:
            username, password = os.getenv("ADMIN_USERNAME", "admin").strip(), os.getenv("ADMIN_PASSWORD", "")
            if not username or len(username) > 64 or not 12 <= len(password) <= 256:
                raise SystemExit("ADMIN_USERNAME과 12~256자의 ADMIN_PASSWORD를 설정하세요.")
            db.add(User(username=username, password_hash=PASSWORDS.hash(password), role="ADMIN"))
        if os.getenv("SEED_PUBLIC") == "1" and policy.revision == 0:
            seed_public(db, policy, username)
        elif fresh and os.getenv("SEED_DEMO") == "1" and policy.revision == 0:
            seed(db, policy, username)


if __name__ == "__main__":
    main()
