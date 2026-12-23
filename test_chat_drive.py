import gzip
import hashlib
import json
import unittest
from unittest.mock import patch
import chat_drive as c

def msg(mid='x', chat='oc_g',kind='text'):
    return dict(message_id=mid,chat_id=chat,msg_type=kind,create_time='2000000000',
                body={'content':json.dumps({'text':'테스트'})})
def page(items,more=False):
    return dict(code=0,data=dict(items=items,has_more=more,page_token='cursor'))

class Chat(unittest.TestCase):
    @patch('chat_drive.call')
    def test_pages(self,api):
        api.side_effect=[page([{'chat_id':'oc_g'}]),page([msg(),msg(kind='image')],True),
            page([msg(),dict(msg(),deleted=True),dict(msg(),create_time='1')]),
            page([msg('z','oc_p')])]
        rows,blocked=c.collect('mock',['oc_p'],2000010)
        self.assertEqual([m['message_id'] for m in rows],['x','z'])
        self.assertEqual(blocked,0)
        self.assertEqual(json.loads(gzip.decompress(c.encode(rows)).splitlines()[0])['text'],'테스트')

    @patch('chat_drive.call')
    def test_private(self,api):
        api.return_value={'id':c.ROOT,'shared':True}
        with self.assertRaises(PermissionError):
            c.run('f','g',save=True)
        self.assertEqual(api.call_count,1)

    @patch('chat_drive.call')
    def test_upload_and_repeat(self,api):
        data=[dict(created_ms=2000000000,text='test')]
        meta=dict(shared=False,parents=[c.FOLDER],sha256Checksum=hashlib.sha256(c.encode(data)).hexdigest())
        api.side_effect=[{'files':[]},meta,{'files':[meta]}]
        self.assertEqual(c.upload('g',data),1)
        self.assertEqual(c.upload('g',data),0)
        self.assertEqual(api.call_args_list[1].args[0],c.UPLOAD)

    @patch('chat_drive.call')
    def test_wrong_checksum(self,api):
        api.return_value={'files':[{'sha256Checksum':'wrong'}]}
        with self.assertRaises(ValueError):
            c.upload('g',[dict(created_ms=2000000000)])

    @patch('chat_drive.call')
    def test_restricted(self,api):
        api.side_effect=[page([{'chat_id':'oc_g'}]),dict(code=230002)]
        self.assertEqual(c.collect('f',[],2000010),([],1))

    @patch('chat_drive.call')
    def test_mismatch(self,api):
        api.side_effect=[page([{'chat_id':'oc_g'}]),page([msg(chat='oc_x')])]
        with self.assertRaises(ValueError):
            c.collect('f',[],2000010)

    @patch('chat_drive.upload')
    @patch('chat_drive.verify_private')
    @patch('chat_drive.collect',return_value=([msg()],0))
    def test_preview(self,collect,verify,upload):
        c.run('f','g')
        upload.assert_not_called()

    @patch('chat_drive.call')
    def test_cursor(self,api):
        api.return_value=page([],True)
        with self.assertRaises(ValueError):
            list(c.pages('f','chats'))
