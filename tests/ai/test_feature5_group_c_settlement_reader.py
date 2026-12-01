"""Offline DB-API protocol regressions, no hosted connection."""
from unittest import TestCase
from uuid import uuid4
from feature5_motion.private_settlement_reader import PrivateSettlementReader, SETTLED
from feature5_motion.wan22_motion_adapter import WanCompatibilityError

class DB:
    autocommit=False
    def __init__(self,rows):
        self.rows=list(rows); self.calls=[]; self.committed=False; self.rolled=False
    def cursor(self): return self
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,query,args): self.calls.append((query,args))
    def fetchone(self): return self.rows.pop(0) if self.rows else None
    def commit(self): self.committed=True
    def rollback(self): self.rolled=True
    def close(self): pass

class SettlementReaderTests(TestCase):
    def setUp(self):
        self.user,self.shop,self.job,self.attempt,self.asset,self.approval,self.campaign=[str(uuid4()) for _ in range(7)]
        self.row=(self.shop,self.job,self.attempt,self.asset,"a"*64,"SUCCEEDED","SETTLED","CHARGED",
                  self.approval,self.campaign,"b"*64)
    def read(self,db,rights=lambda *args:True,enabled=True):
        return PrivateSettlementReader(connection_factory=lambda:db,
            verify_locked_source_rights=rights,enabled=enabled)("fixture",self.user,self.shop,self.job)
    def test_exact_tenant_and_charged_private_read(self):
        db=DB([self.row])
        row=self.read(db)
        self.assertEqual(row["asset_id"],self.asset)
        self.assertTrue(row["rights_current"])
        self.assertEqual(db.calls,[(SETTLED,(self.user,self.shop,self.job))])
        self.assertTrue(db.committed)
    def test_revoked_foreign_ambiguous_or_unsettled_denied(self):
        for rows,rights in (([self.row],lambda *a:False),([self.row,self.row],lambda *a:True),
                ([(str(uuid4()),*self.row[1:])],lambda *a:True),
                ([(*self.row[:7],"RESERVED",*self.row[8:])],lambda *a:True)):
            db=DB(rows)
            with self.assertRaises(WanCompatibilityError): self.read(db,rights)
            self.assertTrue(db.rolled)
            self.assertFalse(db.committed)
    def test_disabled_or_missing_returns_no_link(self):
        db=DB([])
        with self.assertRaises(WanCompatibilityError): self.read(db,enabled=False)
        self.assertFalse(db.calls)
        self.assertIsNone(self.read(db))
