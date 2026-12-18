"""Synthetic local usage records. No AG installation or personal history required."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest

from token_audit import aggregate, audit, matched_time
from token_panel import period

ID = b"A"*36
CN = timezone(timedelta(hours=8))
MIDNIGHT = int(datetime(2026,12,13,tzinfo=CN).timestamp())
USAGE = (10, 7, 1, 20, 4, 3)


def number(n):
    return bytes([n]) if n < 128 else bytes([(n & 127) | 128]) + number(n >> 7)


def field(k, value):
    if isinstance(value, bytes):
        return number(k*8+2) + number(len(value)) + value
    return number(k*8) + number(value)


def step(seconds, ns=123, identity=ID, end=None):
    stamp = field(1, seconds) + field(2, ns)
    return field(1, stamp) + field(12, identity) + field(8, field(1, end or seconds+5))


def row(idx=1, trajectory="a", stamp=(MIDNIGHT,123), usage=USAGE):
    return ((trajectory,idx), ID, usage, stamp)


class TokenDailyTests(unittest.TestCase):
    def test_first_step_even_when_completion_crosses_midnight(self):
        a = matched_time(step(MIDNIGHT-1), ID, MIDNIGHT+5)
        b = matched_time(step(MIDNIGHT), ID, MIDNIGHT+5)
        data = aggregate([row(stamp=a), row(2,stamp=b)],
                         lambda sec: datetime.fromtimestamp(sec,CN).date().isoformat())
        self.assertEqual(list(data["daily"]), ["2026-12-12","2026-12-13"])
        self.assertEqual(data["daily"]["2026-12-13"]["output"],7)

    def test_reject_mismatches_future_and_bad_order(self):
        for raw in (step(MIDNIGHT,identity=b"B"*36), step(MIDNIGHT+999),
                    step(MIDNIGHT,ns=10**9), step(MIDNIGHT,end=MIDNIGHT-1), b""):
            self.assertIsNone(matched_time(raw,ID,MIDNIGHT))

    def test_duplicate_row_and_branch_copy(self):
        data = aggregate([row(),row(),row(2,"fork"),row(3,stamp=(MIDNIGHT,124))])
        self.assertEqual(data["unique"],2)
        self.assertEqual(data["repeated_id"],1)
        self.assertEqual(data["copied_events"],1)
        self.assertEqual(data["input"],20)
        self.assertEqual(data["output"],14)
        self.assertEqual(data["cache_read"],40)

    def test_ambiguous_branch_not_counted(self):
        alt = (33,*USAGE[1:])
        for rows in ([row(),row(2,"child",usage=alt)], [row(2,"child",usage=alt),row()]):
            data=aggregate(rows)
            self.assertEqual(data["ambiguous_events"],1)
            self.assertFalse(data["daily"])

    def test_undated_preserved_but_not_plotted(self):
        data = aggregate([row(stamp=None),None,row(2)])
        self.assertEqual(data["unusable"],1)
        self.assertEqual(data["undated"]["input"],10)
        self.assertEqual(sum(d["input"] for d in data["daily"].values()),10)
        self.assertEqual(data["unique"],2)

    def test_precise_stamp_preferred_for_same_row(self):
        self.assertEqual(aggregate([row(stamp=None),row()])["daily"],
                         aggregate([row(),row(stamp=None)])["daily"])

    def test_no_speculative_merge_of_second_resolution_only(self):
        data=aggregate([row(stamp=(MIDNIGHT,0)),row(2,"child",stamp=(MIDNIGHT,0))])
        self.assertEqual(data["unique"],2)

    def test_time_ranges_include_blank_days(self):
        data={"daily":{"2026-12-06":{}, "2026-12-12":{"count":4}}}
        week=period(data,7,date(2026,12,13))
        self.assertEqual(len(week),7)
        self.assertEqual(week[0],("2026-12-07",None))
        self.assertEqual(week[-1],("2026-12-13",None))
        self.assertEqual(len(period(data,0,None)),7)

    def test_sqlite_first_packed_index_and_broken_db(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"fixture.db"
            usage=field(2,17)+field(3,5)+field(10,5)
            raw=field(1,field(4,usage))+field(2,number(150)+number(151))+field(4,ID)
            db=sqlite3.connect(path)
            db.executescript("CREATE TABLE trajectory_meta(trajectory_id TEXT);"
                             "INSERT INTO trajectory_meta VALUES('fixture');"
                             "CREATE TABLE gen_metadata(idx INTEGER,data BLOB);"
                             "CREATE TABLE steps(idx INTEGER,metadata BLOB);")
            db.execute("INSERT INTO gen_metadata VALUES(1,?)",(raw,))
            db.execute("INSERT INTO steps VALUES(150,?)",(step(1750000000),))
            db.commit()
            db.close()
            before=path.read_bytes()
            (Path(folder)/"broken.db").write_bytes(b"invalid")
            result=audit(Path(folder))
            self.assertEqual(result["read"],1)
            self.assertEqual(result["failed"],1)
            self.assertEqual(result["input"],17)
            self.assertEqual(len(result["daily"]),1)
            self.assertEqual(before,path.read_bytes())
