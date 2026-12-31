import json
import ssl
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from urllib.request import Request, HTTPSHandler, ProxyHandler, build_opener
from urllib.error import HTTPError

from core import MODULES, Store, execute, import_csv, local_health, render_record
from assistant_engine import answer_question, safe_eval
from form_fill import fill_form
from web import start_server

urlopen = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT))).open


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'test.sqlite3')

    def tearDown(self):
        self.temp.cleanup()

    def test_linked_data_and_csv(self):
        parent = execute(self.store, 'data', {'title':'Parent','notes':'Useful data'})
        child = execute(self.store, 'data', {'title':'Child','notes':'More data','linked_id':parent['id']})
        self.assertEqual(child['linked_id'], parent['id'])
        self.assertEqual(len(import_csv(self.store,'title,notes,source\nExample,Details,Local\n')),1)
        with self.assertRaises(ValueError): execute(self.store,'data',{'title':'Invalid','notes':'x','linked_id':999})

    def test_math(self):
        self.assertEqual(execute(self.store,'calculate',{'title':'Sum','a':'2','b':'3','operation':'+'})['payload']['result'],5)
        self.assertEqual(execute(self.store,'compare',{'title':'Growth','a':'100','b':'125'})['payload']['change_percent'],25)
        self.assertIsNone(execute(self.store,'compare',{'title':'Zero','a':'0','b':'1'})['payload']['change_percent'])
        with self.assertRaises(ValueError):execute(self.store,'calculate',{'title':'Invalid','a':'1','b':'0','operation':'/'})

    def test_scenario_and_build(self):
        p=execute(self.store,'scenario',{'title':'Plan','units':100,'price':25,'cost':10,'fixed':100,'variation':20})['payload']
        self.assertEqual(p['cases'][1]['profit'],1400)
        self.assertEqual(p['break_even_units'],7)
        record=execute(self.store,'build',{'title':'Prototype','goal':'Demonstrate usage','materials':'Test kit'})
        self.assertEqual(len(record['payload']['steps']),8)

    def test_billing(self):
        r=execute(self.store,'billing',{'title':'Quote','type':'quote','business':'Dowe','customer':'Customer','items':'Labor | 2 | 45.50\nParts | 1 | 9.00','tax':'8.5','paid':'10'})
        self.assertEqual(r['payload']['total'],'108.50')
        self.assertEqual(r['payload']['balance_due'],'98.50')
        self.assertIn('QUOTE',render_record(r))

    def test_freeform_offline(self):
        cases = [('What is 15% of 240?', '36'), ('Compare 120 to 160', '33.33%'), ('3 hours at $45', '$135.00'), ('Analyze numbers: 10, 20, 30', 'Average: 20'), ('Calculate (10 + 5) * 2', '= 30')]
        for question, expected in cases:
            with self.subTest(question=question):
                r=execute(self.store,'assistant',{'question':question,'provider':'Auto'})
                self.assertIn(expected,r['payload']['answer'])
                self.assertEqual(r['payload']['engine'],'offline')
        self.assertEqual(len(self.store.list('assistant')),len(cases))
        with self.assertRaises(ValueError): safe_eval('__import__("os")')
        with self.assertRaises(ValueError): safe_eval('1 / 0')
        with self.assertRaises(ValueError): answer_question('Design a booking app', 'offline')

    def test_assistant_linked_record_and_model(self):
        linked=execute(self.store,'data',{'title':'Project','notes':'Booking system requirements'})
        r=execute(self.store,'assistant',{'question':'Show linked record','linked_id':linked['id']})
        self.assertIn('Booking system requirements',r['payload']['answer'])
        self.assertEqual(r['linked_id'],linked['id'])
        with patch('assistant_engine.request_json',side_effect=[{'models':[{'name':'qwen3:8b'}]},{'message':{'content':'A specific booking-system plan.'}}]) as mock:
            result=execute(self.store,'assistant',{'question':'How do I build a booking app?','linked_id':linked['id'],'provider':'Ollama'})
            self.assertEqual(result['payload']['model'],'qwen3:8b')
            self.assertIn('specific booking-system plan',render_record(result))
            self.assertIn('Booking system requirements',mock.call_args.args[1]['messages'][1]['content'])
        with patch('assistant_engine.request_json',side_effect=ValueError('Unavailable')):
            with self.assertRaisesRegex(ValueError,'Ollama is not responding'):
                answer_question('How do I build a booking app?')

    def test_offline_form_filling(self):
        draft=fill_form(self.store,{'question':'Compare 120 to 160','provider':'Auto'},MODULES)
        self.assertEqual(draft['kind'],'compare')
        self.assertEqual(draft['fields']['a'],'120')
        self.assertEqual(draft['fields']['b'],'160')
        self.assertEqual(self.store.list(),[])
        draft=fill_form(self.store,{'question':'title: Labor quote\ncustomer: Alex\nitems: Labor | 2 | 45','provider':'Offline','target':'Quotes & statements'},MODULES)
        self.assertEqual(draft['fields']['customer'],'Alex')
        self.assertEqual(draft['fields']['tax'],'')
        self.assertEqual(draft['fields']['paid'],'')
        self.assertIn('Tax rate (%)',draft['missing'])
        self.assertEqual(self.store.list(),[])

    def test_model_form_filling(self):
        response={'engine':'ollama','model':'dolphin3:8b','answer':json.dumps({'kind':'billing','fields':{'title':'Labor quote','customer':'Alex','type':'quote','items':'Labor | 2 | 45','tax':'8','paid':'0','unknown':'ignored'}})}
        with patch('form_fill.model_answer',return_value=response) as mock:
            draft=fill_form(self.store,{'question':'Quote Alex for two hours labor at $45 per hour, 8% tax and no payment','provider':'Ollama','target':'Auto'},MODULES)
            self.assertEqual(draft['kind'],'billing')
            self.assertNotIn('unknown',draft['fields'])
            self.assertEqual(draft['missing'],[])
            self.assertTrue(mock.call_args.kwargs['json_mode'])
            self.assertEqual(self.store.list(),[])
            self.assertEqual(execute(self.store,'billing',draft['fields'])['payload']['total'],'97.20')
        with patch('form_fill.model_answer',return_value={'engine':'ollama','answer':'not json'}):
            with self.assertRaises(ValueError):fill_form(self.store,{'question':'Quote for Alex','provider':'Ollama'},MODULES)

    def test_web_and_health(self):
        server=start_server(self.store,0)
        url=f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(url+'/') as r:self.assertIn(b'AI Tool',r.read())
            with urlopen(url+'/api/workspace') as r:workspace=json.load(r)
            payload=json.dumps({'kind':'data','fields':{'title':'Web record','notes':'Shared'}}).encode()
            req=Request(url+'/api/run',data=payload,headers={'Content-Type':'application/json','X-Workspace-Token':workspace['token']})
            with urlopen(req) as r:record=json.load(r)['result']
            self.assertEqual(self.store.get(record['id'])['title'],'Web record')
            assistant_body=json.dumps({'kind':'assistant','fields':{'question':'What is 10 percent of 200?','provider':'Auto'}}).encode()
            assistant_req=Request(url+'/api/run',data=assistant_body,headers={'Content-Type':'application/json','X-Workspace-Token':workspace['token']})
            with urlopen(assistant_req) as r:self.assertIn('20',json.load(r)['result']['payload']['answer'])
            fill_body=json.dumps({'fields':{'question':'Compare 100 to 120','provider':'Auto'}}).encode()
            fill_req=Request(url+'/api/fill',data=fill_body,headers={'Content-Type':'application/json','X-Workspace-Token':workspace['token']})
            with urlopen(fill_req) as r:self.assertEqual(json.load(r)['result']['fields']['b'],'120')
            with self.assertRaises(HTTPError) as exc:urlopen(Request(url+'/api/run',data=payload))
            self.assertEqual(exc.exception.code,403)
            exc.exception.close()
            result=execute(self.store,'health',{'title':'Local','url':url+'/'})
            self.assertEqual(result['payload']['status'],200)
            with self.assertRaises(ValueError):execute(self.store,'health',{'title':'Cooldown','url':url+'/'})
            with self.assertRaises(ValueError):local_health('https://example.com:443/')
        finally:
            server.shutdown();server.server_close()


if __name__=='__main__':unittest.main()
