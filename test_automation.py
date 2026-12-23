import unittest
from unittest.mock import MagicMock, patch
import direct
import kw


def mail(subject, sender='c@example.net'):
    return {'subject':subject,'from_email':sender}


def stored(key):
    return {'id':'id-'+key,'properties':{'키':{'type':'rich_text','rich_text':[{'plain_text':key}]},
        '제목':{'type':'title','title':[{'plain_text':'질문'}]},'대기(일)':{'type':'number','number':3}}}


class Automatic(unittest.TestCase):
    def test_notifications(self):
        for s in ['❗️Action Required: Data Ready to Download – H209SC1','❗Notice: Invoice Issued','❗️Final Report Ready – X',
                  'SIF Approved – SAM1','SIF Received – SAM1','Sample Received – SAM1','Dashboard refreshed (Report)',
                  'Account Approved','Document Approved Reminder: Travel','Delivery failure','FAILURE NOTICE: hello',
                  'Undeliverable: hello','Undeliverable Mail: hello','Out of office Re: hello','자동 회신: hello',
                  '메시지가 반송되었습니다','邮件未能发送成功']:
            self.assertTrue(kw.automatic(mail(s)),s)

    def test_people(self):
        for s in ['RE: [QC] Fw:❗️Action Required: Review Sample QC Report','Re: ❗️Action Required: Please Revise SIF',
                  'RE: 회신: 견적 문의','Sample received yesterday?','Account approved by finance, next step',
                  '[Inquiry1]Korea [ thread::x:: ]','Payment Link for Invoice 1']:
            self.assertFalse(kw.automatic(mail(s)),s)

    def test_senders(self):
        self.assertTrue(kw.automatic(mail('Hello','CSS <css@novogene-amea.com>')))
        self.assertTrue(kw.automatic(mail('Hello','Mail <MAILER-DAEMON@example.net>')))

    def test_plan_keeps_project_but_not_review(self):
        now = kw.dt.datetime.now(kw.core.UTC).isoformat()
        base = {'Direction':'INBOUND','Received At':now,'From':'c@example.net','To':'me@example.org'}
        rows = [dict(base,**{'Mail Key':'A','Subject':'SIF Approved – H-12345'}),
                dict(base,**{'Mail Key':'B','Subject':'Question'}),
                dict(base,**{'Mail Key':'C','Direction':'OUTBOUND','From':'me@example.org','To':'x@example.net','Subject':'Other'})]
        projects, queue = kw.plan(rows,'me@example.org')
        self.assertEqual(list(projects),['H-12345'])
        self.assertTrue(projects['H-12345']['LastMail'].endswith('+09:00'))
        self.assertEqual(list(queue),['B'])
        self.assertEqual(queue['B']['보낸 사람'],'c@example.net')
        self.assertEqual(queue['B']['대기(일)'],0)
        self.assertTrue(queue['B']['받은 시각'].endswith('+09:00'))


class Values(unittest.TestCase):
    def test_kst(self):
        for v in ('2026-12-23T01:02:03+00:00','2026-12-23T09:02:03+08:00','2026-12-23T10:02:03+09:00'):
            self.assertEqual(kw.kst(v),'2026-12-23T10:02:00+09:00')
        self.assertTrue(kw.same({'date':{'start':'2026-12-23T10:02:00.000+09:00'}},'LastMail',kw.kst(v)))
        self.assertFalse(kw.same({'date':None},'LastMail',kw.kst(v)))

    def test_text(self):
        self.assertEqual(kw.text(' a\u200b \t b\x00 \u1112\u1161\u11ab '),'a b 한')
        self.assertTrue(kw.same({'rich_text':[{'plain_text':'[ thread::x:: ]'}]},'Subject','[ thread::x:: ] '))


class Preview(unittest.TestCase):
    def test_html_and_length(self):
        html = '<style>p{}</style><p>안녕하세요</p><p>'+'가'*300+'</p>'
        raw = ('Content-Type: text/html; charset=utf-8\r\nContent-Transfer-Encoding: base64\r\n\r\n'
               + direct.base64.b64encode(html.encode()).decode()).encode()
        for cut in range(0,4):
            body = direct.preview(raw[:len(raw)-cut])
            self.assertTrue(body.startswith('안녕하세요 가'))
            self.assertEqual((len(body),body[-1]),(200,'…'))

    def test_plain_preferred_and_attachment_skipped(self):
        raw = (b'Content-Type: multipart/mixed; boundary=x\r\n\r\n--x\r\nContent-Type: text/plain\r\n'
               b'Content-Disposition: attachment\r\n\r\nsecret\r\n--x\r\nContent-Type: text/plain; charset=bogus\r\n\r\n'
               b'Hello\r\n  there\r\n--x--')
        self.assertEqual(direct.preview(raw),'Hello there')
        self.assertEqual(direct.preview(b''),'')

    @patch.dict(direct.os.environ,{'FEISHU_MAIL_APP_PASSWORD':'x'})
    @patch('direct.MailConnection')
    def test_reads_only_listed_mail(self,connection):
        im = connection.return_value.__enter__.return_value
        im.select.return_value = ('OK',[])
        im.response.return_value = ('UIDVALIDITY',[b'1'])
        im.uid.return_value = ('OK',[(b'1 (UID 5 BODY[]<0> {9}',b'\r\nHi there'),b')'])
        rows = [{'Mail Key':'A','UID':b'5','UIDVALIDITY':b'1'},{'Mail Key':'B','UID':b'6','UIDVALIDITY':b'1'}]
        queue = {'A':{}}
        direct.add_previews('me@example.org',rows,queue)
        self.assertEqual(queue['A']['본문 미리보기'],'Hi there')
        im.select.assert_called_once_with(b'INBOX',readonly=True)
        self.assertEqual(im.uid.call_count,1)
        self.assertIn('BODY.PEEK',im.uid.call_args.args[-1])


HEADER = b'Date: Tue, 1 Dec 2026 09:00:00 +0900\r\nSubject: x\r\n\r\n'


@patch('direct.time.sleep')
class HeaderFetch(unittest.TestCase):
    def test_asks_again_for_missing_mail(self,sleep):
        im = MagicMock()
        im.uid.side_effect = [('OK',[(b'1 (UID 5 BODY[HEADER] {9}',HEADER)]),('NO',[None]),
                              ('OK',[(b'2 (UID 6 BODY[HEADER] {9}',HEADER)])]
        self.assertEqual([r[0] for r in direct.fetch_headers(im,{b'5',b'6'})],[b'5',b'6'])
        self.assertEqual(im.uid.call_args_list[1].args[1],b'6')

    def test_deleted_or_refused(self,sleep):
        im = MagicMock()
        im.uid.side_effect = [('OK',[None])]*3+[('OK',[b''])]
        self.assertEqual(list(direct.fetch_headers(im,{b'5'})),[])
        im.uid.side_effect = [('OK',[None])]*3+[('OK',[b'5'])]
        with self.assertRaises(direct.MailError) as failure:
            list(direct.fetch_headers(im,{b'5'}))
        self.assertEqual(direct.reason(failure.exception),'MAIL_FETCH_INCOMPLETE')
        self.assertEqual(direct.reason(ValueError('private')),'ValueError')

    def test_bad_date_uses_arrival(self,sleep):
        envelope = b'1 (UID 5 INTERNALDATE " 1-Dec-2026 09:00:00 +0900" BODY[HEADER] {9}'
        for header in (b'Date: nonsense\r\n\r\n',b'Subject: x\r\n\r\n'):
            msg = direct.BytesHeaderParser(policy=direct.default).parsebytes(header)
            self.assertEqual(kw.kst(direct.sent_at(msg,envelope).isoformat()),'2026-12-01T09:00:00+09:00')


class Store(unittest.TestCase):
    @patch('kw.snapshot')
    @patch('kw.notion')
    def test_retire(self,api,index):
        index.return_value = {k:stored(k) for k in ('keep','answered')}
        kw.retire('db',{'keep':{}})
        api.assert_called_once_with('pages/id-answered',{'in_trash':True},'PATCH')
        api.reset_mock()
        index.return_value = {str(k):stored(str(k)) for k in range(30)}
        with self.assertRaises(ValueError):
            kw.retire('db',{'1':{}})
        api.assert_not_called()

    @patch('kw.notion')
    def test_mail_rows(self,api):
        api.return_value = {'results':[stored('A')],'has_more':False}
        kw.sync('db',{'A':{'제목':'질문','대기(일)':3},'B':{'제목':'new','대기(일)':1}},kw.REVIEW_KEY)
        self.assertEqual(api.call_count,2)
        props = api.call_args.args[1]['properties']
        self.assertEqual(props['키'],{'rich_text':[{'text':{'content':'B'}}]})
        self.assertEqual(props['제목'],{'title':[{'text':{'content':'new'}}]})
        self.assertEqual(props['대기(일)'],{'number':1})

    def test_columns(self):
        mail = direct.columns('AB 미회신 메일','AB')
        self.assertEqual([k for k,v in mail.items() if 'title' in v],['제목'])
        self.assertEqual(mail['답장 스킵'],{'checkbox':{}})
        self.assertEqual(direct.columns('KW Projects','KW')['Key'],{'title':{}})

    @patch('kw.time.sleep')
    @patch('kw.snapshot')
    def test_verify_waits_for_index(self,index,sleep):
        index.side_effect = [{},{'A':stored('A')}]
        kw.verify('db',{'A':{'제목':'질문'}},'review',kw.REVIEW_KEY)
        self.assertEqual(index.call_count,2)

    @patch('direct.kw.notion')
    def test_upgrade_once(self,n):
        old = {'LastMail':{'type':'rich_text'},'Status':{'type':'rich_text'}}
        direct.upgrade('p','AB Projects',old,'AB')
        change = n.call_args.args[1]['properties']
        self.assertEqual(change['LastMail'],{'date':{}})
        self.assertIn({'name':'완료'},change['Status']['select']['options'])
        n.reset_mock()
        direct.upgrade('p','AB Projects',{'LastMail':{'type':'date'},'Status':{'type':'select'}},'AB')
        n.assert_not_called()

    @patch('kw.time.sleep')
    @patch('kw.http.urlopen')
    def test_rate_limit(self,urlopen,sleep):
        urlopen.side_effect = [kw.HTTPError('u',429,'',{'Retry-After':'2'},None),kw.HTTPError('u',500,'',{},None)]
        with self.assertRaises(kw.HTTPError):
            kw.request('https://example.org')
        self.assertEqual(urlopen.call_count,2)
        sleep.assert_called_once_with(2)
