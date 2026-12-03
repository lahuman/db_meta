import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react"
import { createRoot } from "react-dom/client"
import { flexRender, getCoreRowModel, useReactTable, type ColumnDef, type SortingState } from "@tanstack/react-table"
import { ArrowDownUp, BookOpen, ChevronLeft, ChevronRight, CircleHelp, Copy, Database, Download, History, Layers3, LogOut, Plus, Search, Settings, Terminal, Upload } from "lucide-react"
import { Badge } from "@astryxdesign/core/Badge"
import { Button } from "@astryxdesign/core/Button"
import { Theme } from "@astryxdesign/core/theme"
import { neutralTheme } from "@astryxdesign/theme-neutral/built"
import "@astryxdesign/core/reset.css"
import "@astryxdesign/core/astryx.css"
import "@astryxdesign/theme-neutral/theme.css"
import "@astryxdesign/theme-neutral/fonts.css"
import "./style.css"
import { Label } from "./components/ui/label"

type Kind = "terms" | "words" | "domains"
type MyDataKind = "mydata_items" | "mydata_bundles"
type SearchKind = Kind | MyDataKind
type MyDataMember = { name: string; organization: string }
type DomainMapping = {
  dbms: string; verified_version: string; physical_type: string;
  length?: number | null; precision?: number | null; scale?: number | null;
  verification: "VERIFIED" | "CONDITIONAL" | "UNVERIFIED"; conditions: string;
}
type Item = {
  id: string; kind?: SearchKind; name: string; definition: string; status: string; source: string;
  record_version: number; physical_name?: string; abbreviation?: string; english_name?: string;
  postgresql_type?: string; logical_type?: string; domain_id?: string; word_ids?: string[];
  synonyms?: string[]; matched_synonyms?: string[]; matched_by?: string; usage_notes?: string;
  mappings?: DomainMapping[];
  organization?: string; detail_organization?: string; bundle_code?: string; categories?: string[];
  members?: MyDataMember[]; source_url?: string; source_as_of?: string;
  referenced_terms?: Item[]; [key: string]: unknown
}
type Envelope<T> = { dictionary_revision: number; result: T }
type Page = { items: Item[]; total: number; next_page: number | null; alias_status: string | null }
type Session = { username: string; role: "ADMIN" | "VIEWER"; mcp_url: string }
type Token = { id: string; label: string; revoked: boolean; expires_at: number | null }
type Preview = { confirmation?: string; errors?: { line: number; message: string }[]; changes?: unknown; affected_terms?: unknown }
type JsonObject = Record<string, unknown>

const kinds: Record<Kind, string> = { terms: "표준용어", words: "표준단어", domains: "표준도메인" }
const myDataKinds: Record<MyDataKind, string> = { mydata_items: "본인정보", mydata_bundles: "묶음정보" }
const kindIcons = { terms: BookOpen, words: Layers3, domains: Database, mydata_items: BookOpen, mydata_bundles: Layers3 }
const myDataSource = "PUBLIC_MYDATA"
const searchSources: Record<string, string> = {
  "": "전체 표준사전", MOIS_2025_11: "공공데이터 공통표준 (2025.11)", [myDataSource]: "공공 마이데이터", INTERNAL: "내부 표준", DEMO: "데모",
}
const sourceNames: Record<string, string> = { ...searchSources, MOIS_2025_11: "행정안전부" }
const states: Record<string, string> = { ACTIVE: "사용 중", DRAFT: "초안", DEPRECATED: "사용 중지" }
const dbmsNames: Record<string, string> = { postgresql: "PostgreSQL", oracle: "Oracle", mysql: "MySQL" }
const verificationNames: Record<DomainMapping["verification"], string> = {
  UNVERIFIED: "미검증", VERIFIED: "검증됨", CONDITIONAL: "조건부",
}
const nav = [
  ["search", "통합검색", Search], ["terms", kinds.terms, BookOpen], ["words", kinds.words, Layers3],
  ["domains", kinds.domains, Database], ["resolve", "용어 찾기", CircleHelp],
  ["csv", "가져오기와 내보내기", Upload], ["agent", "에이전트 연결", Terminal], ["settings", "설정과 변경 이력", Settings],
] as const
const navGroups = [
  { label: "사전 조회", entries: nav.slice(0, 5) },
  { label: "사전 운영", entries: nav.slice(5) },
]
type Screen = typeof nav[number][0]

async function api<T>(path: string, method = "GET", body?: unknown, token?: string): Promise<T> {
  const response = await fetch("/api/v1" + path, {
    method, headers: { "Content-Type": "application/json", "X-Standards-Request": "1", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    ...(token ? { credentials: "omit", cache: "no-store" } : {}),
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    const details = data.details ?? data.detail
    const message = typeof details === "string" ? details : data.message ?? "필드 값을 확인하세요."
    throw new Error(message + (details && typeof details !== "string" ? "\n" + JSON.stringify(details, null, 2) : ""))
  }
  return data as T
}

function Json({ value }: { value: unknown }) { return <pre>{JSON.stringify(value, null, 2)}</pre> }
function Field({ name, label, children }: { name: string; label: string; children: ReactNode }) {
  return <div className="field"><Label htmlFor={name}>{label}</Label>{children}</div>
}
function Status({ value }: { value: string }) {
  return <Badge variant={value === "ACTIVE" ? "success" : value === "DRAFT" ? "warning" : "neutral"} label={states[value] ?? value} />
}
function CopyButton({ value, label }: { value: string; label: string }) {
  const [status, setStatus] = useState("")
  return <button className="icon-copy" type="button" title={label} aria-label={label} onClick={() => {
    navigator.clipboard.writeText(value).then(() => setStatus("복사됨"), () => setStatus("복사 실패"))
  }}><Copy size={14} /><span role="status">{status}</span></button>
}

function Login({ onLogin }: { onLogin: () => void }) {
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError("")
    setBusy(true)
    try { await api("/login", "POST", Object.fromEntries(new FormData(event.currentTarget))); onLogin() }
    catch (err) { setError(String(err)) } finally { setBusy(false) }
  }
  return <div className="login"><form className="panel login-panel" onSubmit={submit}>
    <span className="logo"><Database size={20} /></span><h1>데이터 표준사전</h1>
    <p className="muted">조직 계정으로 로그인하세요.</p>
    <Field name="username" label="아이디"><input id="username" name="username" autoComplete="username" required /></Field>
    <Field name="password" label="비밀번호"><input id="password" name="password" type="password" autoComplete="current-password" required /></Field>
    {error && <div className="error" role="alert">{error}</div>}
    <Button variant="primary" type="submit" width="100%" size="lg" isLoading={busy} label="로그인" />
    <a className="button" href="?connect=1">외부 MCP 사용 신청</a>
  </form></div>
}

async function all(kind: SearchKind, options: { q?: string; source?: string; revision?: number; token?: string } = {}) {
  const items: Item[] = []
  let page: number | null = 1
  let revision = options.revision
  while (page !== null) {
    const response: Envelope<Page> = await api("/search?" + new URLSearchParams({ kind, page: String(page), page_size: "100",
      ...(options.q ? { q: options.q } : {}), ...(options.source ? { source: options.source } : {}),
      ...(revision === undefined ? {} : { expected_revision: String(revision) }) }), "GET", undefined, options.token)
    items.push(...response.result.items)
    page = response.result.next_page
    revision = response.dictionary_revision
  }
  return items
}

function Dictionary({ screen, admin, revision, onRevision, token }: { screen: Screen; admin: boolean; revision: number; onRevision: (n: number) => void; token?: string }) {
  const [preferences, setPreferences] = useState<Record<string, { q: string; source: string; status: string; page: number; kind: SearchKind; sorting: SortingState }>>({})
  const filters = preferences[screen] ?? { q: "", source: "", status: "", page: 1, kind: "terms", sorting: [] }
  const { q, source, status, page, sorting } = filters
  const kind = screen === "search" ? filters.kind : screen as Kind
  const isMyData = kind === "mydata_items" || kind === "mydata_bundles"
  const kindChoices: Partial<Record<SearchKind, string>> = isMyData ? myDataKinds : kinds
  const sorted = sorting[0]
  const sort = sorted?.id === "physical" && !isMyData ? ({ words: "abbreviation", terms: "physical_name", domains: "logical_type" })[kind] : sorted?.id ?? "name"
  const descending = sorted?.desc ?? false
  const [items, setItems] = useState<Page>()
  const [selection, setSelection] = useState<Item | "new">()
  const [error, setError] = useState("")
  const [loading, setLoading] = useState(true)
  const detailRequest = useRef(0)
  function filter(patch: Partial<typeof filters>) { setPreferences(value => ({ ...value, [screen]: { ...filters, ...patch } })) }
  function closeDetail() { detailRequest.current += 1; setSelection(undefined) }
  useEffect(() => {
    let cancelled = false
    setLoading(true); setError("")
    const params = new URLSearchParams({ kind, q, page: String(page), page_size: "15", sort, descending: String(descending) })
    if (source) params.set("source", source)
    if (status) params.set("status", status)
    api<Envelope<Page>>("/search?" + params, "GET", undefined, token).then(result => {
      if (!cancelled) { setItems(result.result); onRevision(result.dictionary_revision) }
    }).catch(err => { if (!cancelled) setError(String(err)) }).finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [kind, q, source, page, status, sort, descending, revision, onRevision, token])
  useEffect(() => { detailRequest.current += 1; setSelection(undefined) }, [screen, kind, source])

  async function open(row: Item) {
    if (isMyData) { setSelection(row); return }
    const request = ++detailRequest.current
    try {
      const detail = await api<Envelope<Item>>("/records/" + kind + "/" + row.id, "GET", undefined, token)
      if (detailRequest.current === request) setSelection(detail.result)
    } catch (err) { if (detailRequest.current === request) setError(String(err)) }
  }

  const nameColumn: ColumnDef<Item> = { accessorKey: "name", header: isMyData ? "정보명" : "표준명",
    cell: ({ row }) => <button className="link" onClick={() => void open(row.original)}>{row.original.name}</button> }
  const sourceColumn: ColumnDef<Item> = { accessorKey: "source", header: "출처", enableSorting: !isMyData,
    cell: ({ row }) => <span className="source" title={row.original.source}>
      {row.original.source.startsWith("MOIS_") ? "행정안전부" : sourceNames[row.original.source] ?? row.original.source}</span> }
  const columns: ColumnDef<Item>[] = [
    nameColumn,
    ...(isMyData ? ([
      { accessorKey: "organization", header: kind === "mydata_items" ? "보유기관" : "이용기관", enableSorting: false },
      ...(kind === "mydata_bundles" ? [{ accessorKey: "bundle_code", header: "묶음 코드", enableSorting: false }] : []),
    ] satisfies ColumnDef<Item>[]) : ([
    { id: "physical", accessorFn: row => row.physical_name ?? row.abbreviation ?? row.logical_type, header: kind === "words" ? "약어" : kind === "terms" ? "물리명" : "논리 자료형",
      cell: ({ getValue }) => getValue() ? <span className="code-cell"><code>{String(getValue())}</code><CopyButton value={String(getValue())} label="물리명 또는 약어 복사" /></span> : "—" },
    ...(kind === "terms" ? [{ accessorKey: "postgresql_type", header: "PostgreSQL 타입",
      cell: ({ row }: { row: { original: Item } }) => row.original.postgresql_type ? <span className="code-cell"><code>{row.original.postgresql_type}</code><CopyButton value={row.original.postgresql_type} label="타입 복사" /></span> : "매핑 없음" }] : []),
    { accessorKey: "definition", header: "정의", cell: ({ row }) => <>{row.original.definition}{!!row.original.matched_synonyms?.length && <small className="alias">동의어 일치 · {row.original.matched_synonyms.join(", ")}</small>}</> },
    { accessorKey: "status", header: "상태", cell: ({ row }) => <Status value={row.original.status} /> },
    ] satisfies ColumnDef<Item>[])),
    sourceColumn,
  ]
  const table = useReactTable({ data: items?.items ?? [], columns, state: { sorting }, getCoreRowModel: getCoreRowModel(),
    manualSorting: true, enableMultiSort: false, onSortingChange: update => filter({ page: 1, sorting: typeof update === "function" ? update(sorting) : update }) })

  return <>
    <div className="head"><div><h1>{screen === "search" ? "통합검색" : kindChoices[kind]}</h1>
      <p>{screen === "search" ? "공통표준과 공공 마이데이터를 출처별로 찾아보세요." : "표준 명칭, 물리명과 PostgreSQL 데이터 타입을 찾아보세요."}</p></div>
      {admin && !isMyData && <Button variant="primary" size="lg" icon={<Plus size={17} />} label={kinds[kind] + " 등록"}
        onClick={() => { detailRequest.current += 1; setSelection("new") }} />}
    </div>
    <section className="panel dictionary-results" aria-label="사전 검색 결과">
      <div className="toolbar dictionary-toolbar"><div className="search"><Search size={17} /><input aria-label="검색어"
        placeholder={kind === "mydata_bundles" ? "서비스명, 묶음 코드, 구성 항목 검색" : isMyData ? "본인정보명, 보유기관 검색" : "한글명, 영문명, 약어, 동의어 검색"}
        value={q} onChange={event => { closeDetail(); filter({ q: event.target.value, page: 1 }) }} /></div>
        {screen === "search" && <select aria-label="출처 필터" value={source} onChange={event => {
          const selected = event.target.value
          closeDetail()
          filter({ source: selected, kind: selected === myDataSource ? "mydata_items" : isMyData ? "terms" : kind,
            status: selected === myDataSource ? "" : status, page: 1, sorting: [] })
        }}>{Object.entries(searchSources).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select>}
        {!isMyData && <select aria-label="상태 필터" value={status} onChange={event => filter({ status: event.target.value, page: 1 })}><option value="">전체 상태</option>{Object.entries(states).map(([key, value]) => <option key={key} value={key}>{value}</option>)}</select>}
      </div>
      {screen === "search" && <div className="tabs" role="group" aria-label="사전 종류">{(Object.keys(kindChoices) as SearchKind[]).map(key => {
        const Icon = kindIcons[key]
        return <button key={key} aria-pressed={key === kind} className={key === kind ? "selected" : ""}
          onClick={() => { closeDetail(); filter({ kind: key, page: 1, sorting: [] }) }}><Icon size={16} />{kindChoices[key]}</button>
      })}</div>}
      {error && <div className="error" role="alert">{error}</div>}
      {!loading && items?.alias_status === "AMBIGUOUS" && <p className="toolbar" role="status">이 동의어와 일치하는 표준이 여러 개입니다.</p>}
      <div className="table-scroll" role="region" aria-label="검색 결과 표" tabIndex={0}><table><thead>{table.getHeaderGroups().map(group => <tr key={group.id}>{group.headers.map(header =>
        <th key={header.id} aria-sort={header.column.getIsSorted() === "asc" ? "ascending" : header.column.getIsSorted() === "desc" ? "descending" : undefined}>
          {header.column.getCanSort() ? <button onClick={header.column.getToggleSortingHandler()}>{flexRender(header.column.columnDef.header, header.getContext())}<ArrowDownUp size={12} /></button> : flexRender(header.column.columnDef.header, header.getContext())}</th>)}</tr>)}</thead>
        <tbody>{!loading && table.getRowModel().rows.map(row => <tr key={row.original.id}>{row.getVisibleCells().map(cell => <td key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</td>)}</tr>)}</tbody>
      </table></div>
      {(loading || !items?.items.length) && <p className="empty" role="status">{loading ? "불러오는 중…" : error ? "결과를 불러올 수 없습니다." : "검색 조건에 맞는 항목이 없습니다."}</p>}
      <div className="pager"><span>총 <strong>{(items?.total ?? 0).toLocaleString("ko-KR")}</strong>건 · {page} 페이지</span><div><button aria-label="이전 페이지" disabled={page === 1} onClick={() => filter({ page: page - 1 })}><ChevronLeft size={16} /></button>
        <button aria-label="다음 페이지" disabled={!items?.next_page} onClick={() => filter({ page: page + 1 })}><ChevronRight size={16} /></button></div></div>
    </section>
    {selection && (isMyData ? selection !== "new" && <MyDataDetail key={selection.id} item={selection} kind={kind} revision={revision} token={token} close={closeDetail} /> :
      <Editor key={selection === "new" ? "new" : selection.id} item={selection === "new" ? undefined : selection} kind={kind} admin={admin} close={closeDetail} onRevision={onRevision} />)}
  </>
}

type MyDataDetailItem = Pick<Item, "name" | "organization" | "source" | "source_url" | "source_as_of" |
  "bundle_code" | "detail_organization" | "categories" | "members">
type MyDataView = { detail: MyDataDetailItem; kind: MyDataKind; fromBundle?: boolean }

function sameMyDataItem(left: MyDataMember, right: Pick<Item, "name" | "organization">) {
  const normalize = (value: string) => value.normalize("NFKC").toLowerCase().replace(/\s+/g, "")
  return normalize(left.name) === normalize(right.name) && normalize(left.organization) === normalize(right.organization ?? "")
}

function RelatedMyDataBundles({ name, organization, revision, token, open }: {
  name: string; organization: string; revision: number; token?: string; open: (bundle: Item) => void;
}) {
  const [bundles, setBundles] = useState<Item[]>()
  const [error, setError] = useState("")
  useEffect(() => {
    let cancelled = false
    setBundles(undefined)
    setError("")
    all("mydata_bundles", { source: myDataSource, q: organization, revision, token }).then(candidates => {
      if (!cancelled) setBundles(candidates.filter(bundle => bundle.members?.some(member => sameMyDataItem(member, { name, organization }))))
    }).catch(err => { if (!cancelled) setError(String(err)) })
    return () => { cancelled = true }
  }, [name, organization, revision, token])

  return <>
    <h3>포함된 묶음정보{bundles ? ` ${bundles.length.toLocaleString("ko-KR")}건` : ""}</h3>
    {error ? <div role="alert" className="error">{error}</div> : !bundles ? <p role="status">묶음정보를 불러오는 중…</p> :
      bundles.length > 0 ? <div className="table-scroll mydata-members"><table aria-label="포함된 묶음정보">
        <thead><tr><th scope="col">묶음정보 · 코드</th><th scope="col">이용기관</th></tr></thead>
        <tbody>{bundles.map(bundle => <tr key={bundle.id}>
          <td><button type="button" className="link" onClick={() => open(bundle)}>{bundle.name} <code>{bundle.bundle_code}</code></button></td>
          <td>{bundle.organization}</td></tr>)}</tbody>
      </table></div> : <p>이 항목이 포함된 공개 묶음정보가 없습니다.</p>}
  </>
}

function MyDataDetail({ item, kind, revision, token, close }: { item: Item; kind: MyDataKind; revision: number; token?: string; close: () => void }) {
  const section = useRef<HTMLElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const latestRequest = useRef(0)
  const [history, setHistory] = useState<MyDataView[]>([])
  const [pending, setPending] = useState(false)
  const [error, setError] = useState("")
  const { detail, kind: detailKind, fromBundle } = history.at(-1) ?? { detail: item, kind }
  const previousKind = history.at(-2)?.kind ?? kind
  const bundle = detailKind === "mydata_bundles"
  const members = detail.members ?? []
  useEffect(() => {
    section.current?.scrollIntoView({ block: "start" })
    heading.current?.focus({ preventScroll: true })
  }, [detail])

  async function openMember(member: MyDataMember) {
    const request = ++latestRequest.current
    setError("")
    setPending(true)
    try {
      const candidates = await all("mydata_items", { source: myDataSource, q: member.organization, revision, token })
      if (request !== latestRequest.current) return
      const matches = candidates.filter(candidate => sameMyDataItem(member, candidate))
      const catalogItem = matches.length === 1 ? matches[0] : undefined
      const memberDetail = catalogItem ?? { ...member, source: detail.source, source_url: detail.source_url, source_as_of: detail.source_as_of }
      setHistory(previous => [...previous, { detail: memberDetail, kind: "mydata_items", fromBundle: !catalogItem }])
    } catch (err) {
      if (request === latestRequest.current) setError(String(err))
    } finally {
      if (request === latestRequest.current) setPending(false)
    }
  }

  function goBack() {
    latestRequest.current += 1
    setError("")
    setPending(false)
    setHistory(previous => previous.slice(0, -1))
  }

  return <section ref={section} className="panel editor" aria-label={myDataKinds[detailKind] + " 상세"}>
    <div className="section-head"><h2 ref={heading} tabIndex={-1}>{detail.name}</h2><div className="inline">
      {history.length > 0 && <button type="button" onClick={goBack}>{myDataKinds[previousKind]}로 돌아가기</button>}
      <button type="button" onClick={close}>닫기</button>
    </div></div>
    <dl className="grid mydata-summary">
      {detail.bundle_code && <div><dt>묶음 코드</dt><dd className="code-cell"><code>{detail.bundle_code}</code><CopyButton value={detail.bundle_code} label="묶음 코드 복사" /></dd></div>}
      <div><dt>{bundle ? "이용기관" : "보유기관"}</dt><dd>{detail.organization}</dd></div>
      {detail.detail_organization && detail.detail_organization !== detail.organization && <div><dt>상세 페이지 기관</dt><dd>{detail.detail_organization}</dd></div>}
      {!!detail.categories?.length && <div><dt>분류</dt><dd>{detail.categories.join(" / ")}</dd></div>}
      <div><dt>출처</dt><dd>{detail.source_url ? <a href={detail.source_url} target="_blank" rel="noreferrer">
        {fromBundle ? "공공 마이데이터 묶음 상세" : "공공 마이데이터 공식 목록"}</a> : sourceNames[detail.source]}</dd></div>
      {detail.source_as_of && <div><dt>목록 기준일</dt><dd>{detail.source_as_of}</dd></div>}
    </dl>
    {pending && <p role="status">본인정보를 불러오는 중…</p>}
    {error && <div className="error" role="alert">{error}</div>}
    {bundle && <><h3>구성 항목 {members.length.toLocaleString("ko-KR")}건</h3>
      {members.length ? <div className="table-scroll mydata-members"><table aria-label="구성 항목">
        <thead><tr><th scope="col">본인정보명</th><th scope="col">보유기관</th></tr></thead>
        <tbody>{members.map((member, index) => <tr key={`${member.name}-${member.organization}-${index}`}>
          <td><button type="button" className="link" onClick={() => void openMember(member)}>{member.name}</button></td><td>{member.organization}</td></tr>)}</tbody>
      </table></div> : <p>공개된 구성 항목이 없습니다.</p>}</>}
    {!bundle && detail.organization && <RelatedMyDataBundles key={JSON.stringify([detail.name, detail.organization])} name={detail.name}
      organization={detail.organization} revision={revision} token={token} open={related => setHistory(previous => [...previous, { detail: related, kind: "mydata_bundles" }])} />}
  </section>
}

const extras: Record<Kind, string[]> = {
  words: ["english_name", "abbreviation", "synonyms", "forbidden_aliases", "is_type_word"],
  terms: ["physical_name", "word_ids", "domain_id", "synonyms", "usage_notes", "replacement_term_id"],
  domains: ["logical_type", "length", "length_unit", "precision", "scale", "allowed_values", "format_description", "mappings"],
}
const mappingTypes = ["STRING", "INTEGER", "DECIMAL", "BOOLEAN", "DATE", "LOCAL_DATETIME", "INSTANT"]

function DomainMappings({ mappings, onChange }: { mappings: DomainMapping[]; onChange: (mappings: DomainMapping[]) => void }) {
  return <section aria-label="DBMS별 매핑" className="domain-mappings">
    <div className="section-head"><h3>DBMS별 매핑</h3><button type="button" disabled={mappings.length >= 30}
      onClick={() => onChange([...mappings, { dbms: "", physical_type: "", verified_version: "", verification: "UNVERIFIED", conditions: "" }])}>매핑 추가</button></div>
    <datalist id="mapping-dbms-options">{Object.entries(dbmsNames).map(([key, label]) => <option key={key} value={key} label={label} />)}</datalist>
    {mappings.map((mapping, index) => {
      const id = `domain-mapping-${index}`
      function update(patch: Partial<DomainMapping>) { onChange(mappings.map((row, position) => position === index ? { ...row, ...patch } : row)) }
      return <fieldset key={id} className="domain-mapping">
        <legend>{(dbmsNames[mapping.dbms] ?? mapping.dbms) || "새 매핑"}</legend>
        <div className="grid">
          <Field name={`${id}-dbms`} label="DBMS"><input id={`${id}-dbms`} list="mapping-dbms-options" required pattern="[a-z][a-z0-9_]*"
            value={mapping.dbms} onChange={event => update({ dbms: event.target.value.toLowerCase() })} /></Field>
          <Field name={`${id}-version`} label="DBMS 버전"><input id={`${id}-version`} required value={mapping.verified_version}
            onChange={event => update({ verified_version: event.target.value })} /></Field>
          <Field name={`${id}-type`} label="물리 타입"><input id={`${id}-type`} required maxLength={200} value={mapping.physical_type}
            onChange={event => update({ physical_type: event.target.value })} /></Field>
          <Field name={`${id}-verification`} label="검증 상태"><select id={`${id}-verification`} value={mapping.verification}
            onChange={event => update({ verification: event.target.value as DomainMapping["verification"] })}>
            {Object.entries(verificationNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></Field>
        </div>
        <div className="grid">{([["length", "길이", 1], ["precision", "정밀도", 0], ["scale", "소수 자릿수", 0]] as const).map(([field, label, min]) =>
          <Field key={field} name={`${id}-${field}`} label={label}><input id={`${id}-${field}`} type="number" min={min} value={mapping[field] ?? ""}
            onChange={event => update({ [field]: event.target.value === "" ? null : event.target.valueAsNumber })} /></Field>)}</div>
        <Field name={`${id}-conditions`} label="적용 조건"><input id={`${id}-conditions`} value={mapping.conditions}
          onChange={event => update({ conditions: event.target.value })} /></Field>
        <button type="button" onClick={() => onChange(mappings.filter((_, position) => position !== index))}>매핑 제거</button>
      </fieldset>
    })}
  </section>
}

function Editor({ item, kind, admin, close, onRevision }: { item?: Item; kind: Kind; admin: boolean; close: () => void; onRevision: (n: number) => void }) {
  const section = useRef<HTMLElement>(null)
  const [editing, setEditing] = useState(!item)
  const [data, setData] = useState<JsonObject>(() => item ? Object.fromEntries(["name", "definition", "status", "source", ...extras[kind]].map(key => [key, item[key]])) :
    { name: "", definition: "", status: "DRAFT", source: "INTERNAL", ...(kind === "terms" ? { word_ids: [] } : kind === "domains" ? { logical_type: "STRING", mappings: [] } : {}) })
  const [words, setWords] = useState<Item[]>([])
  const [domains, setDomains] = useState<Item[]>([])
  const [policy, setPolicy] = useState("lower")
  const [selectedWord, setSelectedWord] = useState("")
  const [reason, setReason] = useState("")
  const [error, setError] = useState("")
  const [staged, setStaged] = useState<Envelope<Preview>>()
  const [busy, setBusy] = useState(false)
  useEffect(() => { section.current?.scrollIntoView({ block: "start" }) }, [])
  useEffect(() => {
    if (kind !== "terms" || !editing) return
    Promise.all([all("words"), all("domains"), api<Envelope<{ naming: string }>>("/policy")]).then(([wordRows, domainRows, p]) => {
      setWords(wordRows); setDomains(domainRows); setPolicy(p.result.naming)
    }).catch(e => setError(String(e)))
  }, [kind, editing])
  function set(name: string, value: unknown) { setData(current => ({ ...current, [name]: value })); setStaged(undefined) }
  const ids = data.word_ids as string[] ?? []
  const physical = ids.map(id => words.find(word => word.id === id)?.abbreviation ?? "").join("_")
  const suggested = policy === "upper" ? physical.toUpperCase() : physical
  const text = (name: string, label: string, type = "text") => <Field name={name} label={label}><input id={name} type={type}
    value={String(data[name] ?? "")} onChange={event => set(name, type === "number" ? event.target.value ? Number(event.target.value) : null : event.target.value)} /></Field>
  const select = (name: string, label: string, choices: Record<string, string>) => <Field name={name} label={label}><select id={name} value={String(data[name] ?? "")} onChange={event => set(name, event.target.value || null)}>{Object.entries(choices).map(([key, value]) => <option value={key} key={key}>{value}</option>)}</select></Field>
  function lines(name: string, label: string) {
    return <Field name={name} label={label}><textarea id={name} defaultValue={(data[name] as string[] | undefined)?.join("\n") ?? ""}
      onChange={event => set(name, event.target.value.split("\n").map(line => line.trim()).filter(Boolean))} /></Field>
  }
  const jsonField = (name: string, label: string, fallback: unknown) => <Field name={name} label={label}><textarea id={name} className="mono" rows={5}
    defaultValue={JSON.stringify(data[name] ?? fallback, null, 2)} onChange={event => set(name, event.target.value)} /></Field>
  async function save(preview: boolean) {
    setError(""); setBusy(true)
    try {
      const parsed = { ...data }
      if (typeof parsed.forbidden_aliases === "string") parsed.forbidden_aliases = JSON.parse(parsed.forbidden_aliases)
      if (parsed.replacement_term_id === "") parsed.replacement_term_id = null
      const response = await api<Envelope<Preview>>("/changes" + (preview ? "/preview" : ""), "POST", {
        changes: [{ kind, data: parsed, ...(item ? { id: item.id, record_version: item.record_version } : {}) }],
        reason, ...(preview ? {} : { confirmation: staged?.result.confirmation, expected_revision: staged?.dictionary_revision }),
      })
      if (preview) setStaged(response)
      else { onRevision(response.dictionary_revision); close() }
    } catch (err) { setError(String(err)) } finally { setBusy(false) }
  }
  return <section ref={section} className="panel editor" aria-label={kinds[kind] + " 상세"}>
    <div className="section-head"><h2>{item ? item.name : kinds[kind] + " 등록"}</h2><button onClick={close}>닫기</button></div>
    {!editing && item ? <>
      <p>{item.definition}</p><Status value={item.status} />
      {item.referenced_terms && <p>참조 용어 · {item.referenced_terms.map(term => term.name).join(", ") || "없음"}</p>}
      {kind === "domains" && <><h3>DBMS별 매핑</h3>{item.mappings?.length ? <ul>{item.mappings.map(mapping =>
        <li key={mapping.dbms}>{dbmsNames[mapping.dbms] ?? mapping.dbms} {mapping.verified_version} · <code>{mapping.physical_type}</code> · {verificationNames[mapping.verification]}</li>)}</ul> : <p>등록된 매핑이 없습니다.</p>}</>}
      <details><summary>상세 속성</summary><Json value={item} /></details>
      {admin && <Button variant="primary" label="수정" onClick={() => setEditing(true)} />}
    </> : <form onSubmit={event => { event.preventDefault(); void save(true) }}>
      <div className="grid">{text("name", "표준명")}{select("status", "상태", states)}{text("source", "출처")}</div>
      <Field name="definition" label="정의"><textarea id="definition" required value={String(data.definition ?? "")} onChange={event => set("definition", event.target.value)} /></Field>
      {kind !== "domains" && lines("synonyms", "동의어 (한 줄에 하나)")}
      {kind === "words" && <><div className="grid">{text("english_name", "영문명")}{text("abbreviation", "영문약어")}</div>
        <label className="check"><input type="checkbox" checked={Boolean(data.is_type_word)} onChange={event => set("is_type_word", event.target.checked)} /> 분류어</label>
        {jsonField("forbidden_aliases", "금칙어와 대체 안내 (JSON 객체)", {})}</>}
      {kind === "terms" && <>
        <Field name="word-select" label="구성 단어"><div className="inline"><select id="word-select" value={selectedWord} onChange={event => setSelectedWord(event.target.value)}>
          <option value="">단어 선택</option>{words.map(word => <option key={word.id} value={word.id}>{word.name} · {word.abbreviation}</option>)}</select>
          <button type="button" disabled={!selectedWord} onClick={() => set("word_ids", [...ids, selectedWord])}>추가</button></div></Field>
        <ol className="word-order">{ids.map((id, i) => <li key={id + i}>{words.find(word => word.id === id)?.name ?? id}
          <button type="button" aria-label="앞으로 이동" disabled={!i} onClick={() => set("word_ids", ids.map((v, at) => at === i ? ids[i - 1] : at === i - 1 ? id : v))}>↑</button>
          <button type="button" onClick={() => set("word_ids", ids.filter((_, at) => at !== i))}>제거</button></li>)}</ol>
        {suggested && <p>물리명 후보 <code>{suggested}</code> <button type="button" onClick={() => set("physical_name", suggested)}>후보 적용</button></p>}
        <div className="grid">{text("physical_name", "물리명")}{select("domain_id", "연결 도메인", { "": "도메인 선택", ...Object.fromEntries(domains.map(row => [row.id, row.name])) })}</div>
        {text("usage_notes", "사용 지침")}{text("replacement_term_id", "대체 용어 ID")}
      </>}
      {kind === "domains" && <><div className="grid">
        {select("logical_type", "논리 자료형", Object.fromEntries(mappingTypes.map(type => [type, type])))}
        {text("length", "길이", "number")}{select("length_unit", "길이 단위", { "": "미지정", CHAR: "문자", BYTE: "바이트" })}
        {text("precision", "정밀도", "number")}{text("scale", "소수 자릿수", "number")}
      </div>{lines("allowed_values", "허용값 (한 줄에 하나)")}{text("format_description", "형식 설명")}
        <DomainMappings mappings={(data.mappings as DomainMapping[] | undefined) ?? []} onChange={mappings => set("mappings", mappings)} />
      </>}
      <Field name="reason" label="변경 사유"><input id="reason" required value={reason} onChange={event => { setReason(event.target.value); setStaged(undefined) }} /></Field>
      {error && <div role="alert" className="error">{error}</div>}
      <div className="inline"><Button variant="primary" type="submit" isDisabled={busy} label="변경 미리보기" />
        {item && data.status !== "DEPRECATED" && <button type="button" onClick={() => set("status", "DEPRECATED")}>사용 중지 선택</button>}</div>
      {staged && <div className="preview"><h3>변경 전후와 영향받는 용어</h3><Json value={{ changes: staged.result.changes, affected_terms: staged.result.affected_terms }} />
        <Button variant="primary" isDisabled={busy} label="확인하고 반영" onClick={() => void save(false)} /></div>}
    </form>}
  </section>
}

function ToolScreen({ screen, revision }: { screen: "resolve" | "validate"; revision: number }) {
  const resolve = screen === "resolve"
  const [input, setInput] = useState("")
  const [target, setTarget] = useState("postgresql")
  const [storedDbms, setStoredDbms] = useState<string[]>([])
  const [result, setResult] = useState<Envelope<unknown>>()
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    let cancelled = false
    api<Envelope<{ stored_dbms: string[] }>>("/policy").then(response => {
      if (!cancelled) setStoredDbms(response.result.stored_dbms ?? [])
    }).catch(() => { if (!cancelled) setStoredDbms([]) })
    return () => { cancelled = true }
  }, [revision])
  async function submit(event: FormEvent) {
    event.preventDefault(); setError(""); setResult(undefined); setBusy(true)
    try {
      const data = resolve ? { logical_names: input.split("\n").map(line => line.trim()).filter(Boolean) } : JSON.parse(input)
      setResult(await api("/" + screen, "POST", { ...data, target_dbms: target, expected_revision: revision }))
    } catch (err) { setError(String(err)) } finally { setBusy(false) }
  }
  return <section className="panel editor">
    <h2>{resolve ? "논리명 해석" : "컬럼 정의 검증"}</h2>
    <form onSubmit={submit}>
      <Field name="target" label="대상 DBMS"><input id="target" list="target-dbms-options" required pattern="[a-z][a-z0-9_]*" maxLength={40}
        value={target} onChange={e => { setTarget(e.target.value.toLowerCase()); setResult(undefined) }} /></Field>
      <datalist id="target-dbms-options">{[...new Set([...Object.keys(dbmsNames), ...storedDbms])].map(dbms =>
        <option key={dbms} value={dbms} label={dbmsNames[dbms] ?? dbms} />)}</datalist>
      <Field name="tool-input" label={resolve ? "한글 논리명 (한 줄에 하나)" : "구조화 컬럼 정의 (JSON)"}>
        <textarea id="tool-input" rows={6} required placeholder={resolve ? "고객번호\n주문금액" : '{"columns":[{"logical_name":"고객번호","physical_name":"cust_no","physical_type":"varchar(20)"}]}'} value={input} onChange={e => setInput(e.target.value)} />
      </Field>
      <button className="primary" disabled={busy}>{busy ? "확인 중…" : resolve ? "용어 찾기" : "검증"}</button>
    </form>
    {error && <div className="error" role="alert">{error}</div>}
    {result && <div className="preview"><div className="inline"><h3>결과 · revision {result.dictionary_revision}</h3>
      <CopyButton label="결과 복사" value={JSON.stringify(result, null, 2)} /></div><Json value={result.result} /></div>}
  </section>
}

function CsvScreen({ admin, onRevision }: { admin: boolean; onRevision: (n: number) => void }) {
  const [kind, setKind] = useState<Kind>("terms")
  const [content, setContent] = useState("")
  const [reason, setReason] = useState("")
  const [result, setResult] = useState<Envelope<Preview>>()
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [busy, setBusy] = useState(false)
  async function upload(preview: boolean) {
    setBusy(true); setError(""); setNotice("")
    try {
      const response = await api<Envelope<Preview>>("/imports" + (preview ? "/preview" : ""), "POST", { kind, content, reason,
        ...(preview ? {} : { confirmation: result?.result.confirmation, expected_revision: result?.dictionary_revision }) })
      if (preview) setResult(response)
      else { setResult(undefined); setNotice("CSV를 반영했습니다."); onRevision(response.dictionary_revision) }
    } catch (err) { setError(String(err)) } finally { setBusy(false) }
  }
  return <><div className="head"><div><h1>가져오기와 내보내기</h1><p>CSV 템플릿을 내려받고 가져올 행을 검토합니다.</p></div></div>
    <section className="panel editor">
      <Field name="csv-kind" label="사전 종류"><select id="csv-kind" value={kind} onChange={event => { setKind(event.target.value as Kind); setResult(undefined) }}>
        {Object.entries(kinds).map(([key, value]) => <option value={key} key={key}>{value}</option>)}</select></Field>
      <div className="inline"><a className="button" href={"/api/v1/csv/" + kind + "?template=true"}><Download size={16} />CSV 템플릿</a>
        <a className="button" href={"/api/v1/csv/" + kind}><Download size={16} />CSV 내보내기</a></div>
      {admin && <form onSubmit={event => { event.preventDefault(); void upload(true) }}>
        <p className="muted">새 항목은 ID와 버전을 비워둡니다. 수정은 내보낸 ID와 record_version을 유지합니다.</p>
        <Field name="csv-file" label="UTF-8 CSV 파일"><input id="csv-file" type="file" accept=".csv,text/csv" required onChange={async event => {
          const file = event.target.files?.[0]; setResult(undefined); setError(""); setContent("")
          if (file && file.size <= 4_000_000) { try { setContent(await file.text()) } catch { setError("CSV 파일을 읽을 수 없습니다.") } }
          else if (file) setError("4MB 이하의 CSV 파일을 선택하세요.")
        }} /></Field>
        <Field name="csv-reason" label="반영 사유"><input id="csv-reason" required value={reason} onChange={event => { setReason(event.target.value); setResult(undefined) }} /></Field>
        <button className="primary" disabled={busy || !content}>오류 미리보기</button>
      </form>}
      {notice && <p role="status">{notice}</p>}{error && <div className="error" role="alert">{error}</div>}
      {result && <div className="preview"><h3>{result.result.errors?.length ? "행별 오류" : "반영할 변경"}</h3>
        <Json value={result.result.errors?.length ? result.result.errors : result.result.changes} />
        {result.result.confirmation && <button className="primary" disabled={busy} onClick={() => void upload(false)}>확인하고 전체 반영</button>}
      </div>}
    </section>{admin && <PublicReleaseScreen onRevision={onRevision} />}</>
}

type ReleaseKey = [Kind, string]
type ReleaseChange = {
  kind: Kind; name: string; action: "ADD" | "UPDATE" | "RETIRE"; conflict: "LOCAL_EDIT" | "LOCAL_COLLISION" | null;
  current: unknown; baseline: unknown; proposed: unknown; requires?: ReleaseKey[]; affected_terms?: string[]
}
const releaseActions = { ADD: "추가", UPDATE: "변경", RETIRE: "폐기" }

function PublicReleaseScreen({ onRevision }: { onRevision: (n: number) => void }) {
  const [release, setRelease] = useState("")
  const [file, setFile] = useState<File>()
  const [reason, setReason] = useState("")
  const [preview, setPreview] = useState<Envelope<{ confirmation: string; changes: ReleaseChange[] }>>()
  const [selected, setSelected] = useState<Map<string, ReleaseKey>>(new Map())
  const [page, setPage] = useState(0)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState("")
  const [error, setError] = useState("")
  const changes = preview?.result.changes ?? []

  function reset() { setPreview(undefined); setSelected(new Map()); setPage(0); setMessage(""); setError("") }

  async function submit(event: FormEvent, apply: boolean) {
    event.preventDefault()
    if (!file) return
    if (!apply) reset()
    setBusy(true); setError("")
    try {
      const payload = { release, snapshot: JSON.parse(await file.text()) }
      if (apply && preview) {
        const response = await api<Envelope<{ approved: number }>>("/public-releases/apply", "POST", {
          ...payload, reason, selected: [...selected.values()], confirmation: preview.result.confirmation,
          expected_revision: preview.dictionary_revision,
        })
        reset()
        setMessage(`${response.result.approved}건을 리비전 ${response.dictionary_revision}에 반영했습니다.`)
        onRevision(response.dictionary_revision)
      } else {
        setPreview(await api("/public-releases/preview", "POST", payload))
      }
    } catch (err) { setError(String(err)) } finally { setBusy(false) }
  }

  return <section className="panel editor">
    <h2>공공 표준 개정판</h2>
    <form onSubmit={event => void submit(event, false)}>
      <Field name="public-release" label="개정판 식별자"><input id="public-release" value={release} placeholder="MOIS_YYYY_MM"
        pattern="MOIS_[0-9]{4}_(0[1-9]|1[0-2])" required disabled={busy}
        onChange={event => { setRelease(event.target.value); reset() }} /></Field>
      <Field name="public-release-file" label="공공 표준 전체 스냅샷 JSON"><input id="public-release-file" type="file" accept=".json,application/json"
        required disabled={busy} onChange={event => { setFile(event.target.files?.[0]); reset() }} /></Field>
      <Button type="submit" variant="primary" label="개정판 미리보기" isLoading={busy && !preview} />
    </form>
    {error && <p role="alert" className="error">{error}</p>}
    {message && <p role="status">{message}</p>}
    {preview && <form onSubmit={event => void submit(event, true)}>
      <p role="status">{changes.length
        ? Object.entries(releaseActions).map(([action, label]) => `${label} ${changes.filter(row => row.action === action).length}건`).join(" · ") +
          ` · 충돌 ${changes.filter(row => row.conflict).length}건 · 선택 ${selected.size}건`
        : "반영할 변경이 없습니다."}</p>
      {changes.slice(page * 25, (page + 1) * 25).map(row => {
        const pair: ReleaseKey = [row.kind, row.name]
        const key = JSON.stringify(pair)
        return <div key={key}>
          <label><input type="checkbox" checked={selected.has(key)} disabled={busy || !!row.conflict} onChange={event => {
            const next = new Map(selected)
            if (event.target.checked) next.set(key, pair)
            else next.delete(key)
            setSelected(next)
          }} /> {releaseActions[row.action]} · {kinds[row.kind]} · {row.name}</label>
          {row.conflict && <span role="status"> · {row.conflict === "LOCAL_EDIT" ? "내부 편집 충돌" : "기존 항목과 중복"}</span>}
          <details><summary>변경 내용</summary>
            <Json value={{ 이전공공표준: row.baseline, 현재사전: row.current, 개정안: row.proposed,
              함께승인할항목: row.requires, 영향받는활성용어: row.affected_terms }} />
          </details>
        </div>
      })}
      {changes.length > 25 && <div className="inline">
        <button type="button" disabled={!page} onClick={() => setPage(page - 1)}>이전</button>
        <span>{page + 1} / {Math.ceil(changes.length / 25)}</span>
        <button type="button" disabled={(page + 1) * 25 >= changes.length} onClick={() => setPage(page + 1)}>다음</button>
      </div>}
      {!!changes.length && <>
        <Field name="release-reason" label="승인 사유"><input id="release-reason" required value={reason} maxLength={200}
          onChange={event => setReason(event.target.value)} /></Field>
        <Button type="submit" variant="primary" label="선택 항목 승인·반영" isLoading={busy} isDisabled={!selected.size} />
      </>}
    </form>}
  </section>
}

type AccessStatus = { status: string; expires_in_days: number | null; claim_until: number | null; expires_at: number | null }
type AccessRequest = AccessStatus & { id: string; applicant: string; contact: string; purpose: string; created_at: number; reviewed_by: string | null }
const accessStates: Record<string, string> = {
  PENDING: "검토 대기", APPROVED: "승인 · 토큰 수령 가능", ACTIVE: "토큰 사용 중", REJECTED: "반려",
  EXPIRED: "토큰 만료", CLAIM_EXPIRED: "수령 기한 만료", REVOKED: "접근 폐기",
}
const accessPrompt = "데이터 표준사전 MCP에서 PostgreSQL 명명규칙과 사전 리비전을 조회해 줘. 같은 리비전에서 API사용여부의 코드 이름, DB 물리명과 도메인 타입을 확인해 줘. 조회 결과로 CREATE TABLE 예제를 작성하고 validate_schema로 검증해 줘. 리비전, 검증 결과와 미해결 항목을 알려 줘."
const accessSteps = ["사용 신청", "승인 확인과 토큰 수령", "클라이언트 설정", "사전 활용"]

function McpAccessSteps({ current }: { current: number }) {
  return <ol className="access-steps" aria-label="외부 MCP 이용 순서">
    {accessSteps.map((step, index) => <li key={step} aria-current={current === index ? "step" : undefined}>{step}</li>)}
  </ol>
}

function McpConnection({ url, token, showToken = true }: { url: string; token?: string; showToken?: boolean }) {
  const [check, setCheck] = useState("")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const config = `[mcp_servers.data_standards]\nurl = ${JSON.stringify(url)}\nbearer_token_env_var = "STANDARDS_MCP_TOKEN"`
  const command = `codex mcp add data_standards --url ${JSON.stringify(url)} --bearer-token-env-var STANDARDS_MCP_TOKEN`

  async function verify() {
    if (!token) return
    setBusy(true); setCheck(""); setError("")
    try {
      async function call<T>(id: number, method: string, params: unknown, protocol?: string): Promise<T> {
        const response = await fetch("/mcp", { method: "POST", credentials: "omit", cache: "no-store",
          headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json",
            Accept: "application/json, text/event-stream", ...(protocol ? { "MCP-Protocol-Version": protocol } : {}) },
          body: JSON.stringify({ jsonrpc: "2.0", id, method, params }) })
        if (!response.ok) throw new Error(`MCP 연결 확인에 실패했습니다. HTTP ${response.status}`)
        const message = await response.json()
        if (message.error || message.result?.isError || !message.result) throw new Error("MCP 정책 조회에 실패했습니다.")
        return message.result
      }
      const session = await call<{ protocolVersion: string }>(1, "initialize", {
        protocolVersion: "2025-11-25", capabilities: {}, clientInfo: { name: "standards-web", version: "1.0" },
      })
      const policy = await call<{ structuredContent: Envelope<{ naming: string }> }>(2, "tools/call",
        { name: "get_standard_policy", arguments: {} }, session.protocolVersion)
      const { dictionary_revision, result } = policy.structuredContent
      setCheck(`연결됨 · 사전 리비전 ${dictionary_revision} · ${result.naming === "upper" ? "대문자 SNAKE_CASE" : "소문자 snake_case"}`)
    } catch (err) { setError(String(err)) } finally { setBusy(false) }
  }

  return <div className="connection-details">
    <h3>클라이언트 설정</h3>
    <Field name="connection-url" label="MCP 서버 주소"><div className="inline"><code id="connection-url" className="wrap">{url}</code><CopyButton label="MCP 주소 복사" value={url} /></div></Field>
    {token && <>{showToken && <Field name="connection-token" label="읽기 전용 토큰"><div className="inline"><code id="connection-token" className="wrap">{token}</code><CopyButton label="토큰 복사" value={token} /></div></Field>}
      <div className="inline"><button type="button" disabled={busy} onClick={() => void verify()}>{busy ? "확인 중…" : "MCP 연결 확인"}</button>
        {check && <span role="status">{check}</span>}</div>
      <p className="connection-note">웹에서 이 토큰으로 정책을 조회합니다. 에이전트 설정 후에는 아래 첫 요청을 보내 실제 연결을 확인하세요.</p>
      {error && <div className="error" role="alert">{error}</div>}</>}
    <details className="connection-option" open><summary>Codex CLI</summary>
      <ol>
        <li>아래 등록 명령을 실행합니다. 이미 서버를 등록했다면 <code>codex mcp list</code>에서 <code>data_standards</code>를 확인하세요.
          <div className="connection-snippet"><pre>{command}</pre><CopyButton label="Codex 등록 명령 복사" value={command} /></div>
        </li>
        <li>Codex를 실행할 터미널에서 토큰을 환경변수에 입력합니다. 프롬프트가 나오면 토큰을 붙여넣습니다.
          <div className="grid connection-shells">
            <div><strong>PowerShell 7.2 이상</strong><pre>{'$env:STANDARDS_MCP_TOKEN = Read-Host "MCP token" -MaskInput'}</pre></div>
            <div><strong>Bash</strong><pre>{'read -rsp "MCP token: " STANDARDS_MCP_TOKEN\nexport STANDARDS_MCP_TOKEN'}</pre></div>
          </div>
        </li>
        <li>같은 터미널에서 <code>codex</code>를 실행하고 아래 <strong>첫 요청</strong>을 보냅니다.</li>
      </ol>
    </details>
    <details className="connection-option"><summary>Codex 설정 파일로 등록</summary>
      <p>사용자 <code>~/.codex/config.toml</code>에 아래 항목을 추가하거나 기존 <code>data_standards</code> 항목을 수정하세요. Codex가 시작될 때 <code>STANDARDS_MCP_TOKEN</code> 환경변수를 읽을 수 있어야 합니다.</p>
      <div className="connection-snippet"><pre>{config}</pre><CopyButton label="연결 설정 복사" value={config} /></div>
    </details>
    <details className="connection-option"><summary>다른 MCP 클라이언트</summary>
      <p>원격 MCP 서버 추가 화면에서 전송 방식은 <strong>Streamable HTTP</strong>를 선택하고 위 주소를 입력하세요. Bearer 토큰 입력란이나 인증 헤더 설정에 발급받은 토큰을 저장합니다.</p>
      <pre>Authorization: Bearer &lt;발급받은 토큰&gt;</pre>
    </details>
    <section className="connection-usage" aria-labelledby="mcp-first-request">
      <h3 id="mcp-first-request">첫 요청</h3>
      <p>아래 요청을 에이전트에 보내 정책 조회, 용어 해석, DDL 검증을 같은 리비전에서 실행해 보세요.</p>
      <blockquote>{accessPrompt}</blockquote><CopyButton label="첫 요청 복사" value={accessPrompt} />
    </section>
    <details className="connection-option"><summary>연결이 안 될 때</summary>
      <ul>
        <li>서버에 연결할 수 없으면 클라이언트에서 위 주소에 접근할 수 있는지 확인하세요. SSH 터널을 사용한다면 같은 호스트에서 터널을 실행한 상태로 연결하세요.</li>
        <li>HTTP 401이면 Bearer 토큰 설정과 만료·폐기 여부를 확인하세요. Codex CLI는 토큰을 입력한 터미널에서 다시 시작합니다.</li>
        <li><code>REVISION_MISMATCH</code>가 나오면 정책을 다시 조회하고 새 리비전으로 용어 조회와 검증을 반복하세요.</li>
      </ul>
    </details>
  </div>
}

function PublicMcpAccess() {
  const [mode, setMode] = useState<"apply" | "status" | "search">("apply")
  const [code, setCode] = useState("")
  const [status, setStatus] = useState<AccessStatus>()
  const [connection, setConnection] = useState<{ token: string; mcp_url: string; expires_at?: number | null; issued: boolean }>()
  const [search, setSearch] = useState(false)
  const [revision, setRevision] = useState(0)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.currentTarget))
    setError(""); setBusy(true)
    try {
      const result = await api<{ code: string }>("/mcp-access/requests", "POST", fields)
      setCode(result.code); setStatus({ status: "PENDING", expires_in_days: null, claim_until: null, expires_at: null }); setMode("status")
    } catch (err) { setError(String(err)) } finally { setBusy(false) }
  }

  async function refresh(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError(""); setStatus(undefined)
    try { setStatus(await api<AccessStatus>("/mcp-access/status", "POST", { code })) }
    catch (err) { setError(String(err)) } finally { setBusy(false) }
  }

  async function claim() {
    setBusy(true); setError("")
    try {
      const result = await api<{ token: string; mcp_url: string; expires_at: number | null }>("/mcp-access/claim", "POST", { code })
      setConnection({ ...result, issued: true }); setStatus(undefined); setCode("")
    } catch (err) { setError(String(err)) } finally { setBusy(false) }
  }

  async function openSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const token = String(new FormData(event.currentTarget).get("token") ?? "").trim()
    setBusy(true); setError("")
    try {
      const policy = await api<Envelope<unknown>>("/policy", "GET", undefined, token)
      setRevision(policy.dictionary_revision)
      setConnection({ token, mcp_url: new URL("/mcp", window.location.origin).href, issued: false })
      setSearch(true)
    } catch (err) { setError(String(err)) } finally { setBusy(false) }
  }

  return <main className={search ? "workspace" : "workspace public-access"}>
    <div className="head"><div><h1>데이터 표준사전 MCP</h1><p>AI 에이전트에서 명명규칙과 표준 용어·도메인을 조회하고 DDL을 검증하세요.</p></div>
      <a className="button" href="/">관리 화면 로그인</a></div>
    <McpAccessSteps current={search ? 3 : connection ? 2 : mode === "apply" ? 0 : mode === "status" ? 1 : 3} />
    {connection ? <>
      <section className="panel editor"><div className="section-head"><h2>에이전트 연결</h2>
        <button type="button" onClick={() => setSearch(value => !value)}>{search ? "통합검색 닫기" : "통합검색 열기"}</button></div>
        {connection.issued && <p>토큰은 이 화면에서 한 번만 표시됩니다. 복사해 보관하세요. {connection.expires_at
          ? <>만료일 <time dateTime={new Date(connection.expires_at * 1000).toISOString()}>{new Date(connection.expires_at * 1000).toLocaleString("ko-KR")}</time></>
          : "유효기간 없음"}</p>}
        <McpConnection url={connection.mcp_url} token={connection.token} showToken={connection.issued} />
      </section>
      {search && <div className="public-dictionary"><Dictionary screen="search" admin={false} revision={revision} onRevision={setRevision} token={connection.token} /></div>}
    </> : <section className="panel">
      <div className="tabs" aria-label="MCP 신청 메뉴">
        <button type="button" disabled={busy} aria-pressed={mode === "apply"} className={mode === "apply" ? "selected" : ""} onClick={() => { setMode("apply"); setError("") }}>사용 신청</button>
        <button type="button" disabled={busy} aria-pressed={mode === "status"} className={mode === "status" ? "selected" : ""} onClick={() => { setMode("status"); setError("") }}>신청 확인</button>
        <button type="button" disabled={busy} aria-pressed={mode === "search"} className={mode === "search" ? "selected" : ""} onClick={() => { setMode("search"); setError("") }}>통합검색</button>
      </div>
      <div className="editor access-form">
        {mode === "apply" ? <form onSubmit={submit}>
          <p className="access-form-help">사용할 팀과 목적을 알려 주세요. 신청이 접수되면 확인 코드를 복사하고 <strong>신청 확인</strong>에서 검토 결과를 조회할 수 있습니다.</p>
          <div className="grid"><Field name="mcp-applicant" label="신청자 또는 팀 이름"><input id="mcp-applicant" name="applicant" maxLength={100} required /></Field>
            <Field name="mcp-contact" label="연락 이메일"><input id="mcp-contact" type="email" name="contact" maxLength={254} required /></Field></div>
          <Field name="mcp-purpose" label="사용 목적"><textarea id="mcp-purpose" name="purpose" rows={3} maxLength={1000} required /></Field>
          <button className="primary" disabled={busy}>MCP 사용 신청</button>
        </form> : mode === "search" ? <form onSubmit={openSearch}>
          <p className="access-form-help">발급된 토큰으로 웹에서 표준용어, 단어, 도메인을 조회할 수 있습니다.</p>
          <Field name="mcp-search-token" label="발급받은 읽기 전용 토큰">
            <input id="mcp-search-token" name="token" type="password" autoComplete="off" maxLength={128} required />
          </Field>
          <button className="primary" disabled={busy}>토큰으로 통합검색 열기</button>
        </form> : <>
          <form onSubmit={refresh}>
            <p className="access-form-help">신청할 때 받은 확인 코드를 입력하세요. 승인 후 7일 안에 연결 토큰을 받을 수 있습니다.</p>
            <Field name="mcp-claim-code" label="신청 확인 코드"><div className="inline">
              <input id="mcp-claim-code" className="mono" value={code} autoComplete="off" maxLength={80} required disabled={busy}
                onChange={event => { setCode(event.target.value); setStatus(undefined) }} />
              {code && <CopyButton label="신청 확인 코드 복사" value={code} />}
            </div></Field>
            <button className="primary" disabled={busy}>신청 상태 확인</button>
          </form>
          {status && <div className="preview">
            <p role="status">{accessStates[status.status]}</p>
            {status.status === "PENDING" && <p>확인 코드를 보관하고 관리자 검토 후 이 화면에서 다시 확인하세요.</p>}
            {status.status === "APPROVED" && <><p>수령 기한 {new Date(status.claim_until! * 1000).toLocaleString("ko-KR")}</p>
              <p>토큰 유효기간 {status.expires_in_days === null ? "없음" : `${status.expires_in_days}일 · 수령 시점부터 계산`}</p>
              <button type="button" className="primary" disabled={busy} onClick={() => void claim()}>연결 토큰 받기</button></>}
            {status.status === "ACTIVE" && <button type="button" onClick={() => setMode("search")}>발급받은 토큰으로 통합검색</button>}
          </div>}
        </>}
        {error && <div className="error" role="alert">{error}</div>}
      </div>
    </section>}
  </main>
}

function McpAccessQueue() {
  const [pending, setPending] = useState(true)
  const [page, setPage] = useState(1)
  const [items, setItems] = useState<{ items: AccessRequest[]; next_page: number | null }>()
  const [durations, setDurations] = useState<Record<string, string>>({})
  const [error, setError] = useState("")
  const [loading, setLoading] = useState(true)
  const [reviewing, setReviewing] = useState<string>()
  const [change, setChange] = useState(0)
  useEffect(() => {
    let cancelled = false
    setLoading(true)
    api<{ items: AccessRequest[]; next_page: number | null }>(`/mcp-access/requests?pending=${pending}&page=${page}`).then(result => {
      if (!cancelled) setItems(result)
    }).catch(err => { if (!cancelled) setError(String(err)) }).finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [pending, page, change])

  async function review(id: string, action: "approve" | "reject" | "revoke") {
    setReviewing(id); setError("")
    try {
      const expiry = durations[id] ?? "30"
      await api(`/mcp-access/requests/${id}/review`, "POST", { action,
        ...(action === "approve" ? { expires_in_days: expiry === "never" ? null : Number(expiry) } : {}) })
      setChange(value => value + 1)
    } catch (err) { setError(String(err)) } finally { setReviewing(undefined) }
  }

  return <section className="panel editor"><div className="section-head"><h2>외부 MCP 신청 관리</h2>
    <label className="inline"><input type="checkbox" checked={pending} onChange={event => { setPending(event.target.checked); setPage(1); setError("") }} />검토 대기만 보기</label></div>
    <p>신청 목적을 확인한 뒤 토큰 유효기간을 선택하고 승인하세요. 신청자는 확인 코드로 결과를 조회하고 승인 후 7일 안에 토큰을 수령합니다.</p>
    {error && <div className="error" role="alert">{error}</div>}
    {loading ? <p role="status">신청을 불러오는 중…</p> : !items?.items.length ? <p>이 페이지에 신청이 없습니다.</p> :
      <div className="table-scroll"><table><thead><tr><th>신청자</th><th>요청 내용</th><th>처리</th></tr></thead>
        <tbody>{items.items.map(row => <tr key={row.id}>
          <td>{row.applicant}<br /><span className="muted">{row.contact}</span></td>
          <td className="wrap">{row.purpose}</td>
          <td><strong>{accessStates[row.status]}</strong>
            {row.status === "PENDING" && <div className="inline access-review-actions">
              <select aria-label={`${row.applicant} 토큰 유효기간`} value={durations[row.id] ?? "30"}
                onChange={event => setDurations(previous => ({ ...previous, [row.id]: event.target.value }))}>
                {[1, 7, 30, 365].map(days => <option key={days} value={days}>{days}일</option>)}<option value="never">유효기간 없음</option>
              </select>
              <button type="button" disabled={!!reviewing} onClick={() => void review(row.id, "approve")}>승인</button>
              <button type="button" disabled={!!reviewing} onClick={() => void review(row.id, "reject")}>반려</button>
            </div>}
            {["APPROVED", "ACTIVE"].includes(row.status) && <div className="access-review-actions">
              <button type="button" disabled={!!reviewing} onClick={() => void review(row.id, "revoke")}>접근 폐기</button></div>}
          </td>
        </tr>)}</tbody></table></div>}
    <div className="inline access-review-actions"><button type="button" disabled={loading || page === 1} onClick={() => setPage(value => value - 1)}>이전</button>
      <span>{page} 페이지</span><button type="button" disabled={loading || !items?.next_page} onClick={() => setPage(value => value + 1)}>다음</button></div>
  </section>
}

function AgentScreen({ user, revision, navigate }: { user: Session; revision: number; navigate: (screen: Screen) => void }) {
  const [tokens, setTokens] = useState<Token[]>([])
  const [guide, setGuide] = useState<string[]>([])
  const [raw, setRaw] = useState("")
  const [error, setError] = useState("")
  const [now, setNow] = useState(Date.now)
  async function refresh() { setTokens(await api<Token[]>("/tokens")) }
  useEffect(() => {
    Promise.all([refresh(), api<Envelope<{ guide: string[] }>>("/policy").then(response => setGuide(response.result.guide))]).catch(err => setError(String(err)))
    const timer = window.setInterval(() => setNow(Date.now()), 30_000)
    return () => window.clearInterval(timer)
  }, [])
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const duration = form.get("expires_in_days")
    setRaw(""); setError("")
    try {
      const response = await api<{ token: string }>("/tokens", "POST", {
        label: form.get("label"), expires_in_days: duration === "never" ? null : Number(duration),
      })
      setRaw(response.token); await refresh()
    } catch (err) { setError(String(err)) }
  }
  const claimUrl = new URL("/?connect=1", user.mcp_url).href
  return <><div className="head"><div><h1>에이전트 연결</h1><p>외부 MCP 신청을 받거나 내 읽기 전용 토큰으로 연결하세요.</p></div>
    <div className="inline"><button type="button" onClick={() => navigate("search")}>통합검색</button>
      {user.role === "ADMIN" && <button type="button" onClick={() => navigate("terms")}>표준용어 관리</button>}</div></div>
    <section className="panel editor"><h2>외부 에이전트 연결</h2>
      <p>외부 사용자에게 아래 신청 링크를 공유하세요.</p>
      <McpAccessSteps current={-1} />
      <div className="inline"><a className="button" href={claimUrl}>MCP 사용 신청 페이지</a><CopyButton label="신청 링크 복사" value={claimUrl} /></div>
    </section>
    {user.role === "ADMIN" && <McpAccessQueue />}
    <section className="panel editor"><h2>내 에이전트 연결</h2>
      <p>이 계정으로 사용할 토큰의 이름과 유효기간을 지정해 발급하세요. 토큰이 표시되면 복사하고 아래 클라이언트 설정을 따르세요.</p>
      <form className="inline form-row" onSubmit={create}>
        <Field name="token-label" label="토큰 이름"><input id="token-label" name="label" required /></Field>
        <Field name="token-expiry" label="유효기간"><select id="token-expiry" name="expires_in_days" defaultValue="1">
          {[1, 7, 30, 365].map(days => <option key={days} value={days}>{days}일</option>)}
          <option value="never">유효기간 없음</option>
        </select></Field>
        <button className="primary">토큰 발급</button>
      </form>
      <McpConnection key={raw ? "issued" : "waiting"} url={user.mcp_url} token={raw || undefined} />
      {!!tokens.length && <ul className="token-list">{tokens.map(token => {
        const expires = token.expires_at === null ? null : new Date(token.expires_at * 1000)
        const state = token.revoked ? "폐기됨" : expires && expires.getTime() <= now ? "만료됨" : "사용 중"
        return <li key={token.id}>{token.label} · {state} · {expires ? <time dateTime={expires.toISOString()}>{expires.toLocaleString("ko-KR")}</time> : "유효기간 없음"}
          {!token.revoked && <button type="button" onClick={() => { setRaw(""); api("/tokens/" + token.id, "DELETE").then(refresh).catch(err => setError(String(err))) }}>폐기</button>}
        </li>
      })}</ul>}
      {error && <div role="alert" className="error">{error}</div>}
      <details><summary>사전 사용 지침</summary><ol>{guide.map(step => <li key={step}>{step}</li>)}</ol><CopyButton label="사용 지침 복사" value={guide.join("\n")} /></details>
    </section><details className="panel editor"><summary>컬럼 정의 검증</summary><ToolScreen screen="validate" revision={revision} /></details></>
}

function SettingsScreen({ user: signedIn, onRevision }: { user: Session; onRevision: (n: number) => void }) {
  const admin = signedIn.role === "ADMIN"
  const [policy, setPolicy] = useState<Envelope<{ naming: string }>>()
  const [history, setHistory] = useState<Envelope<JsonObject[]>>()
  const [users, setUsers] = useState<Session[]>([])
  const [naming, setNaming] = useState("lower")
  const [reason, setReason] = useState("")
  const [related, setRelated] = useState("[]")
  const [staged, setStaged] = useState<Envelope<Preview>>()
  const [error, setError] = useState("")
  async function refresh() {
    const result = await api<Envelope<{ naming: string }>>("/policy")
    setPolicy(result); setNaming(result.result.naming); onRevision(result.dictionary_revision)
    if (admin) {
      const [audit, accounts] = await Promise.all([api<Envelope<JsonObject[]>>("/audit"), api<Session[]>("/users")])
      setHistory(audit); setUsers(accounts)
    }
  }
  useEffect(() => { refresh().catch(err => setError(String(err))) }, [admin])
  async function update(preview: boolean) {
    setError("")
    try {
      const response = await api<Envelope<Preview>>("/changes" + (preview ? "/preview" : ""), "POST",
        { naming: naming === policy?.result.naming ? undefined : naming, reason, changes: JSON.parse(related),
          ...(preview ? {} : { confirmation: staged?.result.confirmation, expected_revision: staged?.dictionary_revision }) })
      if (preview) setStaged(response)
      else { setStaged(undefined); await refresh() }
    } catch (err) { setError(String(err)) }
  }
  async function createUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    setError("")
    try { await api("/users", "POST", Object.fromEntries(new FormData(form))); form.reset(); await refresh() }
    catch (err) { setError(String(err)) }
  }
  async function changeRole(username: string, role: string) {
    setError("")
    try { await api("/users/" + encodeURIComponent(username), "PATCH", { role }); await refresh() }
    catch (err) { setError(String(err)) }
  }
  return <><div className="head"><div><h1>설정과 변경 이력</h1><p>명명규칙, 계정과 사전 변경 기록을 확인합니다.</p></div></div>
    {error && <div className="error" role="alert">{error}</div>}
    <section className="panel editor"><h2>명명규칙</h2><p>사전 revision {policy?.dictionary_revision ?? "—"} · {policy?.result.naming === "upper" ? "대문자 SNAKE_CASE" : "소문자 snake_case"}</p>
      {admin && <form onSubmit={event => { event.preventDefault(); void update(true) }}>
        <Field name="naming" label="물리명 스타일"><select id="naming" value={naming} onChange={event => { setNaming(event.target.value); setStaged(undefined) }}>
          <option value="lower">소문자 snake_case</option><option value="upper">대문자 SNAKE_CASE</option></select></Field>
        <Field name="batch" label="함께 반영할 단어·도메인·용어 변경 (JSON 배열)"><textarea id="batch" className="mono" value={related} onChange={e => { setRelated(e.target.value); setStaged(undefined) }} /></Field>
        <p className="muted">각 편집은 kind, id, record_version, data를 포함합니다. 정책 변경 시 영향받는 활성 용어의 물리명을 명시적으로 지정하세요.</p>
        <Field name="policy-reason" label="변경 사유"><input id="policy-reason" required value={reason} onChange={e => { setReason(e.target.value); setStaged(undefined) }} /></Field>
        <button className="primary">변경 미리보기</button>
        {staged && <div className="preview"><Json value={staged.result} /><button type="button" className="primary" onClick={() => void update(false)}>확인하고 반영</button></div>}
      </form>}
    </section>
    {admin && <><section className="panel editor"><h2>사용자와 권한</h2>
      <table><thead><tr><th>아이디</th><th>권한</th><th>변경</th></tr></thead><tbody>
        {users.map(user => <AccountRow key={user.username + user.role} user={user} save={changeRole} own={user.username === signedIn.username} />)}</tbody></table>
      <form className="inline form-row" onSubmit={createUser}>
        <Field name="new-user" label="아이디"><input id="new-user" name="username" required /></Field>
        <Field name="new-password" label="비밀번호"><input id="new-password" name="password" type="password" autoComplete="new-password" minLength={12} required /></Field>
        <Field name="new-role" label="권한"><select id="new-role" name="role"><option value="VIEWER">조회 사용자</option><option value="ADMIN">관리자</option></select></Field>
        <button className="primary">사용자 등록</button>
      </form></section>
      <section className="panel editor"><h2><History size={18} /> 변경 이력</h2>
        {!history?.result.length && <p className="muted">변경 이력이 없습니다.</p>}
        {history?.result.map(row => <details key={String(row.id)}><summary>Revision {String(row.revision)} · {String(row.reason)} · {String(row.actor)}</summary><Json value={row} /></details>)}
      </section></>}
  </>
}

function AccountRow({ user, save, own }: { user: Session; save: (username: string, role: string) => Promise<void>; own: boolean }) {
  const [role, setRole] = useState(user.role)
  return <tr><td>{user.username}</td><td><select disabled={own} aria-label={user.username + "의 권한"} value={role} onChange={event => setRole(event.target.value as Session["role"])}>
    <option value="ADMIN">관리자</option><option value="VIEWER">조회 사용자</option></select></td>
    <td><button disabled={role === user.role} onClick={() => void save(user.username, role)}>권한 저장</button></td></tr>
}

function App() {
  const [user, setUser] = useState<Session | null>()
  const [error, setError] = useState("")
  const [screen, setScreen] = useState<Screen>("search")
  const [dictionaryScreen, setDictionaryScreen] = useState<Screen>("search")
  const [revision, setRevision] = useState(0)
  function refresh() {
    setError("")
    api<Session>("/me").then(value => {
      setUser(value)
      return api<Envelope<unknown>>("/policy").then(policy => setRevision(policy.dictionary_revision))
    }).catch(err => { setUser(null); if (!String(err).includes("로그인이 필요")) setError(String(err)) })
  }
  useEffect(refresh, [])
  if (user === undefined) return <div className="empty" role="status">세션 확인 중…</div>
  if (user === null) return <>{error && <div className="error" role="alert">{error}</div>}<Login onLogin={refresh} /></>
  const admin = user.role === "ADMIN"
  const isDictionary = ["search", "words", "terms", "domains"].includes(screen)
  function navigate(next: Screen) { setScreen(next); if (["search", "words", "terms", "domains"].includes(next)) setDictionaryScreen(next) }
  return <div className="shell">
    <aside className="sidebar">
      <div className="brand"><span className="logo"><Database size={19} /></span><strong>데이터 표준사전</strong></div>
      <nav aria-label="주 메뉴">{navGroups.map(group =>
        <div className="nav-group" key={group.label} role="group" aria-label={group.label}>
          <p className="nav-label" aria-hidden="true">{group.label}</p>
          {group.entries.map(([key, label, Icon]) =>
            <button key={key} aria-current={screen === key ? "page" : undefined} onClick={() => navigate(key)}><Icon size={18} />{label}</button>)}
        </div>)}</nav>
      <div className="account"><span className="avatar" aria-hidden="true">{user.username.slice(0, 1).toUpperCase()}</span><div><strong>{user.username}</strong><small>{admin ? "관리자" : "조회 사용자"}</small></div>
        <button aria-label="로그아웃" title="로그아웃" onClick={() => api("/logout", "POST").then(() => setUser(null)).catch(err => setError(String(err)))}><LogOut size={16} /></button></div>
    </aside>
    <main><header className="topbar"><span className="breadcrumb"><Database size={16} /><ChevronRight size={13} />{nav.find(([key]) => key === screen)?.[1]}</span><Badge variant="neutral" label={`사전 리비전 ${revision}`} /></header>
      <div className="workspace">{error && <div role="alert" className="error">{error}</div>}
        <div hidden={!isDictionary}><Dictionary screen={dictionaryScreen} admin={admin} revision={revision} onRevision={setRevision} /></div>
        {screen === "resolve" && <><div className="head"><div><h1>용어 찾기</h1><p>등록 표준, 동의어와 조합 후보를 구분합니다.</p></div></div><ToolScreen screen="resolve" revision={revision} /></>}
        {screen === "csv" && <CsvScreen admin={admin} onRevision={setRevision} />}
        {screen === "agent" && <AgentScreen user={user} revision={revision} navigate={navigate} />}
        {screen === "settings" && <SettingsScreen user={user} onRevision={setRevision} />}
      </div>
    </main>
  </div>
}

createRoot(document.getElementById("root")!).render(<Theme theme={neutralTheme} mode="light">
  {new URLSearchParams(window.location.search).has("connect") ? <PublicMcpAccess /> : <App />}
</Theme>)
