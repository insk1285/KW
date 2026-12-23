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
        n.side_effect=[{},dict(results=[],has_more=False),{'data_sources':[{'id':'p'}]},{'data_sources':[{'id':'q'}]},{'data_sources':[{'id':'r'}]}]
        self.assertEqual(list(direct.databases('1'*32,True).values()),['p','q','r'])
        self.assertEqual(n.call_args_list[-2].args[1]['initial_data_source']['properties']['제목'],{'title':{}})

    @patch('direct.kw.notion')
    def test_reuse(self,n):
        child=dict(type='child_database',id='db',child_database={'title':'KW Projects'})
        props={'Key':{'type':'title'},'Subject':{'type':'rich_text'},'LastMail':{'type':'date'}}
        n.side_effect=[{},dict(results=[child],has_more=False),{'data_sources':[{'id':'p'}]},
                       {'properties':props},{'data_sources':[{'id':'q'}]},{'data_sources':[{'id':'r'}]}]
        self.assertEqual(direct.databases('1'*32,True)['KW Projects'],'p')
        self.assertEqual(sum(c.args[0]=='databases' for c in n.call_args_list),2)

class EnvironmentRouting(unittest.TestCase):
    def test_kw_default(self):
        self.assertEqual(direct.destination('kw',''),('KW',direct.KW_PAGE))

    def test_reserved(self):
        with self.assertRaises(ValueError):
            direct.destination('AB',str(direct.uuid.UUID(direct.KW_PAGE)))
        with self.assertRaises(ValueError):
            direct.destination('KW','1'*32)

    def test_no_fallback(self):
        with self.assertRaises(ValueError):
            direct.destination('AB','')
        with self.assertRaises(ValueError):
            direct.destination('../BAD','1'*32)

    @patch('direct.kw.notion')
    def test_separate_names(self,n):
        n.side_effect=[{},dict(results=[dict(type='child_database',id='other',
            child_database={'title':'KW Projects'})],has_more=False),
            {'data_sources':[{'id':'p'}]},{'data_sources':[{'id':'q'}]},{'data_sources':[{'id':'r'}]}]
        ids=direct.databases('1'*32,True,'AB')
        self.assertEqual(list(ids),['AB Projects','AB 미회신 메일','AB 진행 중 프로젝트'])
        self.assertEqual(n.call_args.args[1]['parent']['page_id'],str(direct.uuid.UUID('1'*32)))

    @patch.dict(direct.os.environ,{'MAIL_PROFILE':'AB','NOTION_PARENT_PAGE_ID':''})
    @patch('direct.collect')
    def test_stop_before_read(self,collect):
        with self.assertRaises(ValueError):
            direct.run(True)
        collect.assert_not_called()

@patch.dict(direct.os.environ,{'MAIL_PROFILE':'KW','NOTION_PARENT_PAGE_ID':''})
class IndependentChecks(unittest.TestCase):
    @patch('direct.kw.sync')
    @patch('direct.read_mail')
    @patch('direct.databases')
    def test_mail_abort_does_not_hide_notion(self,db,mail,sync):
        import io, contextlib
        mail.side_effect = direct.imaplib.IMAP4.abort('socket error: EOF private-data')
        output = io.StringIO()
        with contextlib.redirect_stdout(output), self.assertRaises(SystemExit):
            direct.run()
        db.assert_called_once_with(direct.KW_PAGE,False,'KW')
        self.assertIn('PASS NOTION',output.getvalue())
        self.assertIn('FAIL FEISHU IMAP_ABORT_EOF',output.getvalue())
        self.assertNotIn('private-data',output.getvalue())
        sync.assert_not_called()

    @patch('direct.read_mail')
    @patch('direct.databases')
    def test_notion_failure_does_not_block_mail(self,db,mail):
        db.side_effect = direct.HTTPError('url',404,'secret',None,None)
        with self.assertRaises(SystemExit):
            direct.run()
        mail.assert_called_once()
        self.assertEqual(direct.reason(db.side_effect),'HTTP_404')

    @patch('direct.read_mail')
    @patch('direct.databases')
    def test_apply_stops_before_write(self,db,mail):
        mail.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            direct.run(True)
        db.assert_called_once_with(direct.KW_PAGE,False,'KW')
