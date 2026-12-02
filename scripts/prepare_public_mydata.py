"""Capture the public MyData portal catalogs. Requires lxml to read the HTML."""
import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from lxml import html


BASE = "https://www.mydata.go.kr/pc/intro/"
ITEMS = BASE + "pvsnTrgtSfif.do"
BUNDLES = BASE + "introBundleInfoView.do"


def page(url, form=None):
    request = Request(url, data=urlencode(form).encode() if form else None, headers={
        "Referer": BUNDLES, "Origin": "https://www.mydata.go.kr", "X-Requested-With": "XMLHttpRequest",
    })
    with urlopen(request, timeout=20) as response:
        return html.fromstring(response.read().decode("utf-8"))


def label(value):
    return " ".join((value if isinstance(value, str) else value.text_content()).split())


def personal_information():
    document = page(ITEMS)
    table, = document.xpath("//table[thead//th[contains(., '정보보유기관')]]")
    expected = int(re.search(r"\((\d+)종\)", label(table.xpath("./thead//th")[1]))[1])
    items = []
    for row in table.xpath("./tbody/tr"):
        holder, names = row.xpath("./td")
        organization, count = re.fullmatch(r"(.+) \((\d+)\)", label(holder)).groups()
        entries = [label(span) for span in names.xpath("./span")]
        if len(entries) != int(count) or not all(entries):
            raise ValueError(f"Unexpected item count for {organization}")
        items.extend({"name": name, "organization": organization} for name in entries)
    if len(items) != expected or len({(item["organization"], item["name"]) for item in items}) != expected:
        raise ValueError("Personal information list is incomplete or has duplicates")
    return items


def bundle_page(number):
    document = page(BASE + "introBundleInfoList.do", {"sortType": "02", "tabGubun": 2, "pageIndex": number})
    total, = document.xpath("//span[@class='resultnum']")
    links = document.xpath("//a[@class='text-title']")
    return int(label(total).replace(",", "")), [
        (re.search(r"fn_bundleDetailView\('(\d+)'\)", link.get("href"))[1], label(link),
         label(link.xpath("../../../div[@class='right-content']/span")[0])) for link in links
    ]


def bundle_detail(record):
    code, name, organization = record
    url = BASE + "introBundleInfoDetail.do?" + urlencode({"bundleSeqno": code})
    document = page(url)
    title, = document.xpath("//div[@class='detail_title3']/h2")
    owner, = title.xpath("./span[@class='title-info']")
    if label(" ".join(title.xpath("./text()"))) != name:
        raise ValueError(f"Bundle title disagrees with the list for {code}")
    members = []
    for row in document.xpath("//table[@id='divpackDayList']/tbody/tr"):
        providers = row.xpath("./th")
        if not providers:
            continue
        members.extend({"organization": label(providers[0]), "name": label(item)} for item in row.xpath("./td/div") if label(item))
    return {"code": code, "name": name, "organization": organization, "detail_organization": label(owner),
            "categories": [label(node) for node in document.xpath("//p[@class='sub_title3']/span") if label(node)],
            "members": members}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--as-of", required=True, help="Catalog capture date in ISO format")
    args = parser.parse_args()
    items = personal_information()
    total, bundles = bundle_page(1)
    if not bundles or total < len(bundles):
        raise ValueError("Unexpected bundle pagination")
    pages = (total + len(bundles) - 1) // len(bundles)
    with ThreadPoolExecutor(max_workers=4) as executor:
        for page_total, records in executor.map(bundle_page, range(2, pages + 1)):
            if page_total != total:
                raise ValueError("Bundle total changed during capture")
            bundles.extend(records)
        if len(bundles) != total or len({bundle[0] for bundle in bundles}) != total:
            raise ValueError("Bundle listing is incomplete or has duplicates")
        details = list(executor.map(bundle_detail, bundles))
    data = {"as_of": args.as_of, "items": items, "bundles": details}
    lines = [f'  {json.dumps("as_of")}: {json.dumps(args.as_of)},']
    for key in ("items", "bundles"):
        lines.append(f'  "{key}": [')
        lines.append(",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in data[key]))
        lines.append("  ]," if key == "items" else "  ]")
    args.output.write_text("{\n" + "\n".join(lines) + "\n}\n", encoding="utf-8", newline="\n")
    print(f"Captured {len(items)} personal information entries and {len(details)} bundles")


if __name__ == "__main__":
    main()
