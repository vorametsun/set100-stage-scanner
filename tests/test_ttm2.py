import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from sec_ttm import attach_ttm

A="0000000001-26-000012"
B="0000000001-26-000001"
FY=dict(form="10-K",start="2025-01-01",end="2025-12-31",filed="2026-02-12",accn=B,val=100)
YTD=dict(form="10-Q",start="2026-01-01",end="2026-09-30",filed="2026-11-03",accn=A,val=95)
PRIOR=dict(YTD,start="2025-01-01",end="2025-09-30",val=55)
def get(series,anchor=YTD,fp='Q3',unit='USD'):
    row=dict(anchor,fiscalPeriod=fp,metrics={"operatingCashFlowYtd":dict(currency="USD",concept="us-gaap:NetCash")})
    attach_ttm(row, {"facts":{"us-gaap":{"NetCash":{"units":{unit:series}}}}})
    return row["ttm"].get("operatingCashFlow")
class TestTTM(unittest.TestCase):
    def test_year(self):
        self.assertEqual(get([FY],FY,'FY')['value'],100)
    def test_ytd_bridge(self):
        item=get([YTD,FY,PRIOR,dict(YTD,start='2026-07-01',val=40)])
        self.assertEqual((item['value'],item['start']),(140,'2025-10-01'))
        self.assertEqual([i['sign'] for i in item['components']],[1,1,-1])
    def test_fail_closed(self):
        for rows in [[YTD,PRIOR],[YTD,FY],[YTD,PRIOR,dict(FY,filed='2027-03-01')],[YTD,FY,dict(PRIOR,accn=B)],
                     [YTD,FY,dict(PRIOR,start='2025-01-02')],[YTD,FY,PRIOR,dict(PRIOR,val=34)]]:
            self.assertIsNone(get(rows))
        self.assertIsNone(get([YTD,FY,PRIOR],unit='EUR'))
    def test_quarters(self):
        parts=[dict(YTD,start=s,end=e,val=-4,accn=(A if i==3 else B)) for i,(s,e) in enumerate([
            ('2025-10-01','2025-12-31'),('2026-01-01','2026-03-31'),('2026-04-01','2026-06-30'),('2026-07-01','2026-09-30')])]
        self.assertEqual(get(parts)['value'],-16)
        parts[1]['end']='2026-03-30'
        self.assertIsNone(get(parts))
if __name__ == '__main__':unittest.main()
