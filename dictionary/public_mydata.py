from sqlalchemy import select

from dictionary.models import PublicMyDataEntry
from dictionary.rules import normalize


SOURCE = "PUBLIC_MYDATA"
KINDS = ("mydata_items", "mydata_bundles")
BASE = "https://www.mydata.go.kr/pc/intro/"
ITEM_URL = BASE + "pvsnTrgtSfif.do"
BUNDLE_URL = BASE + "introBundleInfoDetail.do?bundleSeqno="
DEFINITIONS = {"mydata_items": "공공 마이데이터 제공요구 대상 본인정보", "mydata_bundles": "공공 마이데이터 활용 서비스의 묶음정보"}


def search_public_mydata(db, kind, source, q, status, page, page_size, sort, descending):
    matches = []
    if source in {None, SOURCE} and status in {None, "ACTIVE"}:
        statement = select(PublicMyDataEntry)
        if kind:
            statement = statement.where(PublicMyDataEntry.kind == kind)
        needle = normalize(q)
        for row in db.scalars(statement):
            names = [row.name, row.organization, row.detail_organization or "", row.code or "", *row.categories]
            names.extend(value for member in row.members for value in member.values())
            if not needle or any(needle in normalize(name) for name in names):
                matches.append(row)
    matches.sort(key=lambda row: (row.name, row.kind, row.organization, row.id))
    if sort == "definition":
        matches.sort(key=lambda row: DEFINITIONS[row.kind], reverse=descending)
    elif descending and sort == "name":
        matches.reverse()
    start, end = (page - 1) * page_size, page * page_size
    items = []
    for row in matches[start:end]:
        source_url = BUNDLE_URL + row.code if row.code else ITEM_URL
        item = {"id": row.id, "kind": row.kind, "source": SOURCE, "name": row.name,
                "definition": DEFINITIONS[row.kind], "organization": row.organization, "source_url": source_url,
                "source_as_of": row.as_of, "status": "ACTIVE", "record_version": 1}
        if row.code:
            item.update(bundle_code=row.code, detail_organization=row.detail_organization,
                        categories=row.categories, members=row.members)
        items.append(item)
    return {"items": items, "total": len(matches), "page": page, "page_size": page_size,
            "next_page": page + 1 if end < len(matches) else None, "alias_status": None, "alias_targets": []}
