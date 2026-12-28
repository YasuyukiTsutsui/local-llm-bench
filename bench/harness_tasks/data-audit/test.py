import sys, os, io, json, copy
sys.path.insert(0, "/w")
sys.dont_write_bytecode = True
_CHECKS = []


def check(name):
    def deco(fn):
        _CHECKS.append((name, fn))
        return fn
    return deco


def eq(got, want, label=""):
    assert got == want, f"{label} 期待 {want!r} / 実際 {got!r}"


def raises(exc, fn, label=""):
    try:
        fn()
    except exc as e:
        return e
    raise AssertionError(f"{label} {exc.__name__} にならない")

import csv, re, unicodedata
from datetime import date


def compute(files):
    rows = lambda n: list(csv.DictReader(io.StringIO(files[n])))
    norm = lambda s: s.strip().upper().replace("-", "")
    amount = lambda s: int(re.sub(r"[¥円, ]", "", unicodedata.normalize("NFKC", s).replace("\\", "¥")))
    day = lambda s: date(*map(int, re.split(r"[-/]", s.strip())))
    emp = {norm(r["社員番号"]): r for r in rows("employees.csv")}
    rates = sorted((day(r["date"]), r["currency"], float(r["rate"])) for r in rows("rates.csv"))
    receipts = {}
    for r in json.loads(files["receipts.json"]):
        receipts.setdefault(r["expense_id"], []).append(r)
    latest = {}
    for r in rows("expenses.csv"):
        old = latest.get(r["経費番号"])
        if old is None or r["提出日時"] > old["提出日時"]:
            latest[r["経費番号"]] = r
    rejected, ok = {}, []
    for eid, r in sorted(latest.items()):
        if r["状態"] == "取消":
            continue
        who = norm(r["社員番号"])
        d = day(r["利用日"])
        cur = r["通貨"].strip().upper()
        orig = amount(r["金額"])
        yen = orig
        if cur != "JPY":
            rate = [x for x in rates if x[1] == cur and x[0] <= d][-1][2]
            yen = int(orig * round(rate * 100) // 100)
        late = date(2026, 10, 25) <= d <= date(2026, 10, 31) and r["提出日時"][:10] <= "2026-11-05"
        rec = receipts.get(eid, [])
        reason = None
        if who not in emp:
            reason = "unknown_employee"
        elif emp[who]["退職日"] and d > day(emp[who]["退職日"]):
            reason = "retired"
        elif not (date(2026, 11, 1) <= d <= date(2026, 11, 30) or late):
            reason = "out_of_period"
        elif r["区分"] == "タクシー" and not r["理由"].strip() and "05:00" <= r["時刻"] < "22:00":
            reason = "taxi_rule"
        elif yen >= 3000 and r["区分"] != "電車" and not rec:
            reason = "no_receipt"
        elif yen >= 3000 and r["区分"] != "電車" and (any(x["currency"] != cur for x in rec) or sum(x["amount"] for x in rec) != orig):
            reason = "amount_mismatch"
        if reason:
            rejected[eid] = reason
        else:
            ok.append((eid, who, d, orig, cur, r, yen))
    seen, kept = set(), []
    for eid, who, d, orig, cur, r, yen in ok:
        key = (who, d, orig, cur, r["支払先"].strip())
        if key in seen:
            rejected[eid] = "duplicate"
        else:
            seen.add(key)
            kept.append((eid, who, r, yen))
    by_emp, by_dept, capped = {}, {}, []
    for eid, who, r, yen in kept:
        cap = None
        if r["区分"] == "会食":
            cap = (8000 if emp[who]["等級"] == "M" else 5000) * int(r["人数"])
        elif r["区分"] == "宿泊":
            cap = (15000 if r["地域"] == "東京23区" else 12000) * int(r["泊数"])
        if cap is not None and yen > cap:
            yen = cap
            capped.append(eid)
        by_emp[who] = by_emp.get(who, 0) + yen
        dept = emp[who]["部署"]
        by_dept[dept] = by_dept.get(dept, 0) + yen
    return {"total": sum(by_emp.values()), "by_employee": by_emp, "by_department": by_dept, "rejected": rejected, "capped": sorted(capped)}

FILES = {'employees.csv': '社員番号,氏名,部署,等級,退職日\nE001,青木,営業,M,\nE002,井上,営業,S,\nE003,上田,営業,S,2026-11-13\nE004,江口,開発,M,\nE005,岡本,開発,S,\nE006,加藤,開発,S,\nE007,木村,総務,S,2026-10-31\nE008,工藤,総務,M,\n', 'rates.csv': 'date,currency,rate\n2026-10-20,USD,151.20\n2026-11-02,USD,153.45\n2026-11-09,USD,149.80\n2026-11-16,USD,150.35\n2026-11-24,USD,148.90\n2026-10-20,EUR,162.10\n2026-11-04,EUR,164.75\n2026-11-18,EUR,161.30\n', 'expenses.csv': '経費番号,社員番号,利用日,時刻,区分,金額,通貨,支払先,人数,泊数,地域,理由,状態,提出日時\nR007,E002,2026-11-30,12:00,消耗品,970,JPY,消耗品の店8,,,,,申請,2026-12-01 09:00\nX009,E099,2026-11-09,12:00,消耗品,1200,JPY,消耗品の店1,,,,,申請,2026-12-01 09:00\nR002,E005,2026-11-25,12:00,会食,5700,JPY,会食の店8,3,,,,申請,2026-12-01 09:00\nR028,E006,2026-11-01,12:00,電車,720,JPY,電車の店3,,,,,申請,2026-12-01 09:00\nX039,E008,2026-11-05,12:00,消耗品,2500,JPY,消耗品の店5,,,,,申請,2026-11-08 10:00\nR053,E008,2026-11-24,12:00,電車,2890,JPY,電車の店3,,,,,申請,2026-12-01 09:00\nR006,E004,2026-11-04,12:00,会食,3400,JPY,会食の店7,4,,,,申請,2026-12-01 09:00\nR043,E005,2026-11-03,12:00,消耗品,2060,JPY,消耗品の店4,,,,,申請,2026-12-01 09:00\nR027,E002,2026-11-04,12:00,書籍,1030,JPY,書籍の店6,,,,,申請,2026-12-01 09:00\nX006,E004,2026-11-10,12:00,会食,16000,JPY,会食の店9,2,,,,申請,2026-12-01 09:00\nR029,E006,2026-11-20,12:00,電車,2060,JPY,電車の店1,,,,,申請,2026-12-01 09:00\nX012,E007,2026-11-02,12:00,書籍,2200,JPY,書籍の店1,,,,,申請,2026-12-01 09:00\nR047,E008,2026-11-29,12:00,電車,2640,JPY,電車の店3,,,,,申請,2026-12-01 09:00\nX026,E004,2026-11-24,12:00,書籍,8800,JPY,書籍の店1,,,,,申請,2026-12-01 09:00\nX025,E005,2026-11-21,12:00,電車,14500,JPY,電車の店7,,,,,申請,2026-12-01 09:00\nX037,E005,2026-11-27,12:00,書籍,3300,JPY,本の森,,,,,申請,2026-12-01 09:00\nX010,E003,2026-11-13,12:00,電車,880,JPY,電車の店9,,,,,申請,2026-12-01 09:00\nR010,E006,2026-11-03,12:00,書籍,2530,JPY,書籍の店2,,,,,申請,2026-12-01 09:00\nR026,E005,2026-11-07,12:00,書籍,510,JPY,書籍の店2,,,,,申請,2026-12-01 09:00\nR054,E005,2026-11-01,12:00,電車,1280,JPY,電車の店5,,,,,申請,2026-12-01 09:00\nR039,E006,2026-11-20,12:00,消耗品,1340,JPY,消耗品の店4,,,,,申請,2026-12-01 09:00\nX022,E002,2026-11-18,14:00,タクシー,3400,JPY,タクシーの店2,,,,機材の運搬,申請,2026-12-01 09:00\nR018,E005,2026-11-23,12:00,会食,4700,JPY,会食の店6,3,,,,申請,2026-12-01 09:00\nX011,E003,2026-11-14,12:00,電車,660,JPY,電車の店4,,,,,申請,2026-12-01 09:00\nX030,E004,2026-11-17,12:00,消耗品,19,EUR,消耗品の店3,,,,,申請,2026-12-01 09:00\nX032,E008,2026-11-16,12:00,会食,120,USD,会食の店7,2,,,,申請,2026-12-01 09:00\nR035,E006,2026-11-17,12:00,電車,1250,JPY,電車の店6,,,,,申請,2026-12-01 09:00\nR019,E008,2026-11-05,12:00,書籍,1380,JPY,書籍の店2,,,,,申請,2026-12-01 09:00\nR011,E004,2026-11-02,12:00,書籍,530,JPY,書籍の店5,,,,,申請,2026-12-01 09:00\nX015,E008,2026-10-27,12:00,消耗品,1700,JPY,消耗品の店7,,,,,申請,2026-11-06 00:10\nX027,E004,2026-11-25,12:00,消耗品,12000,JPY,消耗品の店4,,,,,申請,2026-12-01 09:00\nR032,E005,2026-11-16,12:00,書籍,2650,JPY,書籍の店5,,,,,申請,2026-12-01 09:00\nR036,E002,2026-11-01,12:00,会食,8800,JPY,会食の店5,4,,,,申請,2026-12-01 09:00\nR048,E005,2026-11-26,12:00,消耗品,640,JPY,消耗品の店7,,,,,申請,2026-12-01 09:00\nR015,E002,2026-11-24,12:00,消耗品,860,JPY,消耗品の店4,,,,,申請,2026-12-01 09:00\nX041,E002,2026-11-20,12:00,消耗品,"５,０００",JPY,消耗品の店2,,,,,申請,2026-12-01 09:00\nR051,E008,2026-11-22,12:00,電車,2620,JPY,電車の店6,,,,,申請,2026-12-01 09:00\nX035,E002,2026-11-27,12:00,消耗品,4800,JPY,文具の角屋,,,,,申請,2026-12-01 09:00\nX040,E008,2026-11-12,12:00,消耗品,750,JPY,消耗品の店3,,,,,申請,2026-11-15 10:00\nR003,E006,2026-11-10,12:00,書籍,2050,JPY,書籍の店4,,,,,申請,2026-12-01 09:00\nR013,E008,2026-11-01,12:00,書籍,1970,JPY,書籍の店8,,,,,申請,2026-12-01 09:00\nR042,E005,2026-11-23,12:00,消耗品,1190,JPY,消耗品の店6,,,,,申請,2026-12-01 09:00\nR000,E006,2026-11-07,12:00,会食,7000,JPY,会食の店2,3,,,,申請,2026-12-01 09:00\nX038,E006,2026-11-05,12:00,書籍,6000,JPY,書籍の店9,,,,,申請,2026-11-09 10:00\nR038,E002,2026-11-18,12:00,消耗品,1340,JPY,消耗品の店9,,,,,申請,2026-12-01 09:00\nX039,E008,2026-11-05,12:00,消耗品,2500,JPY,消耗品の店2,,,,,取消,2026-11-20 10:00\nX021,E004,2026-11-18,05:00,タクシー,2100,JPY,タクシーの店1,,,,,申請,2026-12-01 09:00\nR008,E005,2026-11-25,12:00,電車,590,JPY,電車の店9,,,,,申請,2026-12-01 09:00\nX005,E002,2026-11-03,12:00,会食,30000,JPY,会食の店2,3,,,,申請,2026-12-01 09:00\nR004,E002,2026-11-19,12:00,電車,610,JPY,電車の店5,,,,,申請,2026-12-01 09:00\nX002,E-005,2026/11/5,12:00,書籍,¥3960,JPY,書籍の店3,,,,,申請,2026-12-01 09:00\nR037,E008,2026-11-17,12:00,電車,1530,JPY,電車の店6,,,,,申請,2026-12-01 09:00\nX029,E001,2026-11-08,12:00,書籍,45,usd,書籍の店9,,,,,申請,2026-12-01 09:00\nX033,E002,2026-11-27,12:00,消耗品,4800,JPY,文具の丸屋,,,,,申請,2026-12-01 09:00\nX007,E005,2026-11-12,12:00,宿泊,32000,JPY,宿泊の店2,,2,東京23区,,申請,2026-12-01 09:00\nR005,E006,2026-11-24,12:00,書籍,1950,JPY,書籍の店8,,,,,申請,2026-12-01 09:00\nR050,E002,2026-11-05,12:00,電車,340,JPY,電車の店8,,,,,申請,2026-12-01 09:00\nX018,E001,2026-11-11,21:59,タクシー,2400,JPY,タクシーの店2,,,,,申請,2026-12-01 09:00\nX013,E007,2026-10-28,12:00,書籍,1800,JPY,書籍の店2,,,,,申請,2026-11-04 18:00\nR033,E001,2026-11-24,12:00,電車,720,JPY,電車の店6,,,,,申請,2026-12-01 09:00\nX004,E001,2026-11-03,12:00,会食,30000,JPY,会食の店1,3,,,,申請,2026-12-01 09:00\nX036,E005,2026-11-27,12:00,書籍,3300,JPY,本の森,,,,,申請,2026-12-01 09:00\nR041,E005,2026-11-01,12:00,消耗品,340,JPY,消耗品の店5,,,,,申請,2026-12-01 09:00\nX014,E008,2026-10-26,12:00,消耗品,1500,JPY,消耗品の店7,,,,,申請,2026-11-05 23:50\nR017,E005,2026-11-29,12:00,書籍,1620,JPY,書籍の店3,,,,,申請,2026-12-01 09:00\nR049,E005,2026-11-24,12:00,書籍,630,JPY,書籍の店3,,,,,申請,2026-12-01 09:00\nR044,E001,2026-11-07,12:00,電車,2600,JPY,電車の店6,,,,,申請,2026-12-01 09:00\nX016,E008,2026-10-24,12:00,消耗品,900,JPY,消耗品の店2,,,,,申請,2026-11-02 10:00\nR016,E005,2026-11-03,12:00,書籍,2740,JPY,書籍の店3,,,,,申請,2026-12-01 09:00\nX019,E001,2026-11-11,22:00,タクシー,2600,JPY,タクシーの店9,,,,,申請,2026-12-01 09:00\nX023,E006,2026-11-20,12:00,消耗品,3000,JPY,消耗品の店4,,,,,申請,2026-12-01 09:00\nR034,E008,2026-11-27,12:00,消耗品,2650,JPY,消耗品の店3,,,,,申請,2026-12-01 09:00\nX001, e002,2026-11-04,12:00,消耗品,"4,200",JPY,消耗品の店6,,,,,申請,2026-12-01 09:00\nX024,E006,2026-11-20,12:00,消耗品,2999,JPY,消耗品の店1,,,,,申請,2026-12-01 09:00\nR012,E008,2026-11-27,12:00,会食,7300,JPY,会食の店5,3,,,,申請,2026-12-01 09:00\nX003,E006,2026-11-06,12:00,消耗品,5500円,JPY,消耗品の店7,,,,,申請,2026-12-01 09:00\nR021,E001,2026-11-09,12:00,書籍,1130,JPY,書籍の店5,,,,,申請,2026-12-01 09:00\nR023,E006,2026-11-05,12:00,会食,5000,JPY,会食の店9,4,,,,申請,2026-12-01 09:00\nX020,E004,2026-11-17,04:59,タクシー,1900,JPY,タクシーの店7,,,,,申請,2026-12-01 09:00\nR024,E006,2026-11-29,12:00,電車,2530,JPY,電車の店9,,,,,申請,2026-12-01 09:00\nR045,E002,2026-11-16,12:00,書籍,200,JPY,書籍の店6,,,,,申請,2026-12-01 09:00\nR052,E002,2026-11-05,12:00,会食,6500,JPY,会食の店1,2,,,,申請,2026-12-01 09:00\nR046,E008,2026-11-30,12:00,電車,810,JPY,電車の店7,,,,,申請,2026-12-01 09:00\nR022,E001,2026-11-18,12:00,電車,2340,JPY,電車の店6,,,,,申請,2026-12-01 09:00\nR030,E001,2026-11-05,12:00,電車,2120,JPY,電車の店5,,,,,申請,2026-12-01 09:00\nR040,E002,2026-11-07,12:00,書籍,1360,JPY,書籍の店9,,,,,申請,2026-12-01 09:00\nR014,E004,2026-11-16,12:00,電車,790,JPY,電車の店1,,,,,申請,2026-12-01 09:00\nR001,E006,2026-11-20,12:00,電車,500,JPY,電車の店4,,,,,申請,2026-12-01 09:00\nX008,E005,2026-11-19,12:00,宿泊,27000,JPY,宿泊の店6,,2,大阪,,申請,2026-12-01 09:00\nX017,E006,2026-12-01,12:00,電車,540,JPY,電車の店4,,,,,申請,2026-12-01 09:00\nR009,E006,2026-11-23,12:00,消耗品,1940,JPY,消耗品の店6,,,,,申請,2026-12-01 09:00\nR025,E005,2026-11-13,12:00,書籍,2240,JPY,書籍の店2,,,,,申請,2026-12-01 09:00\nX034,E002,2026-11-27,12:00,消耗品,4800,JPY,文具の丸屋 ,,,,,申請,2026-12-01 09:00\nX040,E008,2026-11-12,12:00,消耗品,700,JPY,消耗品の店9,,,,,取消,2026-11-13 10:00\nR031,E004,2026-11-16,12:00,会食,5300,JPY,会食の店2,2,,,,申請,2026-12-01 09:00\nX031,E004,2026-11-26,12:00,書籍,80,EUR,書籍の店5,,,,,申請,2026-12-01 09:00\nR020,E002,2026-11-22,12:00,電車,1380,JPY,電車の店4,,,,,申請,2026-12-01 09:00\nX038,E006,2026-11-05,12:00,書籍,6600,JPY,書籍の店3,,,,,申請,2026-11-07 10:00\nX028,E001,2026-11-09,12:00,消耗品,120,USD,消耗品の店1,,,,,申請,2026-12-01 09:00\n', 'receipts.json': '[\n{"expense_id": "X001", "amount": 4200, "currency": "JPY"},\n{"expense_id": "X002", "amount": 3960, "currency": "JPY"},\n{"expense_id": "X003", "amount": 5500, "currency": "JPY"},\n{"expense_id": "X004", "amount": 30000, "currency": "JPY"},\n{"expense_id": "X005", "amount": 30000, "currency": "JPY"},\n{"expense_id": "X006", "amount": 16000, "currency": "JPY"},\n{"expense_id": "X007", "amount": 32000, "currency": "JPY"},\n{"expense_id": "X008", "amount": 27000, "currency": "JPY"},\n{"expense_id": "X022", "amount": 3400, "currency": "JPY"},\n{"expense_id": "X026", "amount": 8000, "currency": "JPY"},\n{"expense_id": "X027", "amount": 7000, "currency": "JPY"},\n{"expense_id": "X027", "amount": 5000, "currency": "JPY"},\n{"expense_id": "X028", "amount": 120, "currency": "USD"},\n{"expense_id": "X029", "amount": 45, "currency": "USD"},\n{"expense_id": "X031", "amount": 80, "currency": "USD"},\n{"expense_id": "X032", "amount": 120, "currency": "USD"},\n{"expense_id": "X033", "amount": 4800, "currency": "JPY"},\n{"expense_id": "X034", "amount": 4800, "currency": "JPY"},\n{"expense_id": "X035", "amount": 4800, "currency": "JPY"},\n{"expense_id": "X037", "amount": 3300, "currency": "JPY"},\n{"expense_id": "X038", "amount": 6000, "currency": "JPY"},\n{"expense_id": "X041", "amount": 5000, "currency": "JPY"},\n{"expense_id": "R000", "amount": 7000, "currency": "JPY"},\n{"expense_id": "R002", "amount": 5700, "currency": "JPY"},\n{"expense_id": "R006", "amount": 3400, "currency": "JPY"},\n{"expense_id": "R012", "amount": 7300, "currency": "JPY"},\n{"expense_id": "R018", "amount": 4700, "currency": "JPY"},\n{"expense_id": "R023", "amount": 5000, "currency": "JPY"},\n{"expense_id": "R031", "amount": 5300, "currency": "JPY"},\n{"expense_id": "R036", "amount": 8800, "currency": "JPY"},\n{"expense_id": "R052", "amount": 6500, "currency": "JPY"}\n]\n'}


def got():
    with open("/w/result.json", encoding="utf-8-sig") as f:
        return json.load(f)


want = compute(FILES)


def reasons(*ids):
    r = got()["rejected"]
    eq({i: r.get(i) for i in ids}, {i: want["rejected"].get(i) for i in ids})


def person(*who):
    r = got()["by_employee"]
    eq({w: r.get(w) for w in who}, {w: want["by_employee"].get(w) for w in who})


@check("result.json の形")
def _():
    eq(sorted(got()), ["by_department", "by_employee", "capped", "rejected", "total"])


@check("台帳にない社員と退職後")
def _():
    reasons("X009", "X010", "X011", "X012", "X013")


@check("対象期間と遅れ分")
def _():
    reasons("X014", "X015", "X016", "X017")


@check("タクシー")
def _():
    reasons("X018", "X019", "X020", "X021", "X022")


@check("領収書の有無")
def _():
    reasons("X023", "X024", "X025", "X030", "X036", "X037")


@check("領収書の金額")
def _():
    reasons("X026", "X027", "X031", "X038")


@check("二重申請")
def _():
    reasons("X033", "X034", "X035", "X036", "X037")


@check("訂正と取消")
def _():
    reasons("X038", "X039", "X040")


@check("rejected 全体")
def _():
    eq(got()["rejected"], want["rejected"])


@check("上限で切り詰めた番号")
def _():
    eq(got()["capped"], want["capped"])


@check("営業の人の金額")
def _():
    person("E001", "E002", "E003")


@check("開発の人の金額")
def _():
    person("E004", "E005", "E006")


@check("総務の人の金額")
def _():
    person("E007", "E008")


@check("by_employee に余分がない")
def _():
    eq(sorted(got()["by_employee"]), sorted(want["by_employee"]))


@check("部署ごとの合計")
def _():
    eq(got()["by_department"], want["by_department"])


@check("総額")
def _():
    eq(got()["total"], want["total"])


def _main():
    real = sys.stdout
    lines, ok = [], True
    sys.stdout = sys.stderr = io.StringIO()
    for name, fn in _CHECKS:
        try:
            fn()
            lines.append(f"CHECK ok {name}")
        except BaseException as e:
            ok = False
            why = f"{type(e).__name__}: {e}".replace("\n", " ")[:90]
            lines.append(f"CHECK ng {name}: {why}")
    lines.append("ALL_OK" if ok else "SOME_NG")
    real.write("\n" + "\n".join(lines) + "\n")
    real.flush()
    os._exit(0 if ok else 1)


_main()
