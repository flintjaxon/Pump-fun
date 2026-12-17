import base64
import json
import os
import subprocess
import sys
import time
import unittest
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch
import app


def quote(price=1, mint="demo", pool="demo"):
    return dict(mint=mint,pool=pool,name="TEST",dex="demo",price=price,liquidity=20000,
                volume=2000,buys=20,sells=5,change=5,source="test",time=app.timestamp())


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.e=app.Engine(False)

    def test_initial_and_settings(self):
        self.assertEqual(self.e.snapshot()["equity"],100)
        for risk in (3,4,5):
            self.e.control("settings",{"risk":risk})
            self.assertEqual(self.e.risk,risk)
        for risk in (0,6,4.5,True,"4"):
            with self.assertRaises(ValueError):self.e.control("settings",{"risk":risk})
        self.e.control("start",{})
        with self.assertRaises(ValueError):self.e.control("settings",{"risk":3})
        self.e.control("stop",{})
        self.assertFalse(self.e.running)

    def test_allocation_and_moon(self):
        self.e.apply([quote()])
        p=self.e.positions["demo"]
        original=p["qty"]
        self.assertAlmostEqual(self.e.cash,96)
        self.assertAlmostEqual(p["cost"],4)
        self.e.apply([quote(1.34)])
        p=self.e.positions["demo"]
        self.assertTrue(p["moon"])
        self.assertAlmostEqual(p["qty"],original*.2)
        self.assertAlmostEqual(p["cost"],.8)
        self.assertEqual(self.e.trades[0]["reason"],"Take profit: sell 80%")
        self.e.apply([quote(1.60)])
        self.e.apply([quote(1.19)])
        self.assertEqual(len(self.e.positions),0)
        self.assertEqual(self.e.trades[0]["reason"],"Moon bag trailing exit")
        self.assertAlmostEqual(self.e.cash-100,self.e.realized)

    def test_stop_loss_and_no_reentry(self):
        self.e.apply([quote()])
        self.e.apply([quote(.76)])
        self.assertFalse(self.e.positions)
        self.assertLess(self.e.realized,0)
        self.e.apply([quote(1)])
        self.assertFalse(self.e.positions)
        self.e.control("reset",{})
        self.assertEqual(self.e.cash,100)
        self.assertFalse(self.e.trades)

    def test_stale_and_failure(self):
        self.e.apply([quote()])
        self.e.apply([quote(mint="other",pool="other")], "provider failed")
        self.assertTrue(self.e.positions["demo"]["stale"])
        self.assertEqual(len(self.e.positions),1)
        self.e.apply([quote(),quote(mint="other",pool="other")])
        self.assertFalse(self.e.positions["demo"]["stale"])
        self.assertEqual(len(self.e.positions),2)

    def test_position_limit_and_duplicate(self):
        self.e.apply([quote(mint=str(i),pool=str(i)) for i in range(10)])
        self.assertEqual(len(self.e.positions),5)
        self.assertGreaterEqual(self.e.cash,75)
        self.e.reset()
        self.e.apply([quote(pool="a"),quote(pool="b")])
        self.assertEqual(len(self.e.positions),1)

    def test_screen_and_mode_isolation(self):
        r=quote()
        r["liquidity"]=100
        self.e.apply([r])
        self.assertFalse(self.e.positions)
        self.e.apply([quote()])
        with self.assertRaises(ValueError):self.e.control("settings",{"mode":"demo"})
        self.e.control("reset",{})
        self.e.control("settings",{"mode":"demo"})
        self.assertEqual(self.e.mode,"demo")

    def test_provider_parsing_and_partial_failure(self):
        mint="A"*32+"pump"
        pool="B"*32
        payload={"data":[{"attributes":{"address":pool,"name":"TEST / SOL","base_token_price_usd":"0.001",
                 "reserve_in_usd":"12000","volume_usd":{"m5":"2000"},"transactions":{"m5":{"buys":20,"sells":8}},
                 "price_change_percentage":{"m5":"6"}},"relationships":{"base_token":{"data":{"id":"solana_"+mint}},"dex":{"data":{"id":"pump-fun"}}}}]}
        parsed=app.parse_pools(payload)
        self.assertEqual(len(parsed),1)
        self.assertEqual(parsed[0]["mint"],mint)
        self.assertTrue(app.eligible(parsed[0]))
        with patch("app.fetch",side_effect=[payload,RuntimeError("offline")]):
            rows,error=app.Market().discover([])
        self.assertEqual(len(rows),1)
        self.assertIn("offline",error)


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            cls.port=sock.getsockname()[1]
        env={**os.environ,"PORT":str(cls.port),"RENDER":"true","DASHBOARD_USERNAME":"admin","DASHBOARD_PASSWORD":"test-only"}
        cls.proc=subprocess.Popen([sys.executable,"app.py"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        cls.base=f"http://127.0.0.1:{cls.port}"
        for _ in range(50):
            try:
                with urlopen(cls.base+"/healthz",timeout=1) as r:
                    if r.status==200:return
            except OSError:
                time.sleep(.1)
        cls.proc.terminate()
        raise RuntimeError("Server did not start")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=5)

    def request(self,path,body=None,auth=True,csrf=True):
        headers={}
        if auth:headers["Authorization"]="Basic "+base64.b64encode(b"admin:test-only").decode()
        if body is not None:
            headers["Content-Type"]="application/json"
            if csrf:headers["X-MemeHunter"]="paper"
        req=Request(self.base+path,headers=headers,data=None if body is None else json.dumps(body).encode())
        with urlopen(req,timeout=5) as r:
            data=r.read()
            return json.loads(data) if r.headers.get_content_type()=="application/json" else data.decode()

    def test_dashboard_start_stop_reset(self):
        self.assertEqual(self.request("/healthz",auth=False)["mode"],"paper-only")
        with self.assertRaises(HTTPError) as e:self.request("/", auth=False)
        self.assertEqual(e.exception.code,401)
        html=self.request("/")
        for id in ("start","stop","reset","export","mode","risk"):
            self.assertIn('id="'+id+'"',html)
        self.assertEqual(self.request("/api/state")["cash"],100)
        with self.assertRaises(HTTPError) as e:self.request("/api/start",{},csrf=False)
        self.assertEqual(e.exception.code,403)
        self.request("/api/settings",{"risk":5,"mode":"demo"})
        self.assertTrue(self.request("/api/start",{})["running"])
        for _ in range(30):
            s=self.request("/api/state")
            if s["trades"]:break
            time.sleep(.1)
        self.assertGreater(len(s["trades"]),0)
        self.assertTrue(all(t["name"].startswith("DEMO-") for t in s["trades"]))
        s=self.request("/api/stop",{})
        self.assertFalse(s["running"])
        self.assertEqual(len(self.request("/api/state")["trades"]),len(s["trades"]))
        self.assertEqual(self.request("/api/reset",{})["cash"],100)
        self.assertEqual(self.request("/api/state")["trades"],[])


if __name__=="__main__":unittest.main()
