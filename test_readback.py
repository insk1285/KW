import unittest
from unittest.mock import patch
import direct
import kw


def record(key, subject):
    return {'id':'stub','properties':{'Key':{'title':[{'plain_text':key}]},
        'Subject':{'rich_text':[{'plain_text':subject}]},'Notes':{'rich_text':[]}}}


@patch('kw.time.sleep',new=lambda seconds: None)
@patch('kw.notion')
class Readback(unittest.TestCase):
    def test_duplicate(self,api):
        api.side_effect=[{'results':[record('A','one')],'has_more':True,'next_cursor':'x'},
                         {'results':[record('A','two')],'has_more':False}]
        with self.assertRaises(ValueError):
            kw.verify('db',{},'projects')

    def test_existing(self,api):
        api.return_value={'results':[record('A','one')],'has_more':False}
        kw.sync('db',{'A':{'Subject':'one'}})
        self.assertEqual(api.call_count,1)
        kw.verify('db',{'A':{'Subject':'one'}},'projects')

    def test_mismatch(self,api):
        api.return_value={'results':[record('A','one')],'has_more':False}
        with self.assertRaises(ValueError):
            kw.verify('db',{'A':{'Subject':'two'}},'review')

    def test_missing(self,api):
        api.return_value={'results':[],'has_more':False}
        with self.assertRaises(ValueError):
            kw.verify('db',{'A':{'Subject':'one'}},'projects')

    def test_public_page(self,api):
        api.return_value={'public_url':'https://example.org'}
        with self.assertRaises(PermissionError):
            direct.databases('1'*32,True)
        self.assertEqual(api.call_count,1)
