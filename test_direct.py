import unittest
from unittest.mock import MagicMock,patch
import direct

class Direct(unittest.TestCase):
    def test_headers(self):
        im = MagicMock()
        im.select.return_value = ('OK',[])
        im.response.return_value = ('UIDVALIDITY',[b'321'])
        im.uid.side_effect = [('OK',[b'5']),('OK',[(b'1 (UID 5 BODY[HEADER] {55}',
            b'Date: Tue, 1 Dec 2026 09:00:00 +0900\r\nSubject: H-12345\r\nReferences: <m@example.org>\r\n\r\n')])]
        row, = direct.read_folder(im,b'INBOX','INBOUND','test@example.org','01-Nov-2026')
        im.select.assert_called_once_with(b'INBOX',readonly=True)
        self.assertIn('BODY.PEEK[HEADER.FIELDS', im.uid.call_args.args[-1])
        self.assertEqual(direct.kw.normalize(row)['references'],'<m@example.org>')
        self.assertEqual(len(row['Mail Key']),64)

    def test_sent(self):
        im = MagicMock()
        im.list.return_value = ('OK',[br'(\Sent) "/" "Sent Items"'])
        self.assertEqual(direct.sent_folder(im),b'"Sent Items"')
        im.list.return_value = ('OK',[])
        with self.assertRaises(ValueError):
            direct.sent_folder(im)

    @patch('direct.kw.notion')
    def test_check(self,n):
        n.side_effect=[{},dict(results=[],has_more=False)]
        self.assertEqual(direct.databases('1'*32,False),{})
        self.assertTrue(all(len(c.args)==1 for c in n.call_args_list))

    @patch('direct.kw.notion')
    def test_create(self,n):
        n.side_effect=[{},dict(results=[],has_more=False),{'data_sources':[{'id':'p'}]},{'data_sources':[{'id':'q'}]}]
        self.assertEqual(list(direct.databases('1'*32,True).values()),['p','q'])
        self.assertEqual(n.call_args.args[1]['initial_data_source']['properties']['Key'],{'title':{}})

    @patch('direct.kw.notion')
    def test_reuse(self,n):
        child=dict(type='child_database',id='db',child_database={'title':'KW Projects'})
        props={'Key':{'type':'title'},'Subject':{'type':'rich_text'},'LastMail':{'type':'rich_text'}}
        n.side_effect=[{},dict(results=[child],has_more=False),{'data_sources':[{'id':'p'}]},
                       {'properties':props},{'data_sources':[{'id':'q'}]}]
        self.assertEqual(direct.databases('1'*32,True)['KW Projects'],'p')
        self.assertEqual(sum(c.args[0]=='databases' for c in n.call_args_list),1)
