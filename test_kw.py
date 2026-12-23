import unittest
from unittest.mock import patch
import kw

class TestKW(unittest.TestCase):
    def setUp(self):
        self.own='me@example.org'
        self.a={'Mail Key':'A','Direction':'INBOUND','Received At':kw.dt.datetime.now(kw.core.UTC).isoformat(),
                'From':'c@example.net','To':self.own,'Subject':'H-12345','Message ID':'<a@example.net>'}
        self.b=dict(self.a,**{'Mail Key':'B','Direction':'OUTBOUND','From':self.own,'To':'other@example.net','Subject':'Other'})
    def test_plan(self):
        p,q,_=kw.plan([self.a,self.a,self.b,{'Mail Key':'__QQ_FEISHU_SMOKE_V1__'}],self.own)
        self.assertEqual(list(p),['H-12345'])
        self.assertEqual(list(q),['A'])
    def test_missing_sent(self):
        with self.assertRaises(ValueError):
            kw.plan([self.a],self.own)
    def test_ambiguous(self):
        self.a['Subject']+=' AMEA1234567'
        self.assertFalse(kw.plan([self.a,self.b],self.own)[0])
    @patch('kw.notion')
    def test_write(self,api):
        api.return_value={'results':[{'id':'abc','properties':{'Key':{'title':[{'plain_text':'A'}]}}}],'has_more':False}
        kw.sync('db',{'A':{'Subject':'one'},'B':{'Subject':'two'}})
        self.assertEqual(api.call_args_list[1].args,('pages/abc',{'properties':{'Subject':{'rich_text':[{'text':{'content':'one'}}]}}},'PATCH'))
        self.assertEqual(api.call_args_list[2].args[0],'pages')
