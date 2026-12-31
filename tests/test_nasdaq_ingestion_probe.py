import unittest, json
from datetime import datetime, timezone
from unittest.mock import patch
from app import nasdaq_ingestion_probe as probe

SLOT=datetime(2026,12,30,20,45,tzinfo=timezone.utc)

class FakeApi:
    def __init__(self, omit=False):
        self.batches=[]
        self.omit=omit
    def bars(self, symbols, start, end, adjustment, **kwargs):
        self.batches.append(symbols)
        yield {s:[dict(t=SLOT.isoformat(),o=10,h=12,l=9,c=11,v=100)]
               for s in symbols if not (self.omit and s==symbols[0])}
    def metrics(self):
        return {"mock":True}

class Tests(unittest.TestCase):
    def test_complete(self):
        api=FakeApi()
        with patch.object(probe,'AlpacaData',return_value=api), patch.object(probe,'due',return_value=[[SLOT]]):
            self.assertEqual(probe.main(),0)
        self.assertEqual([len(b) for b in api.batches],[100,1])
    def test_missing(self):
        api=FakeApi(omit=True)
        with patch.object(probe,'AlpacaData',return_value=api), patch.object(probe,'due',return_value=[[SLOT]]):
            self.assertEqual(probe.main(),1)

if __name__=='__main__': unittest.main()
